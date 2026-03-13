import json
import os
from datetime import datetime
from pathlib import Path

from openai import OpenAI

ROOT = Path(__file__).resolve().parents[1]
CONFIG_PATH = ROOT / "config" / "topics.json"

MONTHS_FR = [
    "janvier",
    "février",
    "mars",
    "avril",
    "mai",
    "juin",
    "juillet",
    "août",
    "septembre",
    "octobre",
    "novembre",
    "décembre",
]


def load_config():
    with CONFIG_PATH.open("r", encoding="utf-8-sig") as f:
        return json.load(f)


def ensure_dirs(paths):
    for p in paths:
        Path(p).mkdir(parents=True, exist_ok=True)


def format_date_fr(date_obj):
    return f"{date_obj.day} {MONTHS_FR[date_obj.month - 1]} {date_obj.year}"


def escape_html(text):
    return (
        text.replace("&", "&amp;")
        .replace("<", "&lt;")
        .replace(">", "&gt;")
        .replace('"', "&quot;")
        .replace("'", "&#39;")
    )


def fix_mojibake(text):
    if not text:
        return text
    suspects = ["Ã", "â€™", "â€œ", "â€", "Â"]
    if not any(s in text for s in suspects):
        return text
    try:
        candidate = text.encode("latin-1", errors="ignore").decode("utf-8", errors="ignore")
    except Exception:
        return text
    if candidate and candidate.count("Ã") < text.count("Ã"):
        return candidate
    return text




def extract_json(text):
    if not text:
        raise ValueError("Réponse vide, impossible de parser le JSON.")
    text = text.strip()
    try:
        return json.loads(text)
    except json.JSONDecodeError:
        start = text.find("{")
        end = text.rfind("}")
        if start == -1 or end == -1:
            raise
        return json.loads(text[start : end + 1])


def save_debug(cfg, edition_date, topic_name, payload):
    if not cfg.get("debug"):
        return
    debug_dir = Path(cfg.get("debug_dir", "data/debug"))
    debug_dir.mkdir(parents=True, exist_ok=True)
    safe_topic = "".join(c for c in topic_name.lower().replace(" ", "_") if c.isalnum() or c == "_")
    filename = f"{edition_date}_{safe_topic}.json"
    path = debug_dir / filename
    with path.open("w", encoding="utf-8") as f:
        json.dump(payload, f, ensure_ascii=False, indent=2)


def build_prompt(topic_name, topic_query, items_per_topic, summary_sentences, edition_date):
    return (
        "Tu es un rédacteur en chef. Tu dois retourner uniquement du JSON strict, sans texte autour. "
        "Utilise des sources réelles et récentes. "
        f"Chaque résumé fait {summary_sentences} phrase(s) max. "
        "Langue: français.\n\n"
        f"Sujet: {topic_name}. Détails: {topic_query}.\n"
        f"Nombre d'articles: {items_per_topic}. Date d'édition: {edition_date}.\n\n"
        "Schéma attendu: {topic, generated_at, items:[{headline, summary, source, source_url, published_date}]}."
    )


def build_json_schema():
    return {
        "type": "object",
        "additionalProperties": False,
        "required": ["topic", "generated_at", "items"],
        "properties": {
            "topic": {"type": "string"},
            "generated_at": {"type": "string"},
            "items": {
                "type": "array",
                "items": {
                    "type": "object",
                    "additionalProperties": False,
                    "required": [
                        "headline",
                        "summary",
                        "source",
                        "source_url",
                        "published_date",
                    ],
                    "properties": {
                        "headline": {"type": "string"},
                        "summary": {"type": "string"},
                        "source": {"type": "string"},
                        "source_url": {"type": "string"},
                        "published_date": {"type": "string"},
                    },
                },
            },
        },
    }


def resolve_topic_settings(cfg, topic):
    modes = cfg.get("modes", {})
    default_mode = cfg.get("default_mode", "short")
    mode_name = topic.get("mode", default_mode)
    mode = modes.get(mode_name, modes.get(default_mode, {}))
    items_per_topic = topic.get("items_per_topic", mode.get("items_per_topic", 5))
    summary_sentences = topic.get("summary_sentences", mode.get("summary_sentences", 2))
    return items_per_topic, summary_sentences, mode_name


