"""Téléchargement et lecture des flux RSS / Atom / RDF."""
import html
import re
import time
import urllib.error
import urllib.request
import xml.etree.ElementTree as ET
import zlib
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from datetime import datetime, timezone
from email.utils import parsedate_to_datetime
from urllib.parse import parse_qs, quote, urljoin, urlsplit, urlunsplit

from .config import Feed
from .text import clean, clean_summary

# Un agent honnête : plusieurs sites refusent les faux navigateurs mais acceptent les lecteurs RSS.
USER_AGENT = "Mozilla/5.0 (compatible; RSSReader/2.0)"
TIMEOUT = 15
SEARCH_URL = "https://www.bing.com/news/search?q={query}&format=rss&setlang=fr&cc=FR&qft=interval%3d%227%22"


@dataclass
class Article:
    title: str
    url: str
    source: str
    summary: str = ""
    published: datetime | None = None
    images: list = field(default_factory=list)  # adresses candidates, la meilleure d'abord
    labels: set = field(default_factory=set)
    feeds: set = field(default_factory=set)
    from_search: bool = False
    weight: float = 0.0


def is_http(url):
    return urlsplit(url).scheme in ("http", "https")


def fetch(url, max_bytes=5_000_000, accept="*/*", attempts=2):
    """Renvoie (contenu, en-têtes, adresse finale). Une seconde chance en cas de panne passagère."""
    if not is_http(url):
        raise ValueError(f"adresse non prise en charge : {url[:80]}")
    url = quote(url, safe="%/:=&?~#+!$,;'@()*[]")
    request = urllib.request.Request(
        url,
        headers={
            "User-Agent": USER_AGENT,
            "Accept": accept,
            "Accept-Language": "fr,en;q=0.5",
            "Accept-Encoding": "gzip",
        },
    )
    for attempt in range(1, attempts + 1):
        try:
            with urllib.request.urlopen(request, timeout=TIMEOUT) as response:
                body = response.read(max_bytes + 1)
                if response.headers.get("Content-Encoding") == "gzip":
                    decompressor = zlib.decompressobj(31)
                    body = decompressor.decompress(body, max_bytes + 1)
                return body[:max_bytes], response.headers, response.geturl()
        except urllib.error.HTTPError as exc:
            if exc.code < 500 or attempt == attempts:
                raise
        except (urllib.error.URLError, TimeoutError, ConnectionError):
            if attempt == attempts:
                raise
        time.sleep(1.5 * attempt)


def canonical_url(url):
    """Retire le suivi publicitaire, pour reconnaître un même article d'un flux à l'autre."""
    parts = urlsplit(url.strip())
    query = "&".join(
        p for p in parts.query.split("&") if p and not re.match(r"(utm_|xtor|at_|fbclid|gclid|ref=|cmp|mtm_)", p, re.I)
    )
    return urlunsplit((parts.scheme, parts.netloc, parts.path, query, ""))


def parse_date(value):
    if not value:
        return None
    value = value.strip()
    try:
        date = parsedate_to_datetime(value)
    except (TypeError, ValueError):
        try:
            date = datetime.fromisoformat(value.replace("Z", "+00:00"))
        except ValueError:
            return None
    return date if date.tzinfo else date.replace(tzinfo=timezone.utc)


def _local(tag):
    return tag.rsplit("}", 1)[-1].lower() if isinstance(tag, str) else ""


def _parse_xml(data):
    try:
        return ET.fromstring(data)
    except ET.ParseError:
        # Flux mal formés : caractères de contrôle, entités HTML ou « & » isolés.
        head = data[:200].decode("latin-1")
        match = re.search(r'encoding=["\']([\w-]+)', head)
        try:
            text = data.decode(match.group(1) if match else "utf-8", "replace")
        except LookupError:
            text = data.decode("utf-8", "replace")
        text = re.sub(r"^\s*<\?xml[^>]*\?>", "", text.lstrip("\ufeff"))
        text = re.sub(r"[\x00-\x08\x0b\x0c\x0e-\x1f]", "", text)
        text = re.sub(
            r"&(?!(?:amp|lt|gt|quot|apos|#\d+|#x[0-9a-fA-F]+);)(\w+;)?",
            lambda m: html.escape(html.unescape(m.group(0))) if m.group(1) else "&amp;",
            text,
        )
        return ET.fromstring(text.strip())


def _int(value):
    match = re.match(r"\d+", value or "")
    return int(match.group()) if match else 0


