import io
import json
import random
import tempfile
import unittest
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from unittest import mock

from PIL import Image, ImageDraw

from journal import edition, images
from journal.config import SOURCES_PATH, TEMPLATE_PATH, ConfigError, Feed, parse_config, read_json
from journal.feeds import Article, canonical_url, parse_feed
from journal.ranking import Similarity, group, pick, rank_topic
from journal.render import format_published, render_site
from journal.text import clean_summary, compile_terms, count_terms, drop_repeated_title, shorten, split_sentences

NOW = datetime(2026, 12, 22, 15, 0, tzinfo=timezone.utc)
SOURCES = read_json(SOURCES_PATH)


def article(title, source="A", summary="", hours=1, feed="https://a.fr/rss", **extra):
    slug = "".join(c if c.isalnum() else "-" for c in title)
    return Article(title, f"https://{source}.fr/{slug}", source, summary, NOW - timedelta(hours=hours), feeds={feed}, **extra)


def photo(width=1200, height=700, seed=1):
    rng = random.Random(seed)
    image = Image.new("RGB", (24, 14))
    image.putdata([tuple(rng.randrange(256) for _ in range(3)) for _ in range(24 * 14)])
    return image.resize((width, height), Image.Resampling.BICUBIC)


def encode(image, kind="PNG"):
    buffer = io.BytesIO()
    image.save(buffer, kind)
    return buffer.getvalue()


class TextTest(unittest.TestCase):
    def test_clean_summary(self):
        self.assertEqual(clean_summary("&lt;p&gt;L&#8217;été&lt;/p&gt; [&#8230;]"), "L’été…")
        self.assertEqual(clean_summary("<p>Bonjour.</p><p>L’article Truc est apparu en premier sur Site.</p>"), "Bonjour.")
        self.assertEqual(clean_summary("VIDÉO - Une phrase."), "Une phrase.")

    def test_sentences_respect_abbreviations(self):
        self.assertEqual(split_sentences("M. Dupont arrive. Il parle. Fin"), ["M. Dupont arrive.", "Il parle.", "Fin"])

    def test_shorten(self):
        self.assertEqual(shorten("Un. Deux. Trois.", 2), "Un. Deux.")
        cut = shorten("mot " * 200, 1)
        self.assertTrue(cut.endswith("mot…") and len(cut) <= 241)

    def test_terms_ignore_accents_plural_and_partial_words(self):
        pattern = compile_terms(["vélo", "IA", "jeu vidéo"])
        self.assertEqual(count_terms(pattern, "Les VÉLOS et l'IA"), 2)
        self.assertEqual(count_terms(pattern, "Le viaduc de Velocity"), 0)
        self.assertIsNone(compile_terms([]))

    def test_repeated_title(self):
        self.assertEqual(drop_repeated_title("Titre. Le reste", "Titre"), "Le reste")


class ConfigTest(unittest.TestCase):
    def test_template_is_valid(self):
        self.assertEqual(len(parse_config(read_json(TEMPLATE_PATH), SOURCES).topics), 3)

    def test_legacy_query(self):
        config = parse_config({"topics": [{"name": "X", "query": "Veille technologique, IA, tricot"}]}, SOURCES)
        topic = config.topics[0]
        self.assertIn("https://next.ink/feed/", [f.url for f in topic.feeds])
        self.assertEqual(topic.keywords, ["tricot"])

    def test_errors_are_explicit(self):
        for topic in ({"name": "X"}, {"name": "X", "categories": ["zzz"]}, {"name": "X", "feeds": ["file:///c:/x"]},
                      {"name": "X", "mode": "zzz", "keywords": ["a"]}, {"categories": ["tech"]}):  # fmt: skip
            with self.subTest(topic=topic), self.assertRaises(ConfigError):
                parse_config({"topics": [topic]}, SOURCES)


