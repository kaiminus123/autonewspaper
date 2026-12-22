"""Nettoyage et comparaison de textes."""
import html
import re
import unicodedata
from html.parser import HTMLParser

STOPWORDS = set(
    """a ai ainsi alors apres au aucun aussi autre autres aux avant avec avoir bien c ce cela celle celui ces cet cette
    chez comme comment contre d dans de depuis des deux dit doit donc du elle elles en encore entre est et etait ete etre
    eux face faire fait faut il ils j jour jours l la le les leur leurs lors lui m mais meme mes moins mon n ne ni nos
    notre nous on ont ou par pas pendant peu peut plus pour pourquoi pres qu quand que quel quelle quelles quels qui quoi
    s sa sans sera ses si sont son sous sur t ta tous tout toute toutes tres trois un une va vers voici vont vos votre
    vous y the of and to in for is direct video""".split()
)

# Formules ajoutées par les éditeurs en fin (ou début) de chapô.
BOILERPLATE = [
    r"^(?:VID[ÉE]OS?|PODCAST|PHOTOS?|INFOGRAPHIE|DIAPORAMA)\s*[-–—:.]\s*",
    r"L[’']article .{0,300}? est apparu en premier sur .*$",
    r"Cet article .{0,300}? est apparu en premier sur .*$",
    r"The post .{0,300}? appeared first on .*$",
    r"\(?Article réservé aux abonnés\)?\.?",
    r"Cet article est réservé aux abonnés\.?",
    r"(?:Lire la suite|Lire l[’']article|En savoir plus|Continuer la lecture|Lire plus)\b[^.]{0,80}$",
]

_ABBREVIATIONS = re.compile(r"(?:\b(?:M|MM|Mme|Mlle|Dr|Pr|St|Ste|art|cf|env|vol|n|p|[A-Z])\.)$")


class _TextExtractor(HTMLParser):
    SKIP = {"script", "style", "figure", "figcaption", "iframe", "noscript"}
    BLOCKS = {"p", "br", "div", "li", "h1", "h2", "h3", "h4", "tr"}

    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.parts = []
        self.depth = 0

    def handle_starttag(self, tag, attrs):
        if tag in self.SKIP:
            self.depth += 1
        elif tag in self.BLOCKS:
            self.parts.append(" ")

    def handle_endtag(self, tag):
        if tag in self.SKIP and self.depth:
            self.depth -= 1
        elif tag in self.BLOCKS:
            self.parts.append(" ")

    def handle_data(self, data):
        if not self.depth:
            self.parts.append(data)


def clean(value):
    """Texte brut sur une ligne à partir d'un fragment HTML (éventuellement doublement échappé)."""
    if not value:
        return ""
    if "<" not in value and "&lt;" in value:
        value = html.unescape(value)
    parser = _TextExtractor()
    parser.feed(value)
    parser.close()
    text = html.unescape("".join(parser.parts))
    text = re.sub(r"[\u200b\u200e\u200f\ufeff\u00ad]", "", text)
    return re.sub(r"\s+", " ", text).strip()


def clean_summary(value):
    text = clean(value)
    for pattern in BOILERPLATE:
        text = re.sub(pattern, "", text, flags=re.IGNORECASE).strip()
    text = re.sub(r"\s*(?:\[(?:…|\.\.\.)\]|\.{2,}|…)\s*$", "…", text)
    return re.sub(r",…$", "…", text)


def drop_repeated_title(summary, title):
    """Certains flux recopient le titre au début du chapô."""
    if title and summary.startswith(title):
        return summary[len(title) :].lstrip(" .:–—-|")
    return summary


def is_truncated(text):
    return text.endswith("…")


def split_sentences(text):
    sentences, start = [], 0
    for match in re.finditer(r"[.!?…]+[»”\"]?\s+(?=[«“\"A-ZÀ-ÖØ-Þ0-9])", text):
        chunk = text[start : match.end()].strip()
        if _ABBREVIATIONS.search(chunk):
            continue
        sentences.append(chunk)
        start = match.end()
    tail = text[start:].strip()
    if tail:
        sentences.append(tail)
    return sentences


def shorten(text, max_sentences, max_chars=None):
    """Garde au plus `max_sentences` phrases, coupées proprement si elles sont trop longues."""
    max_chars = max_chars or 160 + 80 * max_sentences
    kept = ""
    for sentence in split_sentences(text)[:max_sentences]:
        candidate = f"{kept} {sentence}".strip()
        if kept and len(candidate) > max_chars:
            break
        kept = candidate
    if len(kept) > max_chars:
        kept = kept[:max_chars].rsplit(" ", 1)[0].rstrip(" ,;:–—-«(") + "…"
    return kept


def normalize(text):
    text = unicodedata.normalize("NFKD", text.replace("œ", "oe").replace("Œ", "OE"))
    text = "".join(c for c in text if not unicodedata.combining(c)).lower()
    return re.sub(r"[^a-z0-9]+", " ", text).strip()


def tokens(text):
    """Mots significatifs, avec un singulier approximatif, pour comparer deux articles."""
    result = []
    for word in normalize(text).split():
        if word in STOPWORDS or (len(word) < 3 and not word.isdigit() and word != "ia"):
            continue
        result.append(word[:-1] if len(word) > 4 and word[-1] in "sx" else word)
    return result


def compile_terms(terms):
    """Motif reconnaissant les termes en mots entiers, sans tenir compte des accents ni du pluriel."""
    patterns = []
    for term in terms:
        words = normalize(term).split()
        if words:
            patterns.append(" ".join(re.escape(w) + ("" if w[-1] in "sx" else "[sx]?") for w in words))
    if not patterns:
        return None
    return re.compile(r"\b(?:" + "|".join(sorted(set(patterns), key=len, reverse=True)) + r")\b")


def count_terms(pattern, text):
    """Nombre de termes distincts trouvés."""
    return len(set(pattern.findall(normalize(text)))) if pattern else 0
