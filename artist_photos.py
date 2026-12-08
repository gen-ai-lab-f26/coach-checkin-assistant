"""Pictures for artist pages that have none: the artist's own face, or one of their own works.

Only free-to-use pictures, always credited and linked to their source:
- public domain or CC0, or Creative Commons "Attribution" (CC BY) and "Attribution-ShareAlike" (CC BY-SA)
  licences, which allow showing the picture as long as the author and licence are named.
  Non-commercial (NC) and no-derivatives (ND) licences are skipped.

How the artist is found: Wikidata must know exactly one artist with that exact name (same-name
strangers and non-artists are skipped). Then, in order:
1. their portrait on Wikimedia Commons,
2. one of their works with a picture on Wikimedia Commons,
3. one of their works in the Art Institute of Chicago's public-domain collection (exact artist name).
If none of these exist, the page keeps no picture rather than showing something unrelated.

Only the artist's name goes out. Nothing about members or their works is sent.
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
               "Q5322166", "Q3055126", "Q1114448", "Q12299841", "Q2914170", "Q173950"}
AIC_PAGE = "https://www.artic.edu/artworks/{}"


def _get(url):
    req = urllib.request.Request(url, headers={"User-Agent": UA, "AIC-User-Agent": UA,
                                               "Accept": "application/json, image/*"})
    with urllib.request.urlopen(req, timeout=8) as r:
        return r.read(MAX_BYTES + 1)


def _json(fetch, url):
    return json.loads(fetch(url).decode("utf-8"))


def _plain(text):
    return re.sub(r"\s+", " ", html.unescape(re.sub(r"<[^>]+>", " ", text or ""))).strip()


def free_to_show(licence):
    """Public domain, CC0, CC BY or CC BY-SA. Not NC, not ND, not unknown."""
    s = (licence or "").lower().strip()
    if s.startswith("public domain") or s.startswith("pd") or "cc0" in s or "cc-zero" in s:
        return True
    if re.search(r"\b(nc|nd)\b|noncommercial|no ?deriv", s):
        return False
    return bool(re.match(r"cc[ -]by(-sa)?( [0-9.]+)?( [a-z-]+)?$", s))


def find_artist(name, fetch=_get):
    """The one Wikidata artist with exactly this name, or None (nobody, a non-artist, or more than one)."""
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
    matches = []
    for e in _json(fetch, "https://www.wikidata.org/w/api.php?" + q).get("entities", {}).values():
        names = [e.get("labels", {}).get("en", {}).get("value", "")] + [a.get("value", "") for a in e.get("aliases", {}).get("en", [])]
        if name.lower() not in [n.lower() for n in names]:
            continue
        if not any(isinstance(v, dict) and v.get("id") == "Q5" for v in _values(e, "P31")):
            continue                                   # not a person
        if not any(isinstance(v, dict) and v.get("id") in ARTIST_JOBS for v in _values(e, "P106")):
            continue                                   # a person, but not an artist
        matches.append(e)
    return matches[0] if len(matches) == 1 else None


def _values(e, prop):
    return [c.get("mainsnak", {}).get("datavalue", {}).get("value") for c in e.get("claims", {}).get(prop, [])]


def commons_pictures(files, fetch=_get):
    """For Commons file names, the ones free to show: [{file, url, link, licence, by}] in the same order."""
    files = [f for f in files if f][:10]
    if not files:
        return []
    q = urllib.parse.urlencode({"action": "query", "titles": "|".join("File:" + f for f in files), "prop": "imageinfo",
                                "iiprop": "url|extmetadata", "iiurlwidth": 1000, "format": "json"})
    data = _json(fetch, "https://commons.wikimedia.org/w/api.php?" + q).get("query", {})
    renamed = {n["to"]: n["from"] for n in data.get("normalized", [])}
    found = {}
    for p in data.get("pages", {}).values():
        info = (p.get("imageinfo") or [{}])[0]
        meta = info.get("extmetadata", {})
        licence = meta.get("LicenseShortName", {}).get("value", "")
        url = info.get("thumburl") or info.get("url") or ""
        if not free_to_show(licence) or not url.startswith("https://upload.wikimedia.org/"):
            continue
        title = renamed.get(p.get("title", ""), p.get("title", ""))
        found[title.replace("File:", "", 1).replace("_", " ")] = {
            "url": url, "link": info.get("descriptionurl", ""), "licence": _plain(licence)[:40],
            "by": _plain(meta.get("Artist", {}).get("value", ""))[:80]}
    return [dict(found[f.replace("_", " ")], file=f) for f in files if f.replace("_", " ") in found]


def _wikidata_works(qid, fetch):
    """Works by this artist on Wikidata that have a picture: [(title, commons file)]."""
    if not re.fullmatch(r"Q[0-9]+", qid or ""):
        return []
    sparql = ("SELECT ?work ?workLabel ?img WHERE { ?work wdt:P170 wd:%s ; wdt:P18 ?img . "
              "SERVICE wikibase:label { bd:serviceParam wikibase:language \"en\". } } LIMIT 10" % qid)
    rows = _json(fetch, "https://query.wikidata.org/sparql?" + urllib.parse.urlencode({"query": sparql, "format": "json"}))
    out = []
    for r in rows.get("results", {}).get("bindings", []):
        img = r.get("img", {}).get("value", "")
        f = urllib.parse.unquote(img.rsplit("/", 1)[-1]) if "Special:FilePath/" in img else ""
        if f:
            out.append((_plain(r.get("workLabel", {}).get("value", ""))[:90], f))
    return out


def _credit(kind, name, title, pic):
    licence = "public domain" if pic["licence"].lower().startswith(("public domain", "pd", "cc0")) else pic["licence"]
    if kind == "portrait":
        return f"Photo{': ' + pic['by'] if pic['by'] else ''}. {licence[:1].upper() + licence[1:]}, via Wikimedia Commons."
    work = f"“{title}”" if title and not re.fullmatch(r"Q[0-9]+", title) else "A work"
    return f"{work} by {name}{', photo: ' + pic['by'] if pic['by'] and pic['by'] != name else ''}. {licence[:1].upper() + licence[1:]}, via Wikimedia Commons."


class TryLater(Exception):
    """A source was busy or didn't answer, and nothing was found: ask again later, not never."""


