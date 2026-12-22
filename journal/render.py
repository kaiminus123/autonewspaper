"""Rendu HTML du journal et de ses archives."""
import re
from datetime import date, datetime, timedelta
from html import escape
from urllib.parse import urlsplit

from .text import normalize

DAYS = ["lundi", "mardi", "mercredi", "jeudi", "vendredi", "samedi", "dimanche"]
MONTHS = [
    "janvier", "février", "mars", "avril", "mai", "juin",
    "juillet", "août", "septembre", "octobre", "novembre", "décembre",
]  # fmt: skip
FONTS = (
    "https://fonts.googleapis.com/css2?family=IBM+Plex+Sans:wght@400;600"
    "&family=Newsreader:ital,opsz,wght@0,6..72,400..700;1,6..72,400&display=swap"
)


def format_date(day):
    return f"{day.day}{'er' if day.day == 1 else ''} {MONTHS[day.month - 1]} {day.year}"


def format_published(item, edition_day):
    """« 14 h 52 », « hier, 18 h 20 » ou « 19 décembre » : relatif à l'édition, donc jamais périmé."""
    value = item.get("published_at") or item.get("published_date") or ""
    try:
        moment = datetime.fromisoformat(value)
    except ValueError:
        return escape(value)
    if len(value) <= 10:
        return format_date(moment.date())
    clock = f"{moment.hour} h {moment.minute:02d}"
    if moment.date() == edition_day:
        return clock
    if moment.date() == edition_day - timedelta(days=1):
        return f"hier, {clock}"
    return f"{moment.day}{'er' if moment.day == 1 else ''} {MONTHS[moment.month - 1]}"


def safe_url(url):
    return escape(url) if urlsplit(url or "").scheme in ("http", "https") else ""


def anchor(name):
    return re.sub(r"\s+", "-", normalize(name)) or "section"


class Page:
    def __init__(self, edition, prefix, public_dir):
        self.edition = edition
        self.prefix = prefix
        self.public_dir = public_dir
        self.day = date.fromisoformat(edition["slug"])

    def image(self, item, sizes, eager=False):
        files = [f for f in (item.get("image") or {}).get("files", []) if (self.public_dir / f["path"]).exists()]
        if not files:
            return ""
        srcset = ", ".join(f"{self.prefix}{escape(f['path'])} {f['width']}w" for f in files)
        loading = 'fetchpriority="high"' if eager else 'loading="lazy" decoding="async"'
        return (
            f'<a class="photo" href="{safe_url(item.get("source_url"))}" target="_blank" rel="noopener" tabindex="-1" aria-hidden="true">'
            f'<img src="{self.prefix}{escape(files[0]["path"])}" srcset="{srcset}" sizes="{sizes}" '
            f'width="{item["image"]["width"]}" height="{item["image"]["height"]}" alt="" {loading}></a>'
        )

    def article(self, item, kind, heading="h3", kicker=""):
        sizes = {
            "lead": "(max-width: 760px) 100vw, 720px",
            "feature": "(max-width: 760px) 100vw, 560px",
            "card half": "(max-width: 560px) 100vw, 560px",
        }.get(kind, "(max-width: 760px) 100vw, 360px")
        photo = self.image(item, sizes, eager=kind == "lead")
        url = safe_url(item.get("source_url"))
        headline = escape(item.get("headline", ""))
        title = f'<a href="{url}" target="_blank" rel="noopener">{headline}</a>' if url else headline
        kicker = kicker or item.get("label", "")
        meta = [f"<b>{escape(item['source'])}</b>" if item.get("source") else "", format_published(item, self.day)]
        parts = [f'<article class="{kind}{"" if photo else " text-only"}">', photo, '<div class="body">']
        if kicker:
            parts.append(f'<p class="kicker">{escape(kicker)}</p>')
        parts.append(f"<{heading}>{title}</{heading}>")
        if item.get("summary"):
            parts.append(f'<p class="summary">{escape(item["summary"])}</p>')
        parts.append(f'<p class="meta">{" · ".join(m for m in meta if m)}</p>')
        if item.get("others"):
            links = ", ".join(
                f'<a href="{safe_url(o["url"])}" title="{escape(o["title"])}" target="_blank" rel="noopener">{escape(o["source"])}</a>'
                for o in item["others"]
            )
            parts.append(f'<p class="others">Aussi dans {links}</p>')
        parts.append("</div></article>")
        return "\n".join(p for p in parts if p)

    def has_photo(self, item):
        return bool(self.image(item, ""))

    def lead(self):
        """L'article le plus important du jour, à condition d'avoir une photo digne d'une une."""
        items = [i for s in self.edition["sections"] for i in s["items"] if self.has_photo(i)]
        large = [i for i in items if i["image"]["width"] >= 900]
        return max(large or items, key=lambda i: i.get("score", 0), default=None)

    def section(self, section, lead):
        items = [i for i in section["items"] if i is not lead]
        if not items:
            return ""
        # L'ouverture de rubrique revient au premier article illustré.
        feature = next((i for i in items if self.has_photo(i)), None) if len(items) > 2 else None
        rest = [i for i in items if i is not feature]
        rest.sort(key=lambda i: not self.has_photo(i))
        # Des lignes toujours pleines : quelques demi-largeurs, puis des tiers.
        halves = {0: 0, 1: 4, 2: 2}[len(rest) % 3] if len(rest) > 1 else 1
        parts = [
            f'<section id="{anchor(section["name"])}">',
            f"<h2>{escape(section['name'])}</h2>",
            self.article(feature, "feature") if feature else "",
            '<div class="grid">' if rest else "",
            *(self.article(i, "card half" if n < halves else "card") for n, i in enumerate(rest)),
            "</div>" if rest else "",
            "</section>",
        ]
        return "\n".join(p for p in parts if p)


