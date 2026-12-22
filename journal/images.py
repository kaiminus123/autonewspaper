"""Illustrations : on récupère la vraie photo de l'article, on la contrôle et on la garde en local."""
import hashlib
import io
import re
import warnings
from html.parser import HTMLParser
from urllib.parse import urljoin, urlsplit

from PIL import Image, ImageOps

from .feeds import fetch, is_http
from .text import clean_summary

MIN_WIDTH, MIN_HEIGHT = 440, 240
GOOD_WIDTH = 1000
SIZES = (1200, 640)
SUSPICIOUS = re.compile(r"(logo|favicon|avatar|placeholder|default[-_.]|sprite|1x1|blank\.)", re.I)

Image.MAX_IMAGE_PIXELS = 60_000_000
warnings.simplefilter("error", Image.DecompressionBombWarning)


class _MetaParser(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.meta = {}

    def handle_starttag(self, tag, attrs):
        if tag == "meta":
            attrs = dict(attrs)
            key = (attrs.get("property") or attrs.get("name") or "").lower()
            if key and attrs.get("content"):
                self.meta.setdefault(key, attrs["content"].strip())


def read_page(url):
    """Image et description que le site publie lui-même pour le partage de l'article."""
    data, headers, final_url = fetch(url, max_bytes=1_500_000, accept="text/html,*/*;q=0.5", attempts=1)
    head = data[:3000].decode("latin-1")
    charset = headers.get_content_charset() or next(iter(re.findall(r'charset=["\']?([\w-]+)', head)), "utf-8")
    try:
        text = data.decode(charset, "replace")
    except LookupError:
        text = data.decode("utf-8", "replace")
    parser = _MetaParser()
    parser.feed(text)
    meta = parser.meta
    images = [meta.get(k) for k in ("og:image:secure_url", "og:image", "og:image:url", "twitter:image", "twitter:image:src")]
    return (
        list(dict.fromkeys(urljoin(final_url, u) for u in images if u)),
        clean_summary(meta.get("og:description") or meta.get("description") or ""),
    )


def candidates(urls):
    """Ajoute l'original des vignettes WordPress (photo-300x200.jpg) et écarte les logos."""
    result = []
    for url in urls:
        if not is_http(url) or SUSPICIOUS.search(urlsplit(url).path):
            continue
        original = re.sub(r"-\d{2,4}x\d{2,4}(?=\.(?:jpe?g|png|webp)$)", "", url, flags=re.I)
        result += [original, url]
    return list(dict.fromkeys(result))


def fingerprint(image):
    """Empreinte visuelle (dHash 64 bits), stable malgré les recadrages de taille et la compression."""
    small = image.convert("L").resize((9, 8), Image.Resampling.LANCZOS)
    pixels = small.tobytes()
    bits = 0
    for row in range(8):
        for col in range(8):
            bits = bits << 1 | (pixels[row * 9 + col] > pixels[row * 9 + col + 1])
    return f"{bits:016x}"


def same_picture(a, b):
    return (int(a, 16) ^ int(b, 16)).bit_count() <= 5


def is_flat(image):
    """Vrai pour un logo ou un aplat : une seule couleur occupe l'essentiel de l'image."""
    small = image.convert("RGB").resize((64, 36), Image.Resampling.BILINEAR).quantize(16)
    return max(count for count, _ in small.getcolors()) > 0.62 * 64 * 36


def open_picture(data):
    """Renvoie l'image décodée, ou None si elle ne convient pas comme illustration."""
    try:
        image = Image.open(io.BytesIO(data))
        width, height = image.size
        if width < MIN_WIDTH or height < MIN_HEIGHT or not 0.6 <= width / height <= 3:
            return None
        image = ImageOps.exif_transpose(image)
        if image.mode in ("RGBA", "LA", "P"):
            image = image.convert("RGBA")
            background = Image.new("RGBA", image.size, "white")
            image = Image.alpha_composite(background, image)
        image = image.convert("RGB")
    except (OSError, ValueError, SyntaxError, Image.DecompressionBombError, Image.DecompressionBombWarning):
        return None
    return None if is_flat(image) else image


def best_picture(urls):
    """Première image assez grande, sinon la plus large des images acceptables."""
    best = None
    for url in candidates(urls)[:6]:
        try:
            data, _, _ = fetch(url, max_bytes=12_000_000, accept="image/avif,image/webp,image/*", attempts=1)
        except Exception:  # image absente ou refusée : on tente la suivante
            continue
        image = open_picture(data)
        if image and (best is None or image.width > best.width):
            best = image
        if best and best.width >= GOOD_WIDTH:
            break
    return best


def save_picture(image, url, folder):
    """Enregistre une version large et une vignette en WebP ; renvoie la description pour la page."""
    folder.mkdir(parents=True, exist_ok=True)
    name = hashlib.sha256(url.encode()).hexdigest()[:16]
    files = []
    for size in SIZES:
        width = min(size, image.width)
        if files and width == files[-1]["width"]:
            continue
        height = round(image.height * width / image.width)
        path = folder / f"{name}-{width}.webp"
        image.resize((width, height), Image.Resampling.LANCZOS).save(path, "WEBP", quality=80, method=5)
        files.append({"path": f"images/{folder.name}/{path.name}", "width": width})
    return {"files": files, "width": image.width, "height": image.height, "hash": fingerprint(image)}
