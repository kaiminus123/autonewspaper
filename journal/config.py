"""Lecture de la configuration et du catalogue de sources."""
import json
from dataclasses import dataclass, field
from pathlib import Path

from .text import normalize

ROOT = Path(__file__).resolve().parents[1]
CONFIG_PATH = ROOT / "config" / "topics.json"
TEMPLATE_PATH = ROOT / "config" / "topics.template.json"
SOURCES_PATH = ROOT / "config" / "sources.json"
DEFAULT_MODES = {
    "short": {"items_per_topic": 4, "summary_sentences": 1},
    "long": {"items_per_topic": 7, "summary_sentences": 3},
}


class ConfigError(Exception):
    pass


@dataclass(frozen=True)
class Feed:
    name: str
    url: str
    label: str = ""
    weight: float = 0.0  # bonus ou malus face aux autres médias traitant le même sujet


@dataclass
class Topic:
    name: str
    items: int
    sentences: int
    feeds: list = field(default_factory=list)  # tout leur contenu est accepté
    keywords: list = field(default_factory=list)  # choisis par le lecteur, prioritaires
    match: list = field(default_factory=list)  # termes cherchés dans toutes les sources
    search: list = field(default_factory=list)  # termes envoyés à la recherche d'actualités
    exclude: list = field(default_factory=list)


@dataclass
class Config:
    title: str
    max_age_hours: float
    keep_images_days: int
    exclude: list
    topics: list
    all_feeds: list


def read_json(path):
    try:
        # utf-8-sig : le Bloc-notes et PowerShell ajoutent volontiers un BOM.
        return json.loads(path.read_text(encoding="utf-8-sig"))
    except json.JSONDecodeError as exc:
        raise ConfigError(f"{path.name} n'est pas un JSON valide (ligne {exc.lineno}) : {exc.msg}") from exc


def _as_list(value, where):
    if value is None:
        return []
    if isinstance(value, str):
        return [part.strip() for part in value.split(",") if part.strip()]
    if isinstance(value, list):
        return value
    raise ConfigError(f"{where} doit être une liste.")


def _category_index(sources):
    index = {}
    for key, category in sources.items():
        for alias in [key, category.get("label", ""), *category.get("aliases", [])]:
            if alias:
                index[normalize(alias)] = key
    return index


def category_feeds(key, category):
    label = category.get("label", key) if category.get("show_label", True) else ""
    return [Feed(f["name"], f["url"], label, float(f.get("weight", 0))) for f in category["feeds"]]


def parse_topic(raw, sources, modes, default_mode):
    name = raw.get("name") if isinstance(raw, dict) else None
    if not name:
        raise ConfigError("Chaque sujet de « topics » doit avoir un « name ».")
    where = f"Sujet « {name} »"
    index = _category_index(sources)

    mode_name = raw.get("mode", default_mode)
    if mode_name not in modes:
        raise ConfigError(f"{where} : mode inconnu « {mode_name} » (disponibles : {', '.join(modes)}).")
    mode = modes[mode_name]
    topic = Topic(
        name=name,
        items=int(raw.get("items_per_topic", mode.get("items_per_topic", 4))),
        sentences=int(raw.get("summary_sentences", mode.get("summary_sentences", 1))),
        exclude=_as_list(raw.get("exclude"), f"{where} : exclude"),
    )

    categories = []
    for value in _as_list(raw.get("categories"), f"{where} : categories"):
        key = index.get(normalize(value))
        if not key:
            raise ConfigError(f"{where} : rubrique inconnue « {value} » (disponibles : {', '.join(sources)}).")
        categories.append(key)

    keywords = _as_list(raw.get("keywords"), f"{where} : keywords")
    # Ancien format : « query » mélangeait rubriques et mots-clés.
    for term in _as_list(raw.get("query"), f"{where} : query"):
        key = index.get(normalize(term))
        if key:
            categories.append(key)
        else:
            keywords.append(term)

    for feed in _as_list(raw.get("feeds"), f"{where} : feeds"):
        url = feed if isinstance(feed, str) else feed.get("url", "")
        if not url.startswith(("http://", "https://")):
            raise ConfigError(f"{where} : adresse de flux invalide « {url} ».")
        topic.feeds.append(Feed("" if isinstance(feed, str) else feed.get("name", ""), url))

    for key in dict.fromkeys(categories):
        category = sources[key]
        topic.feeds += category_feeds(key, category)
        topic.match += category.get("match", [])
        topic.search += category.get("search", [])
    topic.keywords = keywords
    topic.match += keywords
    topic.search += keywords
    if not topic.feeds and not topic.match:
        raise ConfigError(f"{where} : indique au moins « categories », « keywords » ou « feeds ».")
    return topic


def parse_config(raw, sources):
    topics = raw.get("topics") or []
    if not topics:
        raise ConfigError("Aucun sujet dans « topics ».")
    modes = {**DEFAULT_MODES, **raw.get("modes", {})}
    default_mode = raw.get("default_mode", "short")
    return Config(
        title=raw.get("edition_title", "Le Journal du Jour"),
        max_age_hours=float(raw.get("max_age_hours", 36)),
        keep_images_days=int(raw.get("keep_images_days", 60)),
        exclude=_as_list(raw.get("exclude"), "exclude"),
        topics=[parse_topic(t, sources, modes, default_mode) for t in topics],
        all_feeds=[feed for key, category in sources.items() for feed in category_feeds(key, category)],
    )


def load_config():
    path = CONFIG_PATH if CONFIG_PATH.exists() else TEMPLATE_PATH
    return parse_config(read_json(path), read_json(SOURCES_PATH))
