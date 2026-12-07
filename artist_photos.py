"""Pictures for artist pages that have none, only from public-domain sources.

Two kinds, and the page always says which one it is:
1. A portrait of the artist themselves, from Wikimedia Commons, only when Wikidata knows exactly one
   artist with that exact name and the photo is public domain or CC0. (Same-name strangers and
   photos under other licences are skipped.)
2. Otherwise a stand-in: a public-domain artwork about artists at work, from the Art Institute of
   Chicago's open collection. It is labelled "Stand-in picture", so nobody takes it for the artist.

Only the artist's name goes out (to Wikidata). Nothing about members or their works is sent.
Pictures are saved in LawHa's own uploads, so pages never load images from other sites.
"""
import html
import io
import json
import re
import urllib.parse
import urllib.request

UA = "LawHa/1.0 (art collection app; artist page pictures)"
MAX_BYTES = 8 * 1024 * 1024
# Wikidata occupations that count as "an artist"
ARTIST_JOBS = {"Q483501", "Q1028181", "Q1281618", "Q33231", "Q3391743", "Q329439", "Q1925963", "Q644687",
               "Q42973", "Q15296811", "Q11569986", "Q10862983", "Q7541856", "Q21550489", "Q18074503",
               "Q5322166", "Q3055126", "Q1114448"}
# Searches for the stand-in pictures: artists at work, studios, easels.
STANDIN_SEARCHES = ("artist studio", "painter at work", "the artist's studio", "easel")
AIC_PAGE = "https://www.artic.edu/artworks/{}"


def _get(url):
    req = urllib.request.Request(url, headers={"User-Agent": UA, "AIC-User-Agent": UA})
    with urllib.request.urlopen(req, timeout=8) as r:
        return r.read(MAX_BYTES + 1)


def _json(fetch, url):
    return json.loads(fetch(url).decode("utf-8"))


def _plain(text):
    return re.sub(r"\s+", " ", html.unescape(re.sub(r"<[^>]+>", " ", text or ""))).strip()


def _public_domain(licence):
    s = (licence or "").lower()
    return s.startswith("public domain") or s.startswith("pd") or "cc0" in s or "cc-zero" in s


def find_portrait(name, fetch=_get):
    """A public-domain photo of this exact artist, or None."""
    name = (name or "").strip()
    if len(name) < 3:
        return None
    q = urllib.parse.urlencode({"action": "wbsearchentities", "search": name, "language": "en",
                                "type": "item", "limit": 7, "format": "json"})
    ids = [x["id"] for x in _json(fetch, "https://www.wikidata.org/w/api.php?" + q).get("search", [])]
    if not ids:
        return None
    q = urllib.parse.urlencode({"action": "wbgetentities", "ids": "|".join(ids), "props": "labels|aliases|claims",
                                "languages": "en", "format": "json"})
    entities = _json(fetch, "https://www.wikidata.org/w/api.php?" + q).get("entities", {})

    def values(e, prop):
        return [c.get("mainsnak", {}).get("datavalue", {}).get("value") for c in e.get("claims", {}).get(prop, [])]

    matches = []
    for e in entities.values():
        names = [e.get("labels", {}).get("en", {}).get("value", "")] + [a.get("value", "") for a in e.get("aliases", {}).get("en", [])]
        if name.lower() not in [n.lower() for n in names]:
            continue
        if not any(isinstance(v, dict) and v.get("id") == "Q5" for v in values(e, "P31")):
            continue                                   # not a person
        if not any(isinstance(v, dict) and v.get("id") in ARTIST_JOBS for v in values(e, "P106")):
            continue                                   # a person, but not an artist
        matches.append(e)
    if len(matches) != 1:                              # nobody, or more than one artist with that name
        return None
    files = [v for v in values(matches[0], "P18") if isinstance(v, str)]
    if not files:
        return None
    q = urllib.parse.urlencode({"action": "query", "titles": "File:" + files[0], "prop": "imageinfo",
                                "iiprop": "url|extmetadata", "iiurlwidth": 1000, "format": "json"})
    pages = _json(fetch, "https://commons.wikimedia.org/w/api.php?" + q).get("query", {}).get("pages", {})
    for p in pages.values():
        info = (p.get("imageinfo") or [{}])[0]
        meta = info.get("extmetadata", {})
        licence = meta.get("LicenseShortName", {}).get("value", "")
        if not _public_domain(licence):
            return None
        url = info.get("thumburl") or info.get("url")
        if not (url or "").startswith("https://upload.wikimedia.org/"):
            return None
        by = _plain(meta.get("Artist", {}).get("value", ""))[:80]
        return {"kind": "portrait", "url": url, "link": info.get("descriptionurl", ""),
                "credit": f"Photo{': ' + by if by else ''}. Public domain, via Wikimedia Commons."}
    return None


def find_standin(seed, fetch=_get):
    """A public-domain artwork about artists at work, picked by the artist's number so each page
    keeps the same one."""
    search = STANDIN_SEARCHES[seed % len(STANDIN_SEARCHES)]
    q = urllib.parse.urlencode({"q": search, "query[term][is_public_domain]": "true", "limit": 30,
                                "fields": "id,title,artist_title,date_display,image_id,is_public_domain"})
    rows = [r for r in _json(fetch, "https://api.artic.edu/api/v1/artworks/search?" + q).get("data", [])
            if r.get("is_public_domain") and r.get("image_id") and re.fullmatch(r"[0-9a-f-]{20,40}", r["image_id"])]
    if not rows:
        return None
    r = rows[seed % len(rows)]
    bits = [f"“{_plain(r.get('title'))[:90]}”" if r.get("title") else "", _plain(r.get("artist_title"))[:60],
            _plain(r.get("date_display"))[:30]]
    return {"kind": "standin", "url": f"https://www.artic.edu/iiif/2/{r['image_id']}/full/843,/0/default.jpg",
            "link": AIC_PAGE.format(int(r["id"])),
            "credit": ", ".join(b for b in bits if b) + ". Art Institute of Chicago, public domain."}


def as_jpeg(raw):
    """Checks the download really is a picture and saves it as a plain JPEG (no hidden data)."""
    from PIL import Image
    if len(raw) > MAX_BYTES:
        raise ValueError("too big")
    with Image.open(io.BytesIO(raw)) as img:
        img = img.convert("RGB")
        img.thumbnail((1200, 1200))
        out = io.BytesIO()
        img.save(out, "JPEG", quality=90)
    return out.getvalue()
