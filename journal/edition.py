"""Fabrication d'une édition, des flux jusqu'aux fichiers."""
import json
import os
import re
import shutil
from concurrent.futures import ThreadPoolExecutor
from datetime import date, datetime, timedelta

from . import images
from .config import ROOT
from .feeds import fetch_all, search_feeds
from .ranking import Similarity, pick, rank_topic
from .render import format_date, render_site
from .text import drop_repeated_title, is_truncated, shorten

DATA_DIR = ROOT / "data" / "editions"
PUBLIC_DIR = ROOT / "public"
IMAGES_DIR = PUBLIC_DIR / "images"
SLUG = re.compile(r"\d{4}-\d{2}-\d{2}")


class EditionError(Exception):
    pass


def write_atomic(path, text):
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_name(path.name + ".tmp")
    temporary.write_text(text, encoding="utf-8", newline="\n")
    os.replace(temporary, path)


def load_editions(log=print):
    editions = []
    for path in sorted(DATA_DIR.glob("*.json"), reverse=True):
        if not SLUG.fullmatch(path.stem):
            continue
        try:
            editions.append(json.loads(path.read_text(encoding="utf-8-sig")))
        except (OSError, json.JSONDecodeError) as exc:
            log(f"  ! édition illisible ignorée : {path.name} ({exc})")
    return editions


def recent_items(editions, today, days=4):
    """Articles des dernières éditions, hors celle du jour qui sera remplacée."""
    limit = (today - timedelta(days=days)).isoformat()
    return [
        item
        for edition in editions
        if limit <= edition["slug"] < today.isoformat()
        for section in edition["sections"]
        for item in section["items"]
    ]


def better_summary(title, from_feed, from_page, sentences):
    options = [s for s in (drop_repeated_title(s, title) for s in (from_feed, from_page)) if s]
    if not options:
        return ""
    # Un chapô complet vaut mieux qu'un texte coupé ; à défaut, le plus fourni.
    best = max(options, key=lambda s: (not is_truncated(s) and len(s) >= 60, len(s)))
    return shorten(best, sentences)


def enrich(story):
    """Complète l'article avec la photo et le chapô publiés sur sa propre page."""
    main = story.main
    urls, description = [], ""
    try:
        urls, description = images.read_page(main.url)
    except Exception:  # page inaccessible : il reste les données du flux
        pass
    return images.best_picture(urls + main.images), description


def to_item(story, sentences, picture, description, folder):
    main = story.main
    others, known = [], {main.source}
    for article in story.others:
        if article.source not in known:
            known.add(article.source)
            others.append({"source": article.source, "url": article.url, "title": article.title})
    return {
        "headline": main.title,
        "summary": better_summary(main.title, main.summary, description, sentences),
        "source": main.source,
        "source_url": main.url,
        "published_at": main.published.astimezone().isoformat() if main.published else "",
        "label": min(main.labels) if len(main.labels) == 1 else "",
        "score": round(story.score, 2),
        "image": images.save_picture(picture, main.url, folder) if picture else None,
        "others": others[:4],
    }


def build_edition(config, editions, now, log):
    today = now.date()
    previous = recent_items(editions, today)
    seen_urls = {item.get("source_url") for item in previous}
    seen_pictures = [item["image"]["hash"] for item in previous if item.get("image")]

    # Chaque flux n'est lu qu'une fois ; le catalogue entier ne sert que s'il y a des mots-clés.
    requests = {}
    for topic in config.topics:
        for feed in topic.feeds + (config.all_feeds if topic.match else []):
            requests.setdefault(feed.url, (feed, False))
        for feed in search_feeds(topic):
            requests.setdefault(feed.url, (feed, True))
    log(f"Lecture de {len(requests)} flux…")
    articles, failures = fetch_all(list(requests.values()), log)
    if not articles:
        raise EditionError("Aucun flux n'a répondu : vérifie la connexion Internet. L'édition existante est conservée.")
    log(f"  {len(articles)} articles, {len(requests) - len(failures)} flux sur {len(requests)}")

    folder = IMAGES_DIR / today.isoformat()
    temporary = IMAGES_DIR / f".{today.isoformat()}"
    shutil.rmtree(temporary, ignore_errors=True)
    similarity = Similarity(articles)
    sections, used = [], []
    try:
        for topic in config.topics:
            stories = rank_topic(topic, articles, similarity, config, now, seen_urls)
            selection = pick(stories, topic.items, similarity, used)
            used += selection
            items = []
            with ThreadPoolExecutor(max_workers=8) as pool:
                enriched = list(pool.map(enrich, selection))
            for story, (picture, description) in zip(selection, enriched):
                if picture:
                    # Une image déjà vue est presque toujours un visuel générique du site.
                    mark = images.fingerprint(picture)
                    if any(images.same_picture(mark, other) for other in seen_pictures):
                        picture = None
                    else:
                        seen_pictures.append(mark)
                items.append(to_item(story, topic.sentences, picture, description, temporary))
            illustrated = sum(1 for item in items if item["image"])
            log(f"  {topic.name} : {len(items)} articles, {illustrated} illustrés")
            sections.append({"name": topic.name, "items": items})
        if not any(section["items"] for section in sections):
            raise EditionError("Aucun article ne correspond aux sujets configurés. L'édition existante est conservée.")

        # Les images ne remplacent celles du jour qu'une fois l'édition complète.
        for section in sections:
            for item in section["items"]:
                for file in (item["image"] or {}).get("files", []):
                    file["path"] = file["path"].replace(f"images/{temporary.name}/", f"images/{folder.name}/")
        shutil.rmtree(folder, ignore_errors=True)
        if temporary.exists():
            os.replace(temporary, folder)
    finally:
        shutil.rmtree(temporary, ignore_errors=True)

    return {
        "slug": today.isoformat(),
        "date_human": format_date(today),
        "title": config.title,
        "generated_at": now.isoformat(timespec="seconds"),
        "sections": sections,
    }


def prune_images(today, keep_days):
    """Efface les vieilles photos ; les textes des archives sont conservés. 0 = tout garder."""
    if keep_days <= 0 or not IMAGES_DIR.exists():
        return
    limit = today - timedelta(days=keep_days)
    for folder in IMAGES_DIR.iterdir():
        if folder.is_dir() and SLUG.fullmatch(folder.name) and date.fromisoformat(folder.name) < limit:
            shutil.rmtree(folder, ignore_errors=True)


def publish(editions):
    for relative, content in render_site(editions, PUBLIC_DIR).items():
        write_atomic(PUBLIC_DIR / relative, content)


def generate(config, log=print):
    now = datetime.now().astimezone()
    editions = load_editions(log)
    edition = build_edition(config, editions, now, log)
    write_atomic(DATA_DIR / f"{edition['slug']}.json", json.dumps(edition, ensure_ascii=False, indent=2))
    prune_images(now.date(), config.keep_images_days)
    publish([edition] + [e for e in editions if e["slug"] != edition["slug"]])
    return edition
