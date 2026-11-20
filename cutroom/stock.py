"""cutroom stock: B-roll from seven sources behind one shape (DESIGN-2.md 6.1, "How a cutaway is chosen and placed").

  cutroom stock search "<what the picture shows>" [--upright|--wide|--square] [--sources pexels,...] [--dir DIR] [--n 8]
  cutroom stock sheet SEARCH.json [--ids ID,ID,...] [--out FILE]
  cutroom stock frames ID [--dir DIR] [--every 3] [--from 0] [--seconds 60] [--out FILE]
  cutroom stock get ID [--dir DIR] [--upright|--wide|--square|--size WxH] [--fps N] [--from S] [--seconds N] [--like FILE]

`search` asks every source in SOURCES for videos (Openverse for stills) and writes DIR/stock/<what>.json:
each candidate in one shape (its id, source, page, maker, licence, the credit its licence asks for, its
size, length, frame rate where known and a small picture) and each file refused with its reason. Pexels,
Pixabay and Coverr need a key (cutroom/keys.py). A search that would use a missing key still asks every
other source, writes what they gave, prints the `hydra key` line for each missing key and ends with exit
code 3. A shape keeps the candidates of that shape: through the source's own filter where it has one
(Pexels, Openverse), else by the size its answer gives; a candidate of unknown size stays.

`sheet` lays 10 to 30 candidates of one search on one sheet by their small pictures. `frames` shows one
clip every few seconds, to choose the in-point where the motion has begun. `get` takes the file that
covers the frame at the video's frame rate or twice it (the smallest such) and fetches the span it keeps
into DIR/stock/originals/. It crops the span, makes it silent and brings it to the video's rate and toward
the main picture's brightness and colour. It writes DIR/stock/<id>.mp4, the file's line in DIR/credits.json
and DIR/stock/originals/<id>.json, from which render.py crops each format's shape from the original with the
same gains (cutroom/broll.py). A still is fetched whole, matched and written as DIR/stock/<id>.jpg.

The sheet and the frames are oneshot-video's `stock.py`, drawn with OpenCV, since this Mac's ffmpeg has no
`drawtext`. Requests name the tool and its public repository in their user agent and nothing personal, as
Wikimedia's user agent policy asks of a client that fetches its files.
"""
import argparse
import datetime
import hashlib
import html
import http.client
import json
import re
import subprocess
import tempfile
import time
import urllib.error
import urllib.parse
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from pathlib import Path
from typing import Callable

from cutroom import keys

UA = "cutroom/2 (https://github.com/kvrancic/cutroom)"
TIMEOUT = 30                  # s for one request
SHAPES = {"upright": (1080, 1920), "wide": (1920, 1080), "square": (1080, 1080)}
N = 8                         # candidates from each source
SHEET = (10, 30)              # candidates on one sheet: fewest, most
EVERY = 3                     # s between frames
SPAN = 60                     # s of a clip that `frames` shows
SECONDS = 20                  # s that `get` keeps (oneshot-video's)
TOWARD = 0.5                  # how far `get` moves each colour channel's mean toward the main picture's, in log terms
GAIN = (0.8, 1.25)            # ...and the most it changes any channel
JOB_SEARCHES = 60             # a job's searches: 4 to 8 a slot (oneshot-video's from-scratch.md) for up to ten slots
PIXABAY_CACHE = 24 * 3600     # s Pixabay asks for its answers to be kept
USABLE = ("pd", "cc0", "by")  # the licences Commons, the Internet Archive and Openverse are taken under


class StockError(Exception):
    """A source or a file that failed."""


class WrongCall(StockError):
    """A call that names a source, a search or a candidate that does not exist."""


class MissingKey(Exception):
    """A verb needs a key this Mac lacks."""


# ---------------------------------------------------------------- the network

def address(url):
    """A URL with its spaces and other unsafe characters escaped; what is escaped already stays."""
    return urllib.parse.quote(url, safe=":/?#[]@!$&'()*+,;=%~")


def fetch(url, headers=None, timeout=TIMEOUT):
    """GET a URL: (its lowercased headers and its body). The tests replace this, so the suite never reaches the network."""
    req = urllib.request.Request(address(url), headers={"User-Agent": UA, **(headers or {})})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return {k.lower(): v for k, v in r.headers.items()}, r.read()


def ask_json(url, headers=None):
    """A source's answer as JSON, with its headers. A failure says what the source answered and never the request."""
    try:
        head, body = fetch(url, headers)
    except urllib.error.HTTPError as e:
        raise StockError(f"it answered {e.code} {e.reason}") from None
    except (urllib.error.URLError, OSError, http.client.HTTPException) as e:
        raise StockError(f"it could not be reached ({getattr(e, 'reason', e)})") from None
    try:
        return json.loads(body), head
    except ValueError:
        raise StockError("its answer is not JSON") from None


def unsigned(text):
    """`text` with the query of each address in it taken out, so a signed address (Coverr's) is never printed."""
    return re.sub(r"(\w+://[^\s?]+)\?\S*?(?=[:.]?(?:\s|$))", r"\1", text)


def download(url, path, timeout=600):
    """Fetch a file to `path` through a temporary name, so a broken download leaves nothing."""
    part = path.with_name(path.name + ".part")
    req = urllib.request.Request(address(url), headers={"User-Agent": UA})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r, open(part, "wb") as f:
            while chunk := r.read(1 << 20):
                f.write(chunk)
    except (urllib.error.URLError, OSError, http.client.HTTPException) as e:
        part.unlink(missing_ok=True)
        said = f"{getattr(e, 'code', '')} {getattr(e, 'reason', e)}".strip()
        raise StockError(f"the file could not be fetched: {said}") from None
    part.rename(path)
    return path


def media(url):
    """ffmpeg's arguments to read a file at `url`: the user agent goes with an address on the web."""
    return (["-user_agent", UA, "-i", address(url)] if url.startswith("http") else ["-i", url.removeprefix("file://")])


# ---------------------------------------------------------------- licences

def licence(text):
    """(code, version) of a licence given by its short name or its address. The code is pd, cc0, by, by-sa, by-nc,
    by-nd, by-nc-sa or by-nc-nd; "" where nothing is stated; the text itself where it is none of these."""
    t = html.unescape(text or "").strip().lower()
    if not t:
        return "", ""
    m = re.search(r"creativecommons\.org/(licenses|publicdomain)/([a-z-]+)/?([\d.]*)", t)
    if m:
        kind, part, version = m.groups()
        if kind == "publicdomain":
            return ("cc0" if part == "zero" else "pd"), version
        return ("pd" if part == "publicdomain" else part), version
    if re.match(r"(public domain|pdm?\b|pd-)", t):
        return "pd", ""
    if re.match(r"(cc0|cc-zero)", t):
        return "cc0", ""
    m = re.match(r"cc[ -](by(?:-(?:nc|nd|sa))*)(?:[ -]([\d.]+))?", t)
    return (m.group(1), m.group(2) or "") if m else (t, "")


