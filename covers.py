"""Multi-source cover art: SteamGridDB (optional key), Steam, Wikipedia, Bing, then the .exe icon."""
import ctypes
import difflib
import html
import json
import re
import urllib.parse
import urllib.request

from PyQt6.QtCore import QBuffer, QByteArray, QIODevice, QRect, Qt
from PyQt6.QtGui import QColor, QImage, QLinearGradient, QPainter

JUNK = (r"\b(portable|demo|beta|deluxe edition|test server|xbox|"
        r"windows|win64|x64|x86|qt|goty|multi\d+|build[ ._]*\d+)\b")
ROMAN = {"3": "III", "4": "IV", "5": "V", "6": "VI"}


def clean_title(name):
    t = re.sub(r"\[[^\]]*\]|\([^)]*\)", " ", name)
    t = re.sub(r"(?i)\bv\d+(\.\d+)+[a-z]?\b|\b\d+\.\d+\.\d+[.\d]*\b|\blauncher [\d.]+$", " ", t)
    t = re.sub(r"[._]+", " ", t)
    t = re.sub(r"(?i)" + JUNK, " ", t)
    t = re.sub(r"(?i)\bgta[ -]?(\d|IV|VI|V)\b",
               lambda m: "Grand Theft Auto " + ROMAN.get(m[1], m[1].upper()), t)
    t = re.sub(r"(?<![A-Za-z0-9])-+|-+(?![A-Za-z0-9])", " ", t)
    t = re.sub(r"(?i)^minecraft\b.*(launcher|for|edition)\b.*", "Minecraft", t.strip())
    return re.sub(r"\s+", " ", t).strip(" -:") or name


def _get(url, headers=None):
    request = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0 KestrelLauncher/2.0", **(headers or {})})
    with urllib.request.urlopen(request, timeout=10) as response:
        return response.read(8_000_000)


def _json(url, headers=None):
    return json.loads(_get(url, headers))


def _norm(s):
    return re.sub(r"[^a-z0-9]+", " ", s.lower()).strip()


def matches(wanted, found):
    """Same game? Sequel numbers must agree, so Madden 26 never matches Madden 25."""
    a, b = _norm(wanted), _norm(found)
    if re.findall(r"\d+", a) != re.findall(r"\d+", b):
        return False
    return a.replace(" ", "") == b.replace(" ", "") or difflib.SequenceMatcher(None, a, b).ratio() >= 0.86


def steam_ids(title):
    term = urllib.parse.quote(title)
    items = _json(f"https://store.steampowered.com/api/storesearch/?term={term}&l=english&cc=US")["items"]
    return [(str(i["id"]), i["name"]) for i in items]


def steam_urls(appid):
    base = f"https://cdn.cloudflare.steamstatic.com/steam/apps/{appid}/"
    yield base + "library_600x900_2x.jpg"
    yield base + "library_600x900.jpg"
    try:  # newer games keep their art under hashed paths
        query = urllib.parse.quote(json.dumps({"ids": [{"appid": int(appid)}], "data_request": {"include_assets": True},
                                               "context": {"language": "english", "country_code": "US"}}))
        item = _json(f"https://api.steampowered.com/IStoreBrowseService/GetItems/v1?input_json={query}")
        assets = item["response"]["store_items"][0]["assets"]
        for name in ("library_capsule_2x", "library_capsule"):
            if assets.get(name):
                yield ("https://shared.akamai.steamstatic.com/store_item_assets/"
                       + assets["asset_url_format"].replace("${FILENAME}", assets[name]))
    except (OSError, ValueError, KeyError, IndexError):
        pass
    yield base + "header.jpg"


def steamgriddb_urls(title, key):
    if not key:
        return
    auth, api = {"Authorization": f"Bearer {key}"}, "https://www.steamgriddb.com/api/v2"
    hits = _json(f"{api}/search/autocomplete/{urllib.parse.quote(title, safe='')}", auth)["data"]
    if hits and matches(title, hits[0]["name"]):
        for grid in _json(f"{api}/grids/game/{hits[0]['id']}?dimensions=600x900", auth)["data"][:4]:
            yield grid["url"]