def fetch_topic(client, cfg, topic, edition_date):
    items_per_topic, summary_sentences, mode_name = resolve_topic_settings(cfg, topic)
    prompt = build_prompt(
        topic_name=topic["name"],
        topic_query=topic.get("query", ""),
        items_per_topic=items_per_topic,
        summary_sentences=summary_sentences,
        edition_date=edition_date,
    )

    use_web_search = cfg.get("use_web_search", False)
    tools = [{"type": "web_search"}] if use_web_search else None

    base_request = {
        "model": cfg["model"],
        "input": [
            {
                "role": "system",
                "content": "Tu produis des réponses fiables et factuelles.",
            },
            {
                "role": "user",
                "content": prompt,
            },
        ],
        "tools": tools,
        "max_output_tokens": cfg.get("max_output_tokens", 900),
    }

    last_request = base_request
    if use_web_search:
        response = client.responses.create(**base_request)
        raw_text = response.output_text
        format_request = {
            "model": cfg["model"],
            "input": [
                {
                    "role": "system",
                    "content": "Tu es un formateur JSON strict. Tu dois retourner uniquement du JSON valide.",
                },
                {
                    "role": "user",
                    "content": (
                        "À partir du contenu ci-dessous, reconstruis le JSON attendu. "
                        "Ne change pas les faits, conserve les sources et dates. "
                        "Ne retourne rien d'autre que du JSON strict.\n\n"
                        + raw_text
                    ),
                },
            ],
            "max_output_tokens": cfg.get("max_output_tokens", 900),
        }
        try:
            format_request["text"] = {
                "format": {
                    "type": "json_schema",
                    "schema": build_json_schema(),
                    "strict": True,
                }
            }
            response = client.responses.create(**format_request)
        except Exception:
            format_request["text"] = {"format": {"type": "json_object"}}
            response = client.responses.create(**format_request)
        last_request = format_request
        raw_text = response.output_text
    else:
        request = dict(base_request)
        if cfg.get("structured_outputs", True):
            request["text"] = {
                "format": {
                    "type": "json_schema",
                    "schema": build_json_schema(),
                    "strict": True,
                }
            }
        try:
            response = client.responses.create(**request)
        except Exception:
            try:
                request["text"] = {"format": {"type": "json_object"}}
                response = client.responses.create(**request)
            except Exception:
                save_debug(
                    cfg,
                    edition_date,
                    topic["name"],
                    {
                        "error": "Structured outputs and json_object both failed. Check model support.",
                        "request": request,
                    },
                )
                raise
        raw_text = response.output_text
        last_request = request
    try:
        data = extract_json(raw_text)
    except Exception as exc:
        save_debug(
            cfg,
            edition_date,
            topic["name"],
            {
                "error": str(exc),
                "request": last_request,
                "response_text": raw_text,
            },
        )
        raise

    data["_mode"] = mode_name
    save_debug(
        cfg,
        edition_date,
        topic["name"],
        {
            "request": base_request,
            "response_text": raw_text,
            "parsed": data,
        },
    )
    return data