def licence_name(code, version):
    if code == "pd":
        return "Public domain"
    if code == "cc0":
        return "CC0 1.0"
    return f"CC {code.upper()} {version}".strip() if code.startswith("by") else code


def refusal(code, name):
    """Why a file under this licence is refused, or None for public domain, CC0 and CC BY."""
    if code in USABLE:
        return None
    if not code:
        return "it states no licence"
    parts = code.split("-")
    if parts[0] == "by" and "nc" in parts:
        return f"{name} does not allow commercial use"
    if parts[0] == "by" and "nd" in parts:
        return f"{name} allows no changes; a crop or a move is one"
    if parts[0] == "by" and "sa" in parts:
        return f"{name} asks that the whole video carry the same licence"
    return f"{name} is not public domain, CC0 or CC BY"


def plain(text):
    """Text from a source's HTML: tags taken out, entities read, spaces joined."""
    return re.sub(r"\s+", " ", html.unescape(re.sub(r"<[^>]+>", " ", text or ""))).strip()


# ---------------------------------------------------------------- the one shape

def shape_of(w, h):
    r = w / h
    return "upright" if r < 0.8 else "wide" if r > 1.25 else "square"


def found(source, sid, *, title, page, maker, licence, licence_url, credit, required, width=None, height=None,
          seconds=None, fps=None, picture=None, files=(), kind="video", notes=None, **more):
    """A candidate in the one shape every source gives."""
    return {"id": f"{source}-{re.sub(r'[^A-Za-z0-9._-]+', '_', str(sid))}", "source": source, "kind": kind,
            "title": title, "page": page, "maker": maker or None,
            "licence": licence, "licenceUrl": licence_url, "credit": credit, "creditRequired": required,
            "width": width, "height": height, "seconds": seconds, "fps": fps, "picture": picture, "files": list(files),
            "notes": notes or SOURCES[source].notes, **more}


def number(v):
    try:
        return float(v)
    except (TypeError, ValueError):
        return None


def seconds_of(text):
    """Seconds from "0:01:00", "21:43", "28.03 s" or "1303.6"."""
    t = str(text or "").strip().removesuffix(" s")
    if ":" in t:
        total = 0.0
        for part in t.split(":"):
            total = total * 60 + (number(part) or 0)
        return total
    return number(t)


# ---------------------------------------------------------------- the seven sources

def pexels(query, shape, n, key, folder):
    """Pexels' video search (https://www.pexels.com/api/documentation/, "Search for Videos")."""
    q = {"query": query, "per_page": min(n, 80)}
    if shape:
        q["orientation"] = {"upright": "portrait", "wide": "landscape", "square": "square"}[shape]
    data, head = ask_json("https://api.pexels.com/v1/videos/search?" + urllib.parse.urlencode(q), {"Authorization": key})
    out = []
    for v in data.get("videos", []):
        files = [{"url": f["link"], "width": f["width"], "height": f["height"], "fps": f.get("fps")}
                 for f in v.get("video_files", []) if f.get("file_type") == "video/mp4" and f.get("width")]
        maker = (v.get("user") or {}).get("name")
        pictures = v.get("video_pictures") or [{}]
        slug = v["url"].rstrip("/").split("/")[-1].rsplit("-", 1)[0].replace("-", " ")
        out.append(found("pexels", v["id"], title=slug, page=v["url"], maker=maker, licence="Pexels License",
                         licence_url="https://www.pexels.com/license/", credit=f"Video by {maker} on Pexels",
                         required=False, width=v.get("width"), height=v.get("height"), seconds=v.get("duration"),
                         fps=max((f["fps"] for f in files if f.get("fps")), default=None),
                         picture=pictures[0].get("picture") or v.get("image"), files=files))
    remaining = head.get("x-ratelimit-remaining")
    warnings = []
    if remaining is not None and int(remaining) < JOB_SEARCHES:
        reset = datetime.datetime.fromtimestamp(int(head.get("x-ratelimit-reset") or 0)).strftime("%d %B %Y")
        warnings.append(f"! Pexels has {remaining} requests left this month, fewer than the {JOB_SEARCHES} a job of B-roll "
                        f"makes; it renews on {reset}; Pexels raises the limit for free on request")
    return {"candidates": out, "warnings": warnings, "remaining": None if remaining is None else int(remaining)}


def pixabay(query, shape, n, key, folder):
    """Pixabay's video search (https://pixabay.com/api/docs/, "Search Videos"). Its answers are kept 24 hours in the
    project, as Pixabay asks; the cached answer never holds the key."""
    params = {"q": query[:100], "per_page": max(3, min(200, n * 3)), "safesearch": "true"}
    name = hashlib.sha1(urllib.parse.urlencode(sorted(params.items())).encode()).hexdigest()[:16]
    cache = Path(folder) / "stock" / "cache" / f"pixabay-{name}.json"
    cached = cache.is_file() and time.time() - cache.stat().st_mtime < PIXABAY_CACHE
    if cached:
        data = json.loads(cache.read_text())
    else:
        data, _ = ask_json("https://pixabay.com/api/videos/?" + urllib.parse.urlencode({"key": key, **params}))
        cache.parent.mkdir(parents=True, exist_ok=True)
        cache.write_text(json.dumps(data))
    out = []
    for h in data.get("hits", []):
        sizes = [h["videos"][s] for s in ("large", "medium", "small", "tiny") if (h.get("videos", {}).get(s) or {}).get("url")]
        if not sizes:
            continue
        files = [{"url": s["url"], "width": s.get("width") or None, "height": s.get("height") or None, "fps": None} for s in sizes]
        top = max(sizes, key=lambda s: (s.get("width") or 0) * (s.get("height") or 0))
        maker = h.get("user")
        out.append(found("pixabay", h["id"], title=h.get("tags"), page=h.get("pageURL"), maker=maker,
                         licence="Pixabay Content License", licence_url="https://pixabay.com/service/license-summary/",
                         credit=f"Video by {maker} from Pixabay", required=False, width=top.get("width"),
                         height=top.get("height"), seconds=h.get("duration"),
                         picture=next((s["thumbnail"] for s in reversed(sizes) if s.get("thumbnail")), None), files=files))
    return {"candidates": out, "cached": cached}