class FeedTest(unittest.TestCase):
    def test_rss_with_media_and_html_entities(self):
        data = """<?xml version="1.0"?><rss xmlns:media="http://search.yahoo.com/mrss/"><channel><title>S</title><item>
        <title>L&eacute;gende & suite</title><link>https://s.fr/a?utm_source=rss&amp;id=2#xtor=RSS-8</link>
        <pubDate>Tue, 22 Dec 2026 15:02:01 +0100</pubDate><description><![CDATA[<b>Texte</b>]]></description>
        <media:content url="https://s.fr/p.jpg" width="100"/><media:content url="https://s.fr/g.jpg" width="900"/>
        </item></channel></rss>""".encode()
        [item] = parse_feed(data, Feed("S", "https://s.fr/rss", "Tech"))
        self.assertEqual((item.title, item.url, item.summary), ("Légende & suite", "https://s.fr/a?id=2", "Texte"))
        self.assertEqual(item.images, ["https://s.fr/g.jpg", "https://s.fr/p.jpg"])
        self.assertEqual(item.published.astimezone(timezone.utc).hour, 14)

    def test_atom(self):
        data = b"""<feed xmlns="http://www.w3.org/2005/Atom"><title>F</title><entry><title>T</title>
        <link rel="self" href="https://f.fr/self"/><link rel="alternate" href="/a"/><updated>2026-12-22T10:00:00Z</updated>
        </entry></feed>"""
        [item] = parse_feed(data, Feed("", "https://f.fr/atom"))
        self.assertEqual((item.url, item.source), ("https://f.fr/a", "F"))

    def test_search_result_reveals_real_address(self):
        data = b"""<rss xmlns:News="https://www.bing.com/news"><channel><item><title>T</title>
        <link>http://www.bing.com/news/apiclick.aspx?ref=x&amp;url=https%3a%2f%2fjournal.fr%2fa&amp;c=1</link>
        <News:Source>Journal via MSN</News:Source><News:Image>http://www.bing.com/th?id=1&amp;pid=News</News:Image>
        </item></channel></rss>"""
        [item] = parse_feed(data, Feed("Recherche", "https://www.bing.com/x"), from_search=True)
        self.assertEqual((item.url, item.source), ("https://journal.fr/a", "Journal"))
        self.assertIn("w=1000", item.images[0])

    def test_unsafe_links_are_dropped(self):
        data = b"<rss><channel><item><title>T</title><link>javascript:alert(1)</link></item></channel></rss>"
        self.assertEqual(parse_feed(data, Feed("S", "https://s.fr/rss")), [])

    def test_canonical_url(self):
        self.assertEqual(canonical_url("https://s.fr/a?at_medium=x#frag"), "https://s.fr/a")


class RankingTest(unittest.TestCase):
    def test_same_event_is_grouped_and_promoted(self):
        items = [
            article("Incendie du RER B à Massy : le trafic interrompu", "A"),
            article("RER B : trafic interrompu après l'incendie de Massy", "B"),
            article("Le musée du Louvre augmente ses tarifs", "C"),
        ]
        stories = group(items, Similarity(items), None, None, NOW)
        self.assertEqual([len(s.articles) for s in stories], [2, 1])

    def test_pick_varies_sources(self):
        titles = ["Budget voté", "Grève des trains", "Tempête en Bretagne", "Louvre fermé"]
        items = [article(t, "A" if i < 3 else "B", hours=1 + i * 0.1) for i, t in enumerate(titles)]
        similarity = Similarity(items)
        chosen = pick(group(items, similarity, None, None, NOW), 2, similarity)
        self.assertEqual({s.main.source for s in chosen}, {"A", "B"})

    def test_topic_filters(self):
        config = parse_config({"exclude": ["promo"], "topics": [{"name": "V", "keywords": ["vélo"]}]}, SOURCES)
        items = [
            article("Un vélo volé"),
            article("Promo sur un vélo"),
            article("Le vélo déjà paru hier"),
            article("Rien à voir", summary="Il est venu à vélo."),
            article("Un vieux vélo", hours=24 * 30),
        ]
        stories = rank_topic(config.topics[0], items, Similarity(items), config, NOW, {items[2].url})
        self.assertEqual([s.main.title for s in stories], ["Un vélo volé"])


class ImageTest(unittest.TestCase):
    def test_rejects_unsuitable_pictures(self):
        logo = Image.new("RGB", (1200, 630), "white")
        ImageDraw.Draw(logo).rectangle((500, 250, 700, 380), fill="red")
        for data in (b"<html>403</html>", encode(photo(200, 150)), encode(photo(1200, 200)), encode(logo)):
            self.assertIsNone(images.open_picture(data))
        self.assertIsNotNone(images.open_picture(encode(photo())))

    def test_fingerprint_survives_resizing(self):
        a, b = images.fingerprint(photo()), images.fingerprint(photo().resize((640, 373)))
        self.assertTrue(images.same_picture(a, b))
        self.assertFalse(images.same_picture(a, images.fingerprint(photo(seed=2))))

    def test_candidates(self):
        urls = ["https://s.fr/logo.png", "data:image/png;base64,x", "https://s.fr/a-300x200.jpg"]
        self.assertEqual(images.candidates(urls), ["https://s.fr/a.jpg", "https://s.fr/a-300x200.jpg"])

    def test_largest_picture_wins(self):
        pictures = {"https://s.fr/p": encode(photo(500, 300)), "https://s.fr/g": encode(photo(900, 500))}
        with mock.patch.object(images, "fetch", lambda url, **_: (pictures[url], {}, url)):
            self.assertEqual(images.best_picture(["https://s.fr/absente", *pictures]).width, 900)