def wikipedia_urls(title):
    query = urllib.parse.urlencode({"action": "query", "format": "json", "generator": "search", "gsrlimit": 5,
                                    "gsrsearch": f"{title} video game", "prop": "pageimages",
                                    "piprop": "thumbnail", "pithumbsize": 600, "pilicense": "any"})
    pages = _json(f"https://en.wikipedia.org/w/api.php?{query}").get("query", {}).get("pages", {})
    for page in sorted(pages.values(), key=lambda p: p["index"]):
        if "thumbnail" in page and matches(title, re.sub(r" \((\d+ )?video game\)$", "", page["title"])):
            yield page["thumbnail"]["source"]


def bing_urls(title, strict=True):
    query = urllib.parse.urlencode({"q": f"{title} video game cover art", "qft": "+filterui:aspect-tall",
                                    "adlt": "strict"})
    page = _get(f"https://www.bing.com/images/search?{query}").decode("utf-8", "ignore")
    words = [w for w in _norm(title).split() if len(w) > 1]
    for block in re.findall(r'\bm="(\{[^"]+\})"', page):
        try:
            data = json.loads(html.unescape(block))
            label = _norm(data.get("t", "") + " " + data.get("purl", ""))
            if not strict or all(w in label for w in words):
                yield data["murl"]
        except (ValueError, KeyError):
            continue


def load_image(data):
    image = QImage.fromData(data)
    return None if image.isNull() or image.width() < 200 else image