def find_picture(name, fetch=_get, want_works=True):
    """The artist's portrait, else (when want_works) one of their works. None when nothing relevant
    is free to show. Raises TryLater when nothing was found but a source failed along the way."""
    name = (name or "").strip()
    failed = []
    try:
        found = _find_picture(name, fetch, want_works, failed)
    except Exception:
        found = None
        failed.append(True)
    if not found and failed:
        raise TryLater(name)
    return found


def _find_picture(name, fetch, want_works, failed):
    found = None
    ent = find_artist(name, fetch)
    if ent:
        label = ent.get("labels", {}).get("en", {}).get("value", "") or name
        portrait = [v for v in _values(ent, "P18") if isinstance(v, str)][:1]
        pics = commons_pictures(portrait, fetch) if portrait else []
        if pics:
            return {"kind": "portrait", "url": pics[0]["url"], "link": pics[0]["link"],
                    "credit": _credit("portrait", label, "", pics[0])}
        if not want_works:
            return None
        try:
            works = _wikidata_works(ent.get("id", ""), fetch)
        except Exception:
            works = []
            failed.append(True)
        pics = commons_pictures([f for _, f in works], fetch) if works else []
        if pics:
            title = dict((f.replace("_", " "), t) for t, f in works).get(pics[0]["file"].replace("_", " "), "")
            found = {"kind": "artwork", "url": pics[0]["url"], "link": pics[0]["link"],
                     "credit": _credit("artwork", label, title, pics[0])}
    if found or not want_works:
        return found
    try:
        return _aic_work(name, fetch)
    except Exception:
        failed.append(True)
        return None


def _aic_work(name, fetch):
    """A public-domain work by exactly this artist at the Art Institute of Chicago."""
    q = urllib.parse.urlencode({"q": name, "query[term][is_public_domain]": "true", "limit": 20,
                                "fields": "id,title,artist_title,date_display,image_id,is_public_domain"})
    for r in _json(fetch, "https://api.artic.edu/api/v1/artworks/search?" + q).get("data", []):
        if not (r.get("is_public_domain") and r.get("image_id") and re.fullmatch(r"[0-9a-f-]{20,40}", r["image_id"])):
            continue
        if _plain(r.get("artist_title")).lower() != name.lower():
            continue
        title = _plain(r.get("title"))[:90]
        date = _plain(r.get("date_display"))[:30]
        return {"kind": "artwork", "url": f"https://www.artic.edu/iiif/2/{r['image_id']}/full/843,/0/default.jpg",
                "link": AIC_PAGE.format(int(r["id"])),
                "credit": f"“{title}” by {name}{', ' + date if date else ''}. Art Institute of Chicago, public domain."}
    return None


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