def render_edition_html(edition, all_editions, cfg, is_index=False):
    date_str = edition["date_human"]
    title = edition["title"]
    asset_prefix = "assets" if is_index else "../assets"
    index_href = "index.html" if is_index else "../index.html"

    sections_html = []
    for section in edition["sections"]:
        items_html = []
        for item in section["items"]:
            headline = escape_html(fix_mojibake(item.get("headline", "")))
            summary = escape_html(fix_mojibake(item.get("summary", "")))
            source = escape_html(fix_mojibake(item.get("source", "")))
            source_url = escape_html(item.get("source_url", ""))
            published_date = escape_html(item.get("published_date", ""))
            meta_parts = [p for p in [source, published_date] if p]
            meta = " • ".join(meta_parts)
            link_html = (
                f"<a href=\"{source_url}\" target=\"_blank\" rel=\"noopener\">{headline}</a>"
                if source_url
                else headline
            )
            items_html.append(
                "\n".join(
                    [
                        "<article class=\"article\">",
                        f"  <h3>{link_html}</h3>",
                        f"  <p>{summary}</p>",
                        f"  <div class=\"meta\">{meta}</div>",
                        "</article>",
                    ]
                )
            )
        section_html = "\n".join(
            [
                "<section class=\"section\">",
                f"  <div class=\"kicker\">Dossier</div>",
                f"  <h2>{escape_html(fix_mojibake(section['name']))}</h2>",
                "\n".join(items_html),
                "</section>",
            ]
        )
        sections_html.append(section_html)

    editions_list = []
    for ed in all_editions:
        label = f"{ed['date_human']} — {escape_html(ed['title'])}"
        if is_index:
            href = "index.html" if ed["slug"] == edition["slug"] else f"editions/{ed['slug']}.html"
        else:
            href = f"{ed['slug']}.html"
        editions_list.append(f"<li><a href=\"{href}\">{label}</a></li>")

    latest_attr = " data-latest=\"true\"" if is_index else ""

    return "\n".join(
        [
            "<!doctype html>",
            "<html lang=\"fr\">",
            "<head>",
            "  <meta charset=\"utf-8\">",
            "  <meta name=\"viewport\" content=\"width=device-width, initial-scale=1\">",
            f"  <title>{escape_html(title)} — {date_str}</title>",
            f"  <link rel=\"stylesheet\" href=\"{asset_prefix}/style.css\">",
            "</head>",
            "<body>",
            f"<div class=\"site\"{latest_attr}>",
            "  <header class=\"masthead\">",
            f"    <div class=\"subhead\">Édition quotidienne</div>",
            f"    <h1 class=\"title\">{escape_html(title)}</h1>",
            "    <div class=\"edition-meta\">",
            f"      <div>{date_str}</div>",
            "      <div>Généré automatiquement</div>",
            "    </div>",
            "  </header>",
            "  <div class=\"layout\">",
            "    <main>",
            "\n".join(sections_html),
            "    </main>",
            "    <aside class=\"sidebar\">",
            "      <h3>Archives</h3>",
            "      <ul class=\"editions-list\">",
            "\n".join(editions_list),
            "      </ul>",
            "      <div class=\"footer\">",
            f"        <div>Retour à l'accueil: <a href=\"{index_href}\">index</a></div>",
            "      </div>",
            "    </aside>",
            "  </div>",
            "</div>",
            f"<script src=\"{asset_prefix}/app.js\"></script>",
            "</body>",
            "</html>",
        ]
    )


def main():
    cfg = load_config()
    output = cfg["output"]
    api_key = cfg.get("openai_api_key") or os.getenv("OPENAI_API_KEY")
    if not api_key:
        raise SystemExit("OPENAI_API_KEY manquant (config/topics.json ou variable d'environnement).")

    ensure_dirs([output["public_dir"], output["editions_dir"], output["data_dir"]])

    edition_date = datetime.now().date()
    date_iso = edition_date.isoformat()
    date_human = format_date_fr(edition_date)

    client = OpenAI(api_key=api_key)

    sections = []
    for topic in cfg["topics"]:
        data = fetch_topic(client, cfg, topic, date_iso)
        items = data.get("items", [])
        sections.append({"name": topic["name"], "items": items})

    edition = {
        "slug": date_iso,
        "date_iso": date_iso,
        "date_human": date_human,
        "title": cfg.get("edition_title", "Journal"),
        "sections": sections,
    }

    data_path = Path(output["data_dir"]) / f"{date_iso}.json"
    with data_path.open("w", encoding="utf-8") as f:
        json.dump(edition, f, ensure_ascii=False, indent=2)

    index_path = Path(output["editions_index"])
    if index_path.exists():
        with index_path.open("r", encoding="utf-8") as f:
            editions_index = json.load(f)
    else:
        editions_index = []

    editions_index = [e for e in editions_index if e.get("slug") != date_iso]
    editions_index.insert(0, {"slug": date_iso, "date_human": date_human, "title": edition["title"]})

    with index_path.open("w", encoding="utf-8") as f:
        json.dump(editions_index, f, ensure_ascii=False, indent=2)

    edition_html = render_edition_html(edition, editions_index, cfg, is_index=False)
    edition_file = Path(output["editions_dir"]) / f"{date_iso}.html"
    edition_file.write_text(edition_html, encoding="utf-8")

    index_html = render_edition_html(edition, editions_index, cfg, is_index=True)
    Path(output["index_file"]).write_text(index_html, encoding="utf-8")

    print(f"Edition générée: {edition_file}")


if __name__ == "__main__":
    main()






