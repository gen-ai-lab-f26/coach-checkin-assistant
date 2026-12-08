"""Real art to start LawHa with: public-domain works from museums' open collections.

Sources (official, free APIs made for this; no scraping):
- The Art Institute of Chicago API (api.artic.edu): only works the museum marks is_public_domain.
- The Metropolitan Museum of Art Collection API: only works the museum marks isPublicDomain
  (its Open Access images are CC0).

Every work keeps the museum's name, a credit line and a link back to the museum's own page.
No prices, no values, nothing from sale or auction sites. Works are found by the artist's exact
name, so a search never pulls in someone else's work. Photos are saved in LawHa's own uploads.

Turned on with LAWHA_PUBLIC_ART=1 (the import runs once in the background and skips anything
already imported). `python public_art.py` runs it by hand; `python public_art.py --remove`
takes all of it out again.
"""
import io
import json
import os
import secrets
import sys
import unicodedata
import urllib.parse
import urllib.request

UA = "LawHa/1.0 (art collection app; public-domain works from museum open collections)"
MAX_BYTES = 12 * 1024 * 1024
PER_ARTIST = 3
CAP = 60

# A mix of well-loved artists whose works are in the public domain: Japanese prints, painters,
# women artists, early photography, and calligraphy and painting from the Arab and Islamic world.
ARTISTS = [
    "Katsushika Hokusai", "Utagawa Hiroshige", "Kitagawa Utamaro", "Mary Cassatt", "Berthe Morisot",
    "Claude Monet", "Vincent van Gogh", "Paul Cézanne", "Georges Seurat", "Edgar Degas",
    "Henri de Toulouse-Lautrec", "Odilon Redon", "Rosa Bonheur", "Winslow Homer", "John Singer Sargent",
    "Gustave Caillebotte", "Julia Margaret Cameron", "Eugène Atget", "Osman Hamdi Bey",
    "Mir 'Imad al-Hasani", "Sultan 'Ali Mashhadi", "Khalil Gibran",
]

MUSEUMS = {"aic": "the Art Institute of Chicago", "met": "the Metropolitan Museum of Art"}
AIC_SEARCH = ("https://api.artic.edu/api/v1/artworks/search?q={q}&query[term][is_public_domain]=true&limit=20"
              "&fields=id,title,artist_title,date_display,medium_display,dimensions,image_id,is_public_domain,credit_line")
AIC_IMAGE = "https://www.artic.edu/iiif/2/{}/full/1686,/0/default.jpg"
AIC_PAGE = "https://www.artic.edu/artworks/{}"
MET_SEARCH = "https://collectionapi.metmuseum.org/public/collection/v1/search?artistOrCulture=true&hasImages=true&q={q}"
MET_OBJECT = "https://collectionapi.metmuseum.org/public/collection/v1/objects/{}"


def _get(url):
    req = urllib.request.Request(url, headers={"User-Agent": UA, "AIC-User-Agent": UA,
                                               "Accept": "application/json, image/*"})
    with urllib.request.urlopen(req, timeout=15) as r:
        return r.read(MAX_BYTES + 1)


def _json(fetch, url):
    return json.loads(fetch(url).decode("utf-8"))


def same_name(a, b):
    """Exact name match, ignoring accents, case and spacing."""
    def norm(s):
        s = unicodedata.normalize("NFKD", s or "")
        return " ".join("".join(c for c in s if not unicodedata.combining(c)).lower().replace("’", "'").split())
    return bool(a and b) and norm(a) == norm(b)


def _short(s, n):
    return " ".join(str(s or "").split())[:n]


def aic_works(name, fetch=_get, limit=PER_ARTIST):
    data = _json(fetch, AIC_SEARCH.format(q=urllib.parse.quote(name)))
    out = []
    for w in data.get("data") or []:
        if len(out) >= limit:
            break
        if not (w.get("is_public_domain") is True and w.get("image_id") and same_name(w.get("artist_title"), name)):
            continue
        out.append({"source": "aic", "source_id": str(w["id"]), "title": _short(w.get("title"), 200),
                    "artist": name, "year": _short(w.get("date_display"), 60),
                    "medium": _short(w.get("medium_display"), 120), "size": _short(w.get("dimensions"), 160),
                    "image": AIC_IMAGE.format(w["image_id"]), "link": AIC_PAGE.format(w["id"]),
                    "credit": credit("aic", w.get("credit_line"))})
    return out