def coverr(query, shape, n, key, folder):
    """Coverr's video search (https://api.coverr.co/docs/videos/). Its file addresses are signed for the key, so they
    are asked for when a file is fetched and never written down or printed."""
    data, _ = ask_json("https://api.coverr.co/videos?" + urllib.parse.urlencode({"query": query, "page_size": min(100, n * 3)}),
                       {"x-api-key": key})
    out = []
    for v in data.get("hits", []):
        maker = v.get("creator") or v.get("author")   # the free tier credits the maker where one is listed
        if isinstance(maker, dict):
            maker = maker.get("name")
        out.append(found("coverr", v["id"], title=v.get("title"), page=f"https://coverr.co/videos/{v['id']}", maker=maker,
                         licence="Coverr License", licence_url="https://coverr.co/license",
                         credit=f"Video from Coverr{f' by {maker}' if maker else ''} (coverr.co)", required=True,
                         width=v.get("max_width"), height=v.get("max_height"), seconds=v.get("duration"),
                         picture=v.get("thumbnail") or v.get("poster")))
    return {"candidates": out}


def coverr_files(c):
    key = keys.value("COVERR_API_KEY")
    if not key:
        raise MissingKey("COVERR_API_KEY")
    v, _ = ask_json(f"https://api.coverr.co/videos/{c['id'].removeprefix('coverr-')}", {"x-api-key": key})
    urls = v.get("urls") or {}
    return [f for f in ({"url": urls.get("mp4_download") or urls.get("mp4"), "width": v.get("max_width"),
                         "height": v.get("max_height"), "fps": None},
                        {"url": urls.get("mp4_preview"), "width": None, "height": None, "fps": None}) if f["url"]]


COMMONS = "https://commons.wikimedia.org/w/api.php?"


def commons(query, shape, n, key, folder):
    """Wikimedia Commons' file search for videos, with each file's licence and whether it asks for a credit."""
    params = {"action": "query", "format": "json", "formatversion": 2, "generator": "search", "gsrnamespace": 6,
              "gsrsearch": f"{query} filetype:video", "gsrlimit": min(50, n * 3), "prop": "videoinfo",
              "viprop": "url|size|mime|extmetadata|derivatives", "viurlwidth": 480}
    data, _ = ask_json(COMMONS + urllib.parse.urlencode(params))
    out, refused = [], []
    for p in sorted(data.get("query", {}).get("pages", []), key=lambda p: p.get("index", 0)):
        vi = (p.get("videoinfo") or [{}])[0]
        md = {k: plain(str(v.get("value", "") if isinstance(v, dict) else v)) for k, v in (vi.get("extmetadata") or {}).items()}
        name = md.get("LicenseShortName") or ""
        code, version = licence(name or md.get("LicenseUrl"))
        title, page = p["title"].removeprefix("File:"), vi.get("descriptionurl")
        why = refusal(code, name or "its licence")
        if why:
            refused.append({"id": f"commons-{p['pageid']}", "source": "commons", "title": title, "page": page,
                            "licence": name or None, "reason": why})
            continue
        maker = md.get("Artist") or None
        required = md.get("AttributionRequired") == "true"
        credit = f'"{title}" by {maker}, {name}, via Wikimedia Commons' if maker else None
        files = [{"url": vi["url"], "width": vi.get("width"), "height": vi.get("height"), "fps": None}]
        files += [{"url": d["src"], "width": d.get("width"), "height": d.get("height"), "fps": None}
                  for d in vi.get("derivatives", []) if d.get("src")]
        notes = SOURCES["commons"].notes + (f" Commons marks it: {md['Restrictions']}." if md.get("Restrictions") else "")
        out.append(found("commons", p["pageid"], title=title, page=page, maker=maker, licence=name,
                         licence_url=md.get("LicenseUrl") or None, credit=credit,
                         required=required, width=vi.get("width"), height=vi.get("height"), seconds=vi.get("duration"),
                         picture=vi.get("thumburl"), files=files, notes=notes))
    return {"candidates": out, "refused": refused}


def nasa(query, shape, n, key, folder):
    """NASA's image and video library (https://images.nasa.gov/docs/images.nasa.gov_api_docs.pdf), with each
    video's size, length and frame rate from its metadata.json."""
    data, _ = ask_json("https://images-api.nasa.gov/search?" +
                       urllib.parse.urlencode({"q": query, "media_type": "video", "page_size": n * 2}))
    items = data.get("collection", {}).get("items", [])[:n * 2]

    def one(it):
        d = it["data"][0]
        folder_url = https(it["href"]).rsplit("/", 1)[0]
        try:
            meta, _ = ask_json(folder_url + "/metadata.json")
        except StockError:
            meta = {}
        pictures = sorted((x for x in it.get("links", []) if x.get("render") == "image"), key=lambda x: x.get("width") or 0)
        picture = next((x["href"] for x in pictures if (x.get("width") or 0) >= 400), pictures[-1]["href"] if pictures else None)
        maker = d.get("photographer") or d.get("secondary_creator") or (f"NASA {d['center']}" if d.get("center") else "NASA")
        return found("nasa", d["nasa_id"], title=d.get("title"), page=address(f"https://images.nasa.gov/details/{d['nasa_id']}"),
                     maker=maker, licence="NASA Images and Media Usage Guidelines",
                     licence_url="https://www.nasa.gov/nasa-brand-center/images-and-media/", credit=f"Video: {maker}",
                     required=False, width=meta.get("QuickTime:ImageWidth"), height=meta.get("QuickTime:ImageHeight"),
                     seconds=seconds_of(meta.get("QuickTime:Duration")), fps=number(meta.get("QuickTime:VideoFrameRate")),
                     picture=https(picture) if picture else None, manifest=https(it["href"]))

    with ThreadPoolExecutor(6) as ex:
        return {"candidates": list(ex.map(one, items))}


def https(url):
    return re.sub(r"^http://", "https://", url)


# The order NASA's renditions run in, smallest first, where their sizes are not yet read.
NASA_SIZES = ["mobile", "preview", "small", "medium", "large", "orig"]


