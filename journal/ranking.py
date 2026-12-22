"""Choix des articles : pertinence, fraîcheur et nombre de rédactions qui en parlent."""
import math
import re
from collections import Counter, defaultdict
from dataclasses import dataclass, field

from .feeds import search_feeds
from .text import compile_terms, count_terms, tokens

SAME_STORY = 0.36  # même événement que l'article principal : regroupés
NEAR_COPY = 0.50  # quasi identique à l'un des articles déjà regroupés
RELATED = 0.25  # même feuilleton : un seul suffit dans l'édition
LIVE = re.compile(r"^\W*(?:en direct|direct|live|replay|suivez)\b", re.I)


@dataclass
class Story:
    """Un événement, éventuellement couvert par plusieurs médias."""

    main: object
    others: list = field(default_factory=list)
    score: float = 0.0

    @property
    def articles(self):
        return [self.main, *self.others]


class Similarity:
    """Cosinus TF-IDF entre articles (le titre compte double)."""

    def __init__(self, articles):
        bags = {id(a): Counter(tokens(a.title) * 2 + tokens(a.summary)[:40]) for a in articles}
        frequency = Counter(word for bag in bags.values() for word in bag)
        total = max(len(bags), 1)
        self.vectors = {}
        for key, bag in bags.items():
            vector = {w: (1 + math.log(n)) * math.log(1 + total / frequency[w]) for w, n in bag.items()}
            norm = math.sqrt(sum(v * v for v in vector.values())) or 1.0
            self.vectors[key] = {w: v / norm for w, v in vector.items()}

    def __call__(self, a, b):
        va, vb = self.vectors[id(a)], self.vectors[id(b)]
        if len(va) > len(vb):
            va, vb = vb, va
        return sum(v * vb[w] for w, v in va.items() if w in vb)


def age_hours(article, now):
    if article.published is None:
        return 18.0  # date inconnue : ni favorisé, ni écarté
    return max((now - article.published).total_seconds() / 3600, 0.0)


def is_relevant(article, topic_feeds, match):
    if article.feeds & topic_feeds:
        return True
    if not match:
        return False
    # Hors des flux du sujet, un mot perdu dans le chapô ne suffit pas.
    return count_terms(match, article.title) >= 1 or count_terms(match, article.summary) >= 2


def article_score(article, match, keywords, now):
    score = article.weight + 3.0 * math.exp(-age_hours(article, now) / 24)
    if match:
        score += 0.5 * min(count_terms(match, article.title), 2)
    if keywords:  # les mots choisis par le lecteur pèsent plus que ceux d'une rubrique
        score += 1.0 * min(count_terms(keywords, article.title), 2)
        score += 0.4 * min(count_terms(keywords, article.summary), 2)
    if article.images:
        score += 0.6
    if len(article.summary) >= 80:
        score += 0.4
    if article.from_search:
        score -= 0.5  # à pertinence égale, on préfère les sources choisies
    if LIVE.match(article.title):
        score -= 2.0  # le chapô d'un direct change sans cesse et ne correspond plus au titre
    if "msn.com" in article.url:
        score -= 1.0  # copie sans illustration de l'article original
    return score


def rank_topic(topic, articles, similarity, config, now, seen_urls):
    """Histoires du sujet, de la plus à la moins importante."""
    match = compile_terms(topic.match)
    keywords = compile_terms(topic.keywords)
    exclude = compile_terms(config.exclude + topic.exclude)
    topic_feeds = {feed.url for feed in topic.feeds} | {feed.url for feed in search_feeds(topic)}
    relevant = [
        a
        for a in articles
        if a.url not in seen_urls
        and is_relevant(a, topic_feeds, match)
        and not (a.from_search and match and not count_terms(match, f"{a.title} {a.summary}"))
        and not count_terms(exclude, a.title)
        and "/bons-plans/" not in a.url
    ]

    # On élargit la période seulement si l'actualité récente ne suffit pas.
    for limit in (config.max_age_hours, config.max_age_hours * 2, max(config.max_age_hours * 2, 168)):
        recent = [a for a in relevant if age_hours(a, now) <= limit]
        stories = group(recent, similarity, match, keywords, now)
        if len(stories) >= topic.items:
            break
    return stories


def group(articles, similarity, match, keywords, now):
    scored = sorted(((article_score(a, match, keywords, now), a) for a in articles), key=lambda pair: -pair[0])
    stories = []
    for score, article in scored:
        best = next(
            (
                s
                for s in stories
                if similarity(article, s.main) >= SAME_STORY
                or any(similarity(article, other) >= NEAR_COPY for other in s.others)
            ),
            None,
        )
        if best:
            best.others.append(article)
        else:
            stories.append(Story(article, score=score))
    for story in stories:
        story.score += 1.6 * math.log2(len({a.source for a in story.articles}))
    stories.sort(key=lambda s: -s.score)
    return stories


def pick(stories, count, similarity, already=()):
    """Sélection variée : ni le même feuilleton, ni toujours le même média ou la même rubrique."""
    remaining, chosen = list(stories), []
    sources, labels = defaultdict(int), defaultdict(int)

    def closeness(story, other):
        return max(similarity(story.main, article) for article in other.articles)

    # La proximité avec les choix déjà faits est tenue à jour au fil de la sélection.
    nearest = {id(s): max((closeness(s, o) for o in already), default=0.0) for s in remaining}
    while len(chosen) < count:
        remaining = [s for s in remaining if nearest[id(s)] < RELATED]
        if not remaining:
            break

        def adjusted(story):
            shared = min((labels[label] for label in story.main.labels), default=0)
            return story.score - 1.0 * sources[story.main.source] - 0.35 * shared - 3.0 * nearest[id(story)]

        best = max(remaining, key=adjusted)
        remaining.remove(best)
        chosen.append(best)
        sources[best.main.source] += 1
        for label in best.main.labels:
            labels[label] += 1
        for story in remaining:
            nearest[id(story)] = max(nearest[id(story)], closeness(story, best))
    return chosen