def _entry_images(node, contents):
    found = []
    for child in node.iter():
        tag, url = _local(child.tag), child.get("url") or child.get("href") or ""
        kind = child.get("type") or child.get("medium") or ""
        if tag == "content" and "}" in child.tag and url and (not kind or "image" in kind):
            found.append((_int(child.get("width")) or 700, url))
        elif tag == "thumbnail" and url:
            found.append((_int(child.get("width")) or 300, url))
        elif tag in ("enclosure", "link") and url and kind.startswith("image"):
            found.append((700, url))
        elif tag == "image" and (child.text or "").strip().startswith("http"):  # Bing : <News:Image>
            found.append((600, child.text.strip() + ("&w=1000&c=14" if "bing.com/th" in child.text else "")))
    for content in contents:
        for match in re.finditer(r"<img[^>]+?src=[\"']([^\"']+)", content):
            found.append((500, html.unescape(match.group(1))))
            break
    found.sort(key=lambda item: -item[0])
    return list(dict.fromkeys(url for _, url in found))


def _entry_link(node):
    fallback = ""
    for child in node:
        if _local(child.tag) != "link":
            continue
        if child.get("href"):
            if child.get("rel", "alternate") == "alternate":
                return child.get("href")
        elif (child.text or "").strip():
            return child.text.strip()
    for child in node:
        if _local(child.tag) in ("guid", "id") and (child.text or "").strip().startswith("http"):
            fallback = child.text.strip()
    return fallback


def parse_feed(data, feed, from_search=False):
    root = _parse_xml(data)
    feed_title = next((clean(n.text) for n in root.iter() if _local(n.tag) == "title" and n.text), "")
    articles = []
    for node in root.iter():
        if _local(node.tag) not in ("item", "entry"):
            continue
        values = {}
        for child in node:
            values.setdefault(_local(child.tag), "".join(child.itertext()))
        title = clean(values.get("title"))
        link = urljoin(feed.url, _entry_link(node))
        source = feed.name or feed_title
        if from_search:
            # Bing passe par une redirection : la vraie adresse est dans le paramètre « url ».
            link = parse_qs(urlsplit(link).query).get("url", [link])[0]
            source = re.sub(r"\s+(?:via|on|sur) MSN$", "", clean(values.get("source")), flags=re.I)
            source = source or urlsplit(link).netloc.removeprefix("www.")
        if not title or not is_http(link):
            continue
        contents = [values[k] for k in ("description", "summary", "encoded", "content") if values.get(k)]
        date = next((d for k in ("pubdate", "published", "date", "updated") if (d := parse_date(values.get(k)))), None)
        summary = clean_summary(contents[0]) if contents else ""
        articles.append(
            Article(
                title=title,
                url=canonical_url(link),
                source=source,
                summary="" if summary == title else summary,
                published=date,
                images=[urljoin(link, u) for u in _entry_images(node, contents)],
                labels={feed.label} if feed.label else set(),
                feeds={feed.url},
                from_search=from_search,
                weight=feed.weight,
            )
        )
    return articles


def search_feeds(topic):
    return [Feed("Recherche", SEARCH_URL.format(query=quote(term))) for term in dict.fromkeys(topic.search)]


def fetch_all(requests, log):
    """Télécharge en parallèle une liste de (Feed, est_une_recherche) et fusionne les doublons."""

    def load(request):
        feed, from_search = request
        try:
            data, _, _ = fetch(feed.url, accept="application/rss+xml,application/atom+xml,application/xml,*/*;q=0.5")
            articles = parse_feed(data, feed, from_search)
            return articles, None if articles else "aucun article"
        except Exception as exc:  # un flux en panne ne doit jamais bloquer le journal
            return [], f"{type(exc).__name__} : {exc}"

    merged, failures = {}, []
    with ThreadPoolExecutor(max_workers=12) as pool:
        for (feed, from_search), (articles, error) in zip(requests, pool.map(load, requests)):
            if error:
                failures.append((feed, error))
                # Une recherche sans résultat récent n'a rien d'anormal.
                if not (from_search and error == "aucun article"):
                    log(f"  ! {feed.name} {feed.url} : {error}")
            for article in articles:
                known = merged.get(article.url)
                if known is None:
                    merged[article.url] = article
                    continue
                known.labels |= article.labels
                known.feeds |= article.feeds
                known.images = list(dict.fromkeys(known.images + article.images))
                known.from_search = known.from_search and article.from_search
                if len(article.summary) > len(known.summary):
                    known.summary = article.summary
    return list(merged.values()), failures