def nasa_files(c):
    listed, _ = ask_json(c["manifest"])
    mp4 = sorted({https(u) for u in listed if u.endswith(".mp4")},
                 key=lambda u: next((k for k, s in enumerate(NASA_SIZES) if f"~{s}." in u), len(NASA_SIZES)))
    return [{"url": address(u), "width": c["width"] if "~orig." in u else None,
             "height": c["height"] if "~orig." in u else None, "fps": c["fps"] if "~orig." in u else None} for u in mp4]


VIDEO_FILE = re.compile(r"\.(mp4|m4v|mov|mpeg|mpg|ogv|webm|avi)$", re.I)


def archive(query, shape, n, key, folder):
    """The Internet Archive's search over films whose licence is stated, then each item's list of files."""
    params = [("q", f"({query}) AND mediatype:movies AND licenseurl:*"), ("fl[]", "identifier"), ("fl[]", "title"),
              ("fl[]", "creator"), ("fl[]", "licenseurl"), ("rows", n * 3), ("output", "json")]
    data, _ = ask_json("https://archive.org/advancedsearch.php?" + urllib.parse.urlencode(params))
    usable, refused = [], []
    for d in data.get("response", {}).get("docs", []):
        code, version = licence(d.get("licenseurl"))
        name = licence_name(code, version)
        why = refusal(code, name)
        if why:
            refused.append({"id": f"archive-{d['identifier']}", "source": "archive", "title": d.get("title"),
                            "page": f"https://archive.org/details/{d['identifier']}", "licence": d.get("licenseurl"),
                            "reason": why})
        else:
            usable.append((d, code, name))

    def one(item):
        d, code, name = item
        ident = d["identifier"]
        try:
            listed, _ = ask_json(f"https://archive.org/metadata/{urllib.parse.quote(ident)}/files")
        except StockError:
            return None
        files = [{"url": f"https://archive.org/download/{urllib.parse.quote(ident)}/{urllib.parse.quote(f['name'])}",
                  "width": int(number(f["width"])), "height": int(number(f["height"])), "fps": None,
                  "seconds": seconds_of(f.get("length"))}
                 for f in listed.get("result", []) if VIDEO_FILE.search(f.get("name", ""))
                 and int(number(f.get("width")) or 0) > 0 and int(number(f.get("height")) or 0) > 0]
        if not files:
            return None
        top = max(files, key=lambda f: f["width"] * f["height"])
        maker = d.get("creator")
        maker = ", ".join(maker) if isinstance(maker, list) else maker
        title = d.get("title") if isinstance(d.get("title"), str) else ident
        return found("archive", ident, title=title, page=f"https://archive.org/details/{ident}", maker=maker,
                     licence=name, licence_url=d.get("licenseurl"),
                     credit=f'"{title}" by {maker}, {name}, via the Internet Archive' if maker else None,
                     required=code == "by", width=top["width"], height=top["height"], seconds=top["seconds"],
                     picture=f"https://archive.org/services/img/{urllib.parse.quote(ident)}", files=files)

    with ThreadPoolExecutor(6) as ex:
        out = [c for c in ex.map(one, usable[:n * 2]) if c]
    return {"candidates": out, "refused": refused}


def openverse(query, shape, n, key, folder):
    """Openverse's image search (https://api.openverse.org/v1/), asked for the three licences that allow commercial use
    and changes: CC BY, CC0 and the public domain mark."""
    params = {"q": query[:200], "license": "by,cc0,pdm", "page_size": min(n, 20), "mature": "false"}
    if shape:
        params["aspect_ratio"] = {"upright": "tall", "wide": "wide", "square": "square"}[shape]
    data, _ = ask_json("https://api.openverse.org/v1/images/?" + urllib.parse.urlencode(params))
    out, refused = [], []
    for r in data.get("results", []):
        code, version = licence(r.get("license_url") or f"cc {r.get('license', '')} {r.get('license_version', '')}")
        name = licence_name(code, version)
        why = refusal(code, name)
        if why:
            refused.append({"id": f"openverse-{r['id']}", "source": "openverse", "title": r.get("title"),
                            "page": r.get("foreign_landing_url"), "licence": name, "reason": why})
            continue
        out.append(found("openverse", r["id"], kind="still", title=r.get("title"), page=r.get("foreign_landing_url"),
                         maker=r.get("creator"), licence=name, licence_url=r.get("license_url"),
                         credit=r.get("attribution") if code != "by" or r.get("creator") else None, required=code == "by",
                         width=r.get("width"), height=r.get("height"), picture=r.get("thumbnail"),
                         files=[{"url": r["url"], "width": r.get("width"), "height": r.get("height"), "fps": None}],
                         provider=r.get("provider")))
    return {"candidates": out, "refused": refused}


@dataclass(frozen=True)
class Source:
    label: str
    key: str | None                       # the key it needs, read by cutroom/keys.py
    search: Callable                      # (query, shape, n, key, folder) -> {"candidates", "refused", "warnings", ...}
    files: Callable | None                # (candidate) -> its files, where the answer did not give them
    notes: str                            # its rules, from DESIGN-2.md 6.1's table, carried on each candidate


SOURCES = {
    "pexels": Source("Pexels", "PEXELS_API_KEY", pexels, None,
                     "Free for commercial use and ads, no credit required. Never shows an identifiable person in a bad "
                     "light, never as a trademark, no implied endorsement, no resale unaltered."),
    "pixabay": Source("Pixabay", "PIXABAY_API_KEY", pixabay, None,
                      "Free, no credit. No commercial use of a clip that shows a recognisable trademark or brand; no "
                      "promise that consents were obtained."),
    "coverr": Source("Coverr", "COVERR_API_KEY", coverr, coverr_files,
                     "Commercial use, ads and client work. On the free tier the post credits Coverr and the maker. "
                     "Never used to train a model."),
    "commons": Source("Wikimedia Commons", None, commons, None,
                      "Public domain, CC0 and CC BY only. The credit a licence requires goes into the post's copy."),
    "nasa": Source("NASA", None, nasa, nasa_files,
                   "Generally free of copyright. No use that implies NASA's endorsement; current astronauts never in "
                   "an ad. Left out of the ad profile."),
    "archive": Source("the Internet Archive", None, archive, None,
                      "Only items whose licence is stated. Of those, public domain, CC0 and CC BY alone. The licence is "
                      "the uploader's word: a film, a broadcast or a game's footage under it is a mistake, so open the "
                      "page before using one."),
    "openverse": Source("Openverse", None, openverse, None,
                        "Stills under CC BY, CC0 or the public domain mark. Openverse makes no promise that a licence "
                        "is right: open the page before using one."),
}


# ---------------------------------------------------------------- search