def layout(title, body, prefix):
    return f"""<!doctype html>
<html lang="fr">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<meta name="color-scheme" content="light dark">
<meta name="referrer" content="no-referrer">
<title>{escape(title)}</title>
<link rel="preconnect" href="https://fonts.googleapis.com">
<link rel="preconnect" href="https://fonts.gstatic.com" crossorigin>
<link rel="stylesheet" href="{escape(FONTS)}">
<link rel="stylesheet" href="{prefix}assets/style.css">
</head>
<body>
<div class="site">
{body}
</div>
</body>
</html>
"""


def render_edition(edition, newer, older, prefix, public_dir):
    page = Page(edition, prefix, public_dir)
    lead = page.lead()
    sections = [s for s in edition["sections"] if s["items"]]
    count = sum(len(s["items"]) for s in sections)
    lead_section = next((s["name"] for s in sections if lead in s["items"]), "") if lead else ""
    weekday = DAYS[page.day.weekday()].capitalize()
    editions = f"{prefix}editions/"
    archives = [
        f'<a href="{editions}{older["slug"]}.html">← {escape(older["date_human"])}</a>' if older else "",
        f'<a href="{prefix}archives.html">Toutes les éditions</a>',
        f'<a href="{editions}{newer["slug"]}.html">{escape(newer["date_human"])} →</a>' if newer else "",
    ]
    body = f"""<header class="masthead">
<p class="dateline"><span>{weekday} {escape(edition["date_human"])}</span><span>{count} articles</span></p>
<h1><a href="{prefix}index.html">{escape(edition["title"])}</a></h1>
<nav aria-label="Rubriques">{"".join(f'<a href="#{anchor(s["name"])}">{escape(s["name"])}</a>' for s in sections)}</nav>
</header>
<main>
{page.article(lead, "lead", "h2", kicker=lead_section) if lead else ""}
{chr(10).join(page.section(s, lead) for s in sections)}
</main>
<footer>
<nav aria-label="Archives">{"".join(f"<span>{a}</span>" for a in archives)}</nav>
<p>Titres, chapôs et photos appartiennent aux médias cités. Édition destinée à un usage personnel.</p>
</footer>"""
    return layout(f"{edition['title']} — {edition['date_human']}", body, prefix)


def render_archives(editions):
    title = editions[0]["title"]
    rows = []
    for edition in editions:
        first = next((s["items"][0]["headline"] for s in edition["sections"] if s["items"]), "")
        rows.append(
            f'<li><a href="editions/{edition["slug"]}.html"><b>{escape(edition["date_human"])}</b>'
            f"<span>{escape(first)}</span></a></li>"
        )
    body = f"""<header class="masthead">
<p class="dateline"><span>Archives</span><span>{len(editions)} édition{"s" if len(editions) > 1 else ""}</span></p>
<h1><a href="index.html">{escape(title)}</a></h1>
</header>
<main><ul class="archives">
{chr(10).join(rows)}
</ul></main>"""
    return layout(f"Archives — {title}", body, "")


def render_site(editions, public_dir):
    """Toutes les pages, de la plus récente à la plus ancienne édition : {chemin relatif: HTML}."""
    pages = {}
    for position, edition in enumerate(editions):
        newer = editions[position - 1] if position else None
        older = editions[position + 1] if position + 1 < len(editions) else None
        pages[f"editions/{edition['slug']}.html"] = render_edition(edition, newer, older, "../", public_dir)
        if position == 0:
            pages["index.html"] = render_edition(edition, newer, older, "", public_dir)
    if editions:
        pages["archives.html"] = render_archives(editions)
    return pages