def met_works(name, fetch=_get, limit=PER_ARTIST, look_at=12):
    ids = (_json(fetch, MET_SEARCH.format(q=urllib.parse.quote(name))).get("objectIDs") or [])[:look_at]
    out = []
    for oid in ids:
        if len(out) >= limit:
            break
        try:
            o = _json(fetch, MET_OBJECT.format(int(oid)))
        except Exception:
            continue
        img = o.get("primaryImageSmall") or o.get("primaryImage")
        if not (o.get("isPublicDomain") is True and img and same_name(o.get("artistDisplayName"), name)):
            continue
        out.append({"source": "met", "source_id": str(o["objectID"]), "title": _short(o.get("title"), 200),
                    "artist": name, "year": _short(o.get("objectDate"), 60), "medium": _short(o.get("medium"), 120),
                    "size": _short(o.get("dimensions"), 160), "image": img,
                    "link": o.get("objectURL") or f"https://www.metmuseum.org/art/collection/search/{o['objectID']}",
                    "credit": credit("met", o.get("creditLine"))})
    return out


def credit(source, line=""):
    museum = MUSEUMS[source]
    museum = museum[0].upper() + museum[1:]
    line = _short(line, 160)
    return f"{museum}{', ' + line if line else ''}. Public domain."


def as_jpeg(raw, side=2400):
    """Checks the download really is a picture and saves it as a plain JPEG (no hidden data)."""
    from PIL import Image
    if len(raw) > MAX_BYTES:
        raise ValueError("too big")
    with Image.open(io.BytesIO(raw)) as img:
        img = img.convert("RGB")
        img.thumbnail((side, side))
        out = io.BytesIO()
        img.save(out, "JPEG", quality=90)
    return out.getvalue()


def have(con, source, source_id):
    return con.execute("SELECT 1 FROM works WHERE source=? AND source_id=?", (source, source_id)).fetchone()


def import_works(con, uploads, fetch=_get, artists=None, per_artist=PER_ARTIST, cap=CAP, log=None):
    """Adds public-domain works for each artist (Art Institute first, then the Met), skipping what's
    already in. A source that's busy or down is skipped this time. Returns how many were added."""
    added = 0
    for name in artists or ARTISTS:
        total = con.execute("SELECT COUNT(*) FROM works WHERE source<>'' AND visibility='public'").fetchone()[0]
        if total >= cap:
            break
        n = con.execute("SELECT COUNT(*) FROM works WHERE source<>'' AND lower(artist_name)=lower(?)", (name,)).fetchone()[0]
        for finder in (aic_works, met_works):
            if n >= per_artist:
                break
            try:
                found = finder(name, fetch, limit=per_artist - n + 3)
            except Exception as e:
                log and log(f"{finder.__name__} {name}: skipped ({type(e).__name__})")
                continue
            for w in found:
                if n >= per_artist or have(con, w["source"], w["source_id"]):
                    continue
                try:
                    photo = as_jpeg(fetch(w["image"]))
                except Exception:
                    continue
                fname = f"museum-{w['source']}-{w['source_id']}-{secrets.token_hex(4)}.jpg"
                (uploads / fname).write_bytes(photo)
                # the museum's own record counts as paperwork for each detail it gives
                sources = {f: "paperwork" for f, k in (("artist", "artist"), ("title", "title"), ("year", "year"),
                                                       ("medium", "medium"), ("size", "size")) if w[k]}
                con.execute("INSERT INTO works (owner_id, artist_name, title, year, medium, size, sources, photo_file, visibility,"
                            " source, source_id, source_url, credit) VALUES (NULL,?,?,?,?,?,?,?,'public',?,?,?,?)",
                            (w["artist"], w["title"], w["year"], w["medium"], w["size"], json.dumps(sources), fname,
                             w["source"], w["source_id"], w["link"], w["credit"]))
                if not con.execute("SELECT 1 FROM artists WHERE lower(name)=lower(?)", (name,)).fetchone():
                    con.execute("INSERT INTO artists (name, source) VALUES (?, 'museum')", (name,))
                con.commit()
                n += 1
                added += 1
                log and log(f"added {w['source']} {w['source_id']}: {w['title']} ({name})")
    return added


def remove_all(con, uploads):
    """Takes every museum work out, with its photo, posts about it, and artist pages made only for it."""
    rows = con.execute("SELECT id, photo_file FROM works WHERE source<>''").fetchall()
    for r in rows:
        con.execute("DELETE FROM posts WHERE work_id=?", (r["id"],))
        con.execute("DELETE FROM show_works WHERE work_id=?", (r["id"],))
        con.execute("DELETE FROM works WHERE id=?", (r["id"],))
        if r["photo_file"]:
            for f in uploads.glob(r["photo_file"].rsplit(".", 1)[0] + "*"):
                f.unlink(missing_ok=True)
    con.execute("DELETE FROM artists WHERE source='museum' AND user_id IS NULL AND NOT EXISTS "
                "(SELECT 1 FROM works w WHERE lower(trim(w.artist_name))=lower(artists.name))")
    con.commit()
    return len(rows)


if __name__ == "__main__":
    import db
    con = db.connect(os.environ.get("LAWHA_DB"))
    db.init(con)
    if "--remove" in sys.argv:
        print("removed", remove_all(con, db.UPLOADS))
    else:
        print("added", import_works(con, db.UPLOADS, log=print))