def slug(text):
    return re.sub(r"[^a-z0-9]+", "-", text.lower()).strip("-")[:60] or "search"


def profile_of(folder):
    brief = Path(folder) / "brief.json"
    return json.loads(brief.read_text()).get("profile") if brief.is_file() else None


def one_source(name, query, shape, n, folder):
    """One source's answer: its candidates of the shape (at most n) and what it refused; a failure is a warning."""
    s = SOURCES[name]
    key = keys.value(s.key) if s.key else None
    try:
        got = s.search(query, shape, n, key, folder)
    except (StockError, KeyError, TypeError, ValueError, IndexError, AttributeError) as e:
        said = str(e) if isinstance(e, StockError) else f"its answer is not in the documented shape ({type(e).__name__}: {e})"
        said = said.replace(key, "[the key]") if key else said
        return {"candidates": [], "refused": [], "warnings": [f"! {s.label} failed: {said}"], "error": said}
    kept = [c for c in got["candidates"]
            if not shape or not (c["width"] and c["height"]) or shape_of(c["width"], c["height"]) == shape][:n]
    return {**got, "candidates": kept, "refused": got.get("refused", []), "warnings": got.get("warnings", [])}


def search(args):
    folder = Path(args.dir).expanduser()
    wanted = [s.strip() for s in args.sources.split(",") if s.strip()] if args.sources else list(SOURCES)
    unknown = [s for s in wanted if s not in SOURCES]
    if unknown:
        raise WrongCall(f"{', '.join(unknown)}: not a source; the sources are {', '.join(SOURCES)}")
    profile, warnings = profile_of(folder), []
    if profile == "ad" and "nasa" in wanted:
        wanted.remove("nasa")
        warnings.append("! NASA is left out under the ad profile: its guidelines bar any use that implies its "
                        "endorsement and any current astronaut in an ad")
    missing = [SOURCES[s].key for s in wanted if SOURCES[s].key and not keys.value(SOURCES[s].key)]
    asked = [s for s in wanted if not SOURCES[s].key or SOURCES[s].key not in missing]
    with ThreadPoolExecutor(max(1, len(asked))) as ex:
        answers = dict(zip(asked, ex.map(lambda s: one_source(s, args.query, args.shape, args.n, folder), asked)))
    sources = {}
    for s in wanted:
        a = answers.get(s)
        if a is None:
            sources[s] = {"skipped": f"no {SOURCES[s].key}"}
            continue
        warnings += a["warnings"]
        sources[s] = {"found": len(a["candidates"]), "refused": len(a["refused"]),
                      **{k: a[k] for k in ("error", "remaining", "cached") if a.get(k) is not None}}
    record = {"query": args.query, "shape": args.shape, "day": datetime.date.today().isoformat(), "profile": profile,
              "sources": sources, "missing": [{"key": k, "ask": keys.ask(k, "stock")} for k in missing],
              "candidates": [c for s in asked for c in answers[s]["candidates"]],
              "refused": [r for s in asked for r in answers[s]["refused"]]}
    out = folder / "stock" / f"{slug(args.query)}{'-' + args.shape if args.shape else ''}.json"
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(record, indent=2, ensure_ascii=False) + "\n")
    failed = asked and all("error" in sources[s] for s in asked)
    code = 3 if missing else 1 if failed else 0
    return code, [out], warnings, record


def said_line(name, s):
    if "skipped" in s:
        return f"  {name:10s} not asked: {s['skipped']}"
    if "error" in s:
        return f"  {name:10s} failed: {s['error']}"
    kind = ("still" if name == "openverse" else "video") + ("" if s["found"] == 1 else "s")
    more = [f"{s['refused']} refused for their licence"] if s["refused"] else []
    more += ["from the answer kept today"] if s.get("cached") else []
    more += [f"{s['remaining']} requests left this month"] if s.get("remaining") is not None else []
    return f"  {name:10s} {s['found']} {kind}" + (f" ({'; '.join(more)})" if more else "")


# ---------------------------------------------------------------- finding a candidate again

def searches(folder):
    """The searches written in DIR/stock, newest first."""
    return sorted((Path(folder) / "stock").glob("*.json"), key=lambda p: p.stat().st_mtime, reverse=True)


def find(folder, cid):
    """A candidate by its id, with the shape of the search that found it."""
    for path in searches(folder):
        data = json.loads(path.read_text())
        for c in data.get("candidates", []):
            if c["id"] == cid:
                return c, data.get("shape")
    raise WrongCall(f"{cid} is in no search in {Path(folder) / 'stock'}: run `cutroom stock search` with --dir {folder}")


def files_of(c):
    """A candidate's files, asked for where its answer did not give them, each with its size and frame rate. A size the
    source does not give is read from the file. The renditions of one video run at its one rate, so a rate the source
    does not give is read from its smallest file alone."""
    files = SOURCES[c["source"]].files(c) if SOURCES[c["source"]].files else c["files"]
    unsized = [f for f in files if not (f.get("width") and f.get("height"))]
    with ThreadPoolExecutor(4) as ex:
        for f, (w, h, fps) in zip(unsized, ex.map(lambda f: probe_url(f["url"]), unsized)):
            f.update(width=w, height=h, fps=f.get("fps") or fps)
    files = [f for f in files if f.get("width") and f.get("height")]
    if c["kind"] == "video" and files and not all(f.get("fps") for f in files):
        fps = probe_url(min(files, key=lambda f: f["width"] * f["height"])["url"])[2] or c.get("fps")
        for f in files:
            f["fps"] = f.get("fps") or fps
    return files


def probe_url(url):
    """(width, height, frames a second) of a file, read by ffprobe; Nones where it cannot be read."""
    cmd = ["ffprobe", "-v", "error", "-select_streams", "v:0", "-show_entries", "stream=width,height,avg_frame_rate",
           "-of", "json", *media(url)]
    try:
        st = (json.loads(subprocess.run(cmd, capture_output=True, text=True, timeout=90).stdout or "{}").get("streams") or [{}])[0]
    except subprocess.TimeoutExpired:
        return None, None, None
    num, _, den = str(st.get("avg_frame_rate", "0/0")).partition("/")
    return st.get("width"), st.get("height"), (float(num) / float(den)) if number(den) else None


# ---------------------------------------------------------------- sheet and frames

def picture(url):
    """A small picture as an image, or None."""
    import cv2
    import numpy as np

    try:
        _, body = fetch(url, timeout=TIMEOUT)
    except (urllib.error.URLError, OSError, ValueError, http.client.HTTPException):
        return None
    return cv2.imdecode(np.frombuffer(body, np.uint8), cv2.IMREAD_COLOR) if body else None