def compose(image, icon=False):
    """Fit any picture into 600x900: tall art is cropped; wide art and icons sit on a blurred backdrop."""
    canvas = QImage(600, 900, QImage.Format.Format_RGB32)
    canvas.fill(QColor("#1b2030"))
    cover = Qt.AspectRatioMode.KeepAspectRatioByExpanding
    smooth = Qt.TransformationMode.SmoothTransformation
    painter = QPainter(canvas)
    painter.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)

    def fill(picture):
        scaled = picture.scaled(600, 900, cover, smooth)
        painter.drawImage((600 - scaled.width()) // 2, (900 - scaled.height()) // 2, scaled)

    if not icon and 0.55 <= image.width() / image.height() <= 0.85:
        fill(image)
    else:
        fill(image.scaled(16, 24, cover, smooth))
        shade = QLinearGradient(0, 0, 0, 900)
        shade.setColorAt(0, QColor(20, 30, 50, 90))
        shade.setColorAt(1, QColor(10, 12, 20, 220))
        painter.fillRect(canvas.rect(), shade)
        front = image.scaled(300 if icon else 560, 300 if icon else 700,
                             Qt.AspectRatioMode.KeepAspectRatio, smooth)
        painter.drawImage(QRect((600 - front.width()) // 2, (900 - front.height()) // 2,
                                front.width(), front.height()), front)
    painter.end()
    return canvas


def _attempt(urls):
    """Yield (url, image) for each URL that downloads and decodes; errors just skip."""
    try:
        for url in urls:
            try:
                image = load_image(_get(url))
            except (OSError, ValueError):
                continue
            if image:
                yield url, image
    except (OSError, ValueError, KeyError, TypeError):
        return


def find_cover(title, appid="", key=""):
    """Best online cover as a 600x900 QImage, or None."""
    name = clean_title(title)

    def steam_match():
        if appid:
            yield from steam_urls(appid)
            return
        hit = next((i for i, n in steam_ids(name) if matches(name, n)), None)
        if hit:
            yield from steam_urls(hit)

    backup = None  # wide art is only used when no source has a real poster
    for source in (steamgriddb_urls(name, key), steam_match(), wikipedia_urls(name), bing_urls(name)):
        for index, (_, image) in enumerate(_attempt(source)):
            if image.height() > image.width():
                return compose(image)
            backup = backup or image
            if index >= 2:
                break
    return compose(backup) if backup else None


def candidates(query, key="", limit=6):
    """Up to `limit` (label, 600x900 QImage) choices for the picker."""
    name = clean_title(query)

    def steam():
        for appid, _ in steam_ids(name)[:2]:
            yield next((u for u, _ in _attempt(steam_urls(appid))), "")

    results, seen = [], set()
    for label, source, quota in (("SteamGridDB", steamgriddb_urls(name, key), 3), ("Steam", steam(), 2),
                                 ("Wikipedia", wikipedia_urls(name), 1), ("Web", bing_urls(name), limit)):
        taken = 0
        for url, image in _attempt(u for u in source if u and u not in seen):
            seen.add(url)
            if label == "Web" and image.height() <= image.width():
                continue
            results.append((label, compose(image)))
            taken += 1
            if taken >= quota or len(results) >= limit:
                break
        if len(results) >= limit:
            break
    return results


def hero_urls(appid):
    base = f"https://cdn.cloudflare.steamstatic.com/steam/apps/{appid}/"
    yield base + "library_hero.jpg"
    assets = {}
    try:  # newer games keep their art under hashed paths
        query = urllib.parse.quote(json.dumps({"ids": [{"appid": int(appid)}], "data_request": {"include_assets": True},
                                               "context": {"language": "english", "country_code": "US"}}))
        item = _json(f"https://api.steampowered.com/IStoreBrowseService/GetItems/v1?input_json={query}")
        assets = item["response"]["store_items"][0]["assets"]
    except (OSError, ValueError, KeyError, IndexError):
        pass
    hashed = "https://shared.akamai.steamstatic.com/store_item_assets/"
    for name in ("library_hero_2x", "library_hero", None, "header"):
        if name is None:
            yield base + "header.jpg"
        elif assets.get(name):
            yield hashed + assets["asset_url_format"].replace("${FILENAME}", assets[name])


def wallpaper_urls(name):
    query = urllib.parse.urlencode({"q": f"{name} game wallpaper 16:9", "qft": "+filterui:aspect-wide",
                                    "adlt": "strict"})
    page = _get(f"https://www.bing.com/images/search?{query}").decode("utf-8", "ignore")
    words = [w for w in _norm(name).split() if len(w) > 1 or w.isdigit()]
    for block in re.findall(r'\bm="(\{[^"]+\})"', page):
        try:
            data = json.loads(html.unescape(block))
            label = _norm(data.get("t", "") + " " + data.get("purl", "")).split()
            if words and all(w in label for w in words):  # whole words, so "uno" is not "unofficial"
                yield data["murl"]
        except (ValueError, KeyError):
            continue


def find_hero(title, appid=""):
    """A landscape banner as a QImage, or None."""
    name = clean_title(title)
    appid = appid or {"fall guys": "1097150"}.get(_norm(name), "")  # delisted from store search
    if not appid:
        try:
            appid = next((i for i, n in steam_ids(name) if matches(name, re.sub(r"(?i)\bea sports\b", "", n))), "")
        except (OSError, ValueError, KeyError):
            appid = ""
    if appid:
        for _, image in _attempt(hero_urls(appid)):
            if image.width() > image.height():
                return image
    for index, (_, image) in enumerate(_attempt(wallpaper_urls(name))):
        if image.width() >= 1000 and 1.5 <= image.width() / image.height() <= 3.5:
            return image
        if index >= 15:
            break
    return None


def icon_cover(exe):
    """The largest icon inside the .exe, on a blurred card. None if there is none."""
    handle, ident = ctypes.c_void_p(), ctypes.c_uint()
    extract = ctypes.windll.user32.PrivateExtractIconsW
    count = extract(ctypes.c_wchar_p(exe), 0, 256, 256, ctypes.byref(handle), ctypes.byref(ident), 1, 0)
    if count in (0, 0xFFFFFFFF, -1) or not handle.value:
        return None
    try:
        image = QImage.fromHICON(handle.value)
        return None if image.isNull() else compose(image, icon=True)
    finally:
        ctypes.windll.user32.DestroyIcon(handle)


def png_bytes(image):
    data = QByteArray()
    buffer = QBuffer(data)
    buffer.open(QIODevice.OpenModeFlag.WriteOnly)
    image.save(buffer, "JPG", 92)
    return bytes(data)