class EditionTest(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)
        public = self.root / "public"
        for name, value in (("DATA_DIR", self.root / "data"), ("PUBLIC_DIR", public), ("IMAGES_DIR", public / "images")):
            patch = mock.patch.object(edition, name, value)
            patch.start()
            self.addCleanup(patch.stop)
        self.config = parse_config({"topics": [{"name": "Test <1>", "feeds": ["https://a.fr/rss"]}]}, SOURCES)
        self.log = []

    def generate(self, articles, picture):
        with (
            mock.patch.object(edition, "fetch_all", lambda *_: (articles, [])),
            mock.patch.object(images, "read_page", lambda _: ([], "Chapô de la page, assez long pour être retenu ici.")),
            mock.patch.object(images, "best_picture", lambda _: picture),
        ):
            return edition.generate(self.config, self.log.append)

    def test_full_run(self):
        items = [article("Titre <script>", "A"), article("Louvre fermé", "B")]
        for item in items:
            item.published = datetime.now(timezone.utc)
        result = self.generate(items, photo())
        saved = result["sections"][0]["items"]
        self.assertEqual(sum(1 for i in saved if i["image"]), 1, "une image répétée est un visuel générique")
        page = (self.root / "public" / "index.html").read_text(encoding="utf-8")
        self.assertNotIn("<script>", page)
        self.assertIn("Titre &lt;script&gt;", page)
        for item in saved:
            for file in (item["image"] or {}).get("files", []):
                self.assertTrue((self.root / "public" / file["path"]).exists())
        # Une seconde exécution le même jour remplace l'édition au lieu de la vider.
        self.assertEqual(len(self.generate(items, photo())["sections"][0]["items"]), 2)
        self.assertEqual(len(list((self.root / "data").glob("*.json"))), 1)

    def test_failure_keeps_existing_edition(self):
        item = article("Louvre fermé")
        item.published = datetime.now(timezone.utc)
        self.generate([item], photo())
        before = (self.root / "public" / "index.html").read_text(encoding="utf-8")
        with self.assertRaises(edition.EditionError):
            self.generate([], None)
        self.assertEqual((self.root / "public" / "index.html").read_text(encoding="utf-8"), before)

    def test_prune_images(self):
        for name in ("2026-01-01", "2026-12-20"):
            (self.root / "public" / "images" / name).mkdir(parents=True)
        edition.prune_images(date(2026, 12, 22), 60)
        self.assertEqual([p.name for p in (self.root / "public" / "images").iterdir()], ["2026-12-20"])


class RenderTest(unittest.TestCase):
    def test_old_edition_format_and_navigation(self):
        def old(slug):
            items = [{"headline": "H", "summary": "S", "source": "X", "source_url": "javascript:x", "published_date": "2026-03-11"}]
            return {"slug": slug, "date_human": slug, "title": "J", "sections": [{"name": "France", "items": items}]}

        pages = render_site([old("2026-03-14"), old("2026-03-13")], Path("absent"))
        self.assertIn('href="../editions/2026-03-14.html"', pages["editions/2026-03-13.html"])
        self.assertIn("11 mars 2026", pages["index.html"])
        self.assertNotIn("javascript:", json.dumps(pages))

    def test_published_label(self):
        day = date(2026, 12, 22)
        self.assertEqual(format_published({"published_at": "2026-12-22T09:05:00+01:00"}, day), "9 h 05")
        self.assertEqual(format_published({"published_at": "2026-12-21T18:20:00+01:00"}, day), "hier, 18 h 20")
        self.assertEqual(format_published({"published_at": "2026-12-01T18:20:00+01:00"}, day), "1er décembre")
        self.assertEqual(format_published({}, day), "")


if __name__ == "__main__":
    unittest.main()