def tile(images, labels, cell, cols):
    """Images laid `cols` wide in cells of `cell` (width, height), each whole inside its cell and labelled: (top, bottom)."""
    import cv2
    import numpy as np

    cw, ch = cell
    cols = min(cols, len(images))
    rows = -(-len(images) // cols)
    sheet = np.full((rows * ch, cols * cw, 3), 17, np.uint8)
    for k, (im, (top, bottom)) in enumerate(zip(images, labels)):
        x0, y0 = (k % cols) * cw, (k // cols) * ch
        if im is not None:
            s = min((cw - 4) / im.shape[1], (ch - 4) / im.shape[0])
            small = cv2.resize(im, (max(1, int(im.shape[1] * s)), max(1, int(im.shape[0] * s))), interpolation=cv2.INTER_AREA)
            y, x = y0 + (ch - small.shape[0]) // 2, x0 + (cw - small.shape[1]) // 2
            sheet[y:y + small.shape[0], x:x + small.shape[1]] = small
        else:
            cv2.putText(sheet, "no picture", (x0 + 10, y0 + ch // 2), cv2.FONT_HERSHEY_SIMPLEX, 0.5, (160, 160, 160), 1, cv2.LINE_AA)
        for text, y in ((top, y0 + 16), (bottom, y0 + ch - 8)):
            if text:
                (tw, th), _ = cv2.getTextSize(text, cv2.FONT_HERSHEY_SIMPLEX, 0.42, 1)
                cv2.rectangle(sheet, (x0 + 2, y - th - 4), (x0 + 6 + tw, y + 4), (0, 0, 0), -1)
                cv2.putText(sheet, text, (x0 + 4, y), cv2.FONT_HERSHEY_SIMPLEX, 0.42, (255, 255, 255), 1, cv2.LINE_AA)
    return sheet


def cell_for(shape):
    return {"upright": (180, 320), "square": (240, 240)}.get(shape, (320, 180))


def sheet(args):
    import cv2

    path = Path(args.search).expanduser()
    data = json.loads(path.read_text())
    cands = data.get("candidates", [])
    if args.ids:
        by_id = {c["id"]: c for c in cands}
        unknown = [i for i in args.ids.split(",") if i not in by_id]
        if unknown:
            raise WrongCall(f"{', '.join(unknown)}: not in {path}")
        chosen = [by_id[i] for i in args.ids.split(",")]
    else:   # each source in turn, so the first thirty hold every source that gave any
        lists = [[c for c in cands if c["source"] == s] for s in SOURCES]
        chosen = [lst[k] for k in range(max(map(len, lists), default=0)) for lst in lists if k < len(lst)]
    chosen = chosen[:SHEET[1]]
    if not chosen:
        raise StockError(f"{path} holds no candidates")
    warnings = [] if len(chosen) >= SHEET[0] else [f"! {len(chosen)} candidates, fewer than {SHEET[0]}: search again "
                                                   "with the other ways of saying what the picture shows"]
    with ThreadPoolExecutor(8) as ex:
        images = list(ex.map(lambda c: picture(c["picture"]) if c.get("picture") else None, chosen))
    labels = [(f"{k + 1} {c['id'][:30]}",
               " ".join(x for x in (f"{c['seconds']:.0f}s" if c.get("seconds") else "still" if c["kind"] == "still" else "",
                                    f"{c['width']}x{c['height']}" if c.get("width") else "",
                                    f"{c['fps']:g}fps" if c.get("fps") else "") if x))
              for k, c in enumerate(chosen)]
    out = Path(args.out) if args.out else path.with_suffix(".sheet.jpg")
    cv2.imwrite(str(out), tile(images, labels, cell_for(data.get("shape")), 6), [cv2.IMWRITE_JPEG_QUALITY, 82])
    listing = [f"{k + 1:2d} {c['id']}  {c['licence']}  {c['title'] or ''}"[:120] for k, c in enumerate(chosen)]
    return [out], warnings, {"candidates": [c["id"] for c in chosen], "listing": listing}


def frames(args):
    import cv2

    folder = Path(args.dir).expanduser()
    c, _ = find(folder, args.id)
    if c["kind"] == "still":
        raise WrongCall(f"{args.id} is a still: its picture is on the sheet and `cutroom stock get` fetches it")
    files = sorted(files_of(c), key=lambda f: f["width"] * f["height"])
    src = next((f for f in files if min(f["width"], f["height"]) >= 360), files[-1] if files else None)
    if not src:
        raise StockError(f"{args.id}: its source lists no file that can be read")
    with tempfile.TemporaryDirectory() as tmp:
        cmd = ["ffmpeg", "-v", "error", "-y", "-ss", str(args.start), *media(src["url"]), "-t", str(args.seconds),
               "-vf", f"fps=1/{args.every},scale=320:-2", str(Path(tmp) / "%03d.jpg")]
        try:
            r = subprocess.run(cmd, capture_output=True, text=True, timeout=600)
        except subprocess.TimeoutExpired:
            raise StockError(f"{args.id}: reading its frames took longer than ten minutes") from None
        shots = sorted(Path(tmp).glob("*.jpg"))
        if not shots:
            said = (r.stderr.strip().splitlines() or ["no frame in that span"])[-1]
            raise StockError(unsigned(f"{args.id}: no frame could be read from {address(src['url'])}: "
                                      f"{said}"))
        images = [cv2.imread(str(p)) for p in shots]
    labels = [(f"{args.start + k * args.every:.0f} s", None) for k in range(len(images))]
    w, h = images[0].shape[1], images[0].shape[0]
    out = Path(args.out) if args.out else folder / "stock" / f"{args.id}.frames.jpg"
    out.parent.mkdir(parents=True, exist_ok=True)
    cv2.imwrite(str(out), tile(images, labels, (w + 4, h + 4), 6 if w >= h else 8), [cv2.IMWRITE_JPEG_QUALITY, 82])
    return [out], [], {"frames": len(images), "every": args.every, "from": args.start, "file": f"{src['width']}x{src['height']}"}


# ---------------------------------------------------------------- get

def same_rate(a, b):
    return abs(a - b) / b < 0.002   # 29.97 plays as 30, 59.94 as 60


def choose(files, w, h, fps):
    """The file to fetch for a frame of w by h at `fps`: the smallest that covers the frame (a crop to its shape is at
    least as large) at the rate or twice it; else the smallest that covers it; else the largest at the rate; else the
    largest. Returns (file, warnings)."""
    covers = [f for f in files if f["width"] >= w and f["height"] >= h]
    rated = [f for f in files if f.get("fps") and (same_rate(f["fps"], fps) or same_rate(f["fps"], 2 * fps))]
    area = lambda f: f["width"] * f["height"]   # noqa: E731
    both = [f for f in covers if f in rated]
    if both:
        return min(both, key=area), []
    warnings = []
    if covers:
        pick = min(covers, key=area)
    else:
        pick = max(rated or files, key=area)
        grow = max(w / pick["width"], h / pick["height"])
        warnings.append(f"! no file covers {w}x{h}: the {pick['width']}x{pick['height']} file is enlarged {grow:.2f} times")
    if not (pick in rated):
        warnings.append(f"! no file runs at {fps:g} or {2 * fps:g} frames a second: the "
                        f"{format(pick['fps'], '.4g') if pick.get('fps') else 'unknown'} fps file is brought to {fps:g}")
    return pick, warnings


def video_fps(folder):
    """The video's frame rate: the profile's in DIR/brief.json, the main recording's where the profile takes the
    source's (DIR/project.json), else 30."""
    from cutroom.profiles import value

    profile = profile_of(folder) or "calm"
    fps = value(profile, "fps")
    if isinstance(fps, (int, float)):
        return fps
    project = Path(folder) / "project.json"
    if isinstance(fps, dict) and project.is_file():
        p = json.loads(project.read_text())
        main = next((s for s in p.get("sources", []) if s.get("path") == p.get("primary")), {})
        if main.get("fps"):
            return min(main["fps"], fps.get("max") or main["fps"])
    return 30


def main_picture(folder):
    project = Path(folder) / "project.json"
    return json.loads(project.read_text()).get("primary") if project.is_file() else None


def means(path, span=None, count=6):
    """The mean of each colour channel (B, G, R) of a still, or over `count` frames of a video within `span` (from, to)
    seconds."""
    import cv2
    import numpy as np

    from cutroom.brief import BriefError, frame_at, probe

    still = cv2.imread(str(path))
    if still is not None:
        return still.reshape(-1, 3).mean(axis=0)
    try:
        _, _, length = probe(path)
    except (BriefError, KeyError, ValueError):
        length = 0
    a, b = span or (0, length)
    b = min(b, length) if length else b
    times = [a + (b - a) * (k + 0.5) / count for k in range(count)] if b > a else [0]
    shots = [f for f in (frame_at(path, t, (160, 90)) for t in times) if f is not None]
    return np.mean([f.reshape(-1, 3).mean(axis=0) for f in shots], axis=0) if shots else None


def gains(clip, like, span):
    """Each colour channel's gain (R, G, B) that brings the clip toward the main picture's brightness and colour."""
    a, b = means(clip, span), means(like)
    if a is None or b is None:
        return None
    g = [min(GAIN[1], max(GAIN[0], (float(b[k]) / max(float(a[k]), 1.0)) ** TOWARD)) for k in (2, 1, 0)]
    return [round(x, 3) for x in g]


def credit(folder, c, file):
    """The fetched file's line in DIR/credits.json: its source, page, maker, licence, the credit its licence asks
    for and the day."""
    path = Path(folder) / "credits.json"
    lines = json.loads(path.read_text()) if path.is_file() else []
    rel = str(Path(file).resolve().relative_to(Path(folder).resolve()))
    entry = {"file": rel, "id": c["id"], "source": SOURCES[c["source"]].label, "page": c["page"], "maker": c["maker"],
             "licence": c["licence"], "licenceUrl": c["licenceUrl"], "credit": c["credit"],
             "creditRequired": c["creditRequired"], "day": datetime.date.today().isoformat(), "notes": c["notes"]}
    path.write_text(json.dumps([e for e in lines if e.get("file") != rel] + [entry], indent=2, ensure_ascii=False) + "\n")
    return path, entry


def get(args):
    folder = Path(args.dir).expanduser()
    c, searched = find(folder, args.id)
    if args.size:
        w, h = (int(x) for x in args.size.lower().split("x"))
    else:
        w, h = SHAPES[args.shape or searched or "upright"]
    files = files_of(c)
    if not files:
        raise StockError(f"{args.id}: its source lists no file that can be read")
    stock = folder / "stock"
    (stock / "originals").mkdir(parents=True, exist_ok=True)
    like = args.like or main_picture(folder)
    warnings, said, kept = [], {}, []
    if c["kind"] == "still":
        pick = max(files, key=lambda f: f["width"] * f["height"])
        if pick["width"] < w or pick["height"] < h:
            warnings.append(f"! the still is {pick['width']}x{pick['height']}, smaller than the {w}x{h} frame")
        ext = Path(urllib.parse.urlparse(pick["url"]).path).suffix.lower() or ".jpg"
        original = stock / "originals" / f"{c['id']}{ext}"
        new = not original.is_file()
        if new:
            download(pick["url"], original)
        out = stock / f"{c['id']}.jpg"
        g = gains(str(original), like, None) if like else None
        mix = f",colorchannelmixer=rr={g[0]}:gg={g[1]}:bb={g[2]}" if g else ""
        run_ffmpeg(["-i", str(original), "-vf", f"format=rgb24{mix}", "-frames:v", "1", "-q:v", "2", str(out)])
    else:
        fps = args.fps or video_fps(folder)
        pick, warnings = choose(files, w, h, fps)
        # Only the span is fetched (ffmpeg reads it by range) and kept near lossless at the file's own size and rate,
        # silent, so a stock original of a gigabyte costs the seconds a cutaway uses.
        original = stock / "originals" / f"{c['id']}-{pick['width']}x{pick['height']}-{args.start:g}s-{args.seconds:g}s.mp4"
        new = not original.is_file()
        if new:
            part = original.with_name(original.stem + ".part.mp4")
            run_ffmpeg(["-ss", str(args.start), *media(pick["url"]), "-t", str(args.seconds), "-map", "0:v:0", "-an",
                        "-c:v", "libx264", "-crf", "12", "-preset", "veryfast", str(part)])
            part.rename(original)
        g = gains(str(original), like, None) if like else None
        mix = f",colorchannelmixer=rr={g[0]}:gg={g[1]}:bb={g[2]}" if g else ""
        out = stock / f"{c['id']}.mp4"
        run_ffmpeg(["-i", str(original), "-an", "-vf",
                    f"scale={w}:{h}:force_original_aspect_ratio=increase:flags=lanczos,crop={w}:{h},fps={fps:g}{mix},format=yuv420p",
                    "-c:v", "libx264", "-crf", "15", "-preset", "fast", "-g", "15", "-movflags", "+faststart", str(out)])
        said.update(fps=fps, file=f"{pick['width']}x{pick['height']} at "
                                  f"{format(pick['fps'], '.4g') if pick.get('fps') else 'unknown'} fps")
        # What the fit reads (cutroom/broll.py): the original it crops each format's shape from and the gains, measured
        # once for the file. Kept beside the originals, since every .json in stock/ is read as a search.
        record = stock / "originals" / f"{c['id']}.json"
        record.write_text(json.dumps(
            {"file": str(out.relative_to(folder)), "original": str(original.relative_to(folder)), "gains": g,
             "from": args.start, "seconds": args.seconds}, indent=2) + "\n")
        kept.append(record)
    if not like:
        warnings.append("! no main picture to match: pass --like with the main recording or a frame of it")
    said.update(size=f"{w}x{h}", gains=g, like=like)
    path, entry = credit(folder, c, out)
    if c["creditRequired"] and not c["credit"]:
        warnings.append(f"! {c['licence']} requires a credit and the source names no maker: write the credit into "
                        f"{path} before `cutroom package`")
    return [*([original] if new else []), out, *kept, path], warnings, {**said, "credit": entry}


def run_ffmpeg(args):
    """Run ffmpeg. A failure says why: what a source's server answered, where ffmpeg read one."""
    try:
        r = subprocess.run(["ffmpeg", "-v", "error", "-y", *args], capture_output=True, text=True, timeout=900)
    except subprocess.TimeoutExpired:
        raise StockError("ffmpeg took longer than fifteen minutes") from None
    if r.returncode:
        said = (r.stderr.strip().splitlines() or [f"exit code {r.returncode}"])[-1]
        raise StockError(f"ffmpeg failed: {unsigned(said)}")


# ---------------------------------------------------------------- the verb

def parse(argv):
    ap = argparse.ArgumentParser(prog="cutroom stock", description="Find B-roll over seven sources, look at it and "
                                 "fetch it with its credit (DESIGN-2.md 6.1).")
    sub = ap.add_subparsers(dest="cmd", required=True)

    def shaped(p):
        g = p.add_mutually_exclusive_group()
        for s in SHAPES:
            g.add_argument(f"--{s}", dest="shape", action="store_const", const=s)
        return p

    p = shaped(sub.add_parser("search", help="ask every source with a key and write DIR/stock/<what>.json"))
    p.add_argument("query", help="what the picture shows, in the words someone who uploaded it would tag it with")
    p.add_argument("--sources", help=f"some of: {', '.join(SOURCES)} (default all)")
    p.add_argument("--dir", default=".", help="the project folder (default the current one)")
    p.add_argument("--n", type=int, default=N, help=f"candidates from each source (default {N})")
    p = sub.add_parser("sheet", help=f"lay {SHEET[0]} to {SHEET[1]} candidates of one search on one sheet")
    p.add_argument("search", help="a search written by `cutroom stock search`")
    p.add_argument("--ids", help="the candidates to lay, in order (default each source in turn)")
    p.add_argument("--out", help="the sheet's file (default beside the search)")
    p = sub.add_parser("frames", help="one frame of a clip every few seconds")
    p.add_argument("id")
    p.add_argument("--dir", default=".")
    p.add_argument("--every", type=float, default=EVERY, help=f"seconds between frames (default {EVERY})")
    p.add_argument("--from", dest="start", type=float, default=0.0)
    p.add_argument("--seconds", type=float, default=SPAN, help=f"how much of the clip (default {SPAN})")
    p.add_argument("--out")
    p = shaped(sub.add_parser("get", help="fetch, trim, crop, silence and match a clip; write its credit"))
    p.add_argument("id")
    p.add_argument("--dir", default=".")
    p.add_argument("--size", help="the frame as WxH, in place of a shape (default the search's shape, else --upright)")
    p.add_argument("--fps", type=float, help="the video's frame rate (default the profile's, else 30)")
    p.add_argument("--from", dest="start", type=float, default=0.0, help="the in-point, in seconds of the clip")
    p.add_argument("--seconds", type=float, default=SECONDS, help=f"how much to keep (default {SECONDS})")
    p.add_argument("--like", help="the main picture to match (default DIR/project.json's main recording)")
    return ap.parse_args(argv)


def run(argv, as_json):
    from cutroom.cli import emit, fail, tail

    args = parse(argv)
    try:
        if args.cmd == "search":
            code, files, warnings, record = search(args)
            more = {"sources": record["sources"], "missing": record["missing"], "refused": record["refused"],
                    "candidates": [{k: v for k, v in c.items() if k != "files"} for c in record["candidates"]]}
        else:
            files, warnings, more = {"sheet": sheet, "frames": frames, "get": get}[args.cmd](args)
            code = 0
    except MissingKey as e:
        name = str(e)
        if as_json:
            emit("stock", 3, (), [], missing=[{"key": name, "ask": keys.ask(name, "stock")}])
        else:
            print(f"{name} is missing; ask for it in the background, then run this again:\n  {keys.ask(name, 'stock')}")
        return 3
    except StockError as e:
        return fail("stock", 2 if isinstance(e, WrongCall) else 1, str(e), as_json)
    if as_json:
        emit("stock", code, [f.resolve() for f in files], warnings, **more)
        return code
    if args.cmd == "search":
        for name, s in more["sources"].items():
            print(said_line(name, s))
        for r in more["refused"]:
            print(f"  refused {r['id']}: {r['reason']}")
    elif args.cmd == "sheet":
        print("\n".join(more["listing"]))
    elif args.cmd == "get":
        print(f"{args.id}: {more.get('file', 'a still')} -> {more['size']}"
              + (f" at {more['fps']:g} fps" if more.get("fps") else "")
              + (f", colour gains R {more['gains'][0]} G {more['gains'][1]} B {more['gains'][2]}" if more["gains"] else ""))
        print(f"credit: {more['credit']['credit'] or more['credit']['maker']} ({more['credit']['licence']})")
    tail([str(f.resolve()) for f in files], warnings)
    if args.cmd == "search" and more["missing"]:
        print("missing keys: run each line in the background, then search again")
        for m in more["missing"]:
            print(f"  {m['ask']}")
    return code
