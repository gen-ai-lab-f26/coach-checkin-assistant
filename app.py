"""LawHa. Run with:  python app.py   then open http://127.0.0.1:5000

Anyone can browse Artworks, Artists and Viewing without an account.
Members sign in to keep an Inventory, build shows in the Curation Studio and
collaborate in the Inner Circle.

Locked down:
- Runs only on this computer (127.0.0.1), never in debug mode.
- Passwords are stored as scrypt hashes. Sign-in locks after repeated wrong tries.
- Every form carries a CSRF token; the session cookie is HttpOnly and SameSite=Strict.
- Photos are re-drawn without GPS or camera data and stored in private/ (git-ignored).
  A private work's photo is only served to its owner and to members of a show it is in.
- Nothing is shown publicly until every label in a show is approved.
"""
import datetime
import functools
import json
import math
from urllib.parse import urlparse
import os
import re
import secrets
import threading
import time
import base64
import io
from pathlib import Path

from flask import (Flask, abort, flash, g, jsonify, redirect, render_template, request, send_file, session, url_for)
from werkzeug.security import check_password_hash, generate_password_hash

import artist_photos
import public_art
import db
import extract
import export as export_mod
import matching
import scan
from core import call_model
from guardrails import FACT_FIELDS, check, facts_line, find_flags, input_corpus, ready_to_publish
from privacy import PhotoError, clean_photo, crop_photo, small_data_url

ROOT = Path(__file__).resolve().parent
ROLES = {"collector": "Collector", "artist": "Artist", "gallery": "Gallery"}
SOURCES = {"memory": "I remember", "paperwork": "I have paperwork", "unknown": "I don't know"}
# On the review form a blank can also hold the AI's first guess. A guess is saved apart from the
# owner's facts (works.guesses) and is never shown on labels, public pages or For You.
FORM_SOURCES = {"estimate": "AI guess, not checked", **SOURCES}
FIELD_LABELS = {"artist": "Artist", "title": "Title", "year": "Year it was made", "medium": "Medium",
                "size": "Size", "acquired": "Where and when you got it", "series": "Series",
                "edition": "Edition number (for prints)"}
COLUMN = {"artist": "artist_name", "title": "title", "year": "year", "medium": "medium",
          "size": "size", "acquired": "acquired", "series": "series", "edition": "edition"}
MEDIUMS = ["Oil on canvas", "Acrylic on canvas", "Oil or acrylic on paper", "Watercolour on paper",
           "Ink on paper", "Pencil or charcoal on paper", "Pastel", "Mixed media", "Collage",
           "Screen print", "Lithograph", "Etching", "Woodcut or linocut", "Giclée print",
           "Photograph", "Digital art", "Sculpture", "Ceramic", "Textile", "Glass"]

server = Flask(__name__, template_folder=str(ROOT / "templates"), static_folder=str(ROOT / "static"))
server.config.update(
    SECRET_KEY=os.environ.get("LAWHA_SECRET_KEY") or secrets.token_hex(32),
    SESSION_COOKIE_HTTPONLY=True,
    SESSION_COOKIE_SAMESITE="Lax",       # Strict signed people out when they opened a LawHa link from a text or Instagram
    SESSION_COOKIE_SECURE=os.environ.get("LAWHA_HTTPS") == "1",   # hosted: the sign-in cookie only travels over https
    PERMANENT_SESSION_LIFETIME=datetime.timedelta(hours=8),
    MAX_CONTENT_LENGTH=70 * 1024 * 1024,   # a full-size work photo plus a paperwork photo
)
DB_FILE = os.environ.get("LAWHA_DB")      # checks use a throwaway database


def get_db():
    if "db" not in g:
        g.db = db.connect(DB_FILE)
        db.init(g.db)          # creates the tables; sample content only if LAWHA_SAMPLES=1
    return g.db


@server.teardown_appcontext
def close_db(_exc):
    con = g.pop("db", None)
    if con is not None:
        con.close()


# ---------- security plumbing ----------

@server.before_request
def csrf_protect():
    if "csrf" not in session:
        session["csrf"] = secrets.token_urlsafe(32)
    if request.method == "POST":
        sent = request.form.get("csrf") or request.headers.get("X-CSRF", "")
        if not secrets.compare_digest(sent, session["csrf"]):
            abort(400, "This form expired. Please go back, reload the page and try again.")


@server.after_request
def lock_headers(resp):
    resp.headers["X-Frame-Options"] = "DENY"
    resp.headers["X-Content-Type-Options"] = "nosniff"
    resp.headers["Referrer-Policy"] = "no-referrer"
    resp.headers["Content-Security-Policy"] = (
        "default-src 'self'; img-src 'self' data: https://images.unsplash.com; style-src 'self' 'unsafe-inline' https://fonts.googleapis.com; "
        "font-src 'self' https://fonts.gstatic.com; "
        "script-src 'self' 'unsafe-inline'; frame-ancestors 'none'; form-action 'self'; base-uri 'none'")
    if request.endpoint == "static":
        # the stylesheet and scripts: links carry the file's version (?v=), so browsers can keep
        # them; a new deploy changes the link. Without a version, keep them only briefly.
        resp.headers["Cache-Control"] = ("public, max-age=31536000, immutable" if request.args.get("v")
                                         else "public, max-age=300")
    elif session.get("uid") and not resp.mimetype.startswith("image/"):
        # no copies of private pages or exports in the browser cache. Photos set their own rule.
        resp.headers["Cache-Control"] = "no-store"
    return resp


@server.url_defaults
def static_version(endpoint, values):
    """Adds the file's version to links to the stylesheet and scripts, so browsers can keep them
    until the file changes."""
    if endpoint == "static" and "filename" in values and "v" not in values:
        try:
            values["v"] = int((Path(server.static_folder) / values["filename"]).stat().st_mtime)
        except OSError:
            pass


class Lockout:
    """Five wrong passwords for one email locks that email for a minute."""

    def __init__(self, tries=5, seconds=60):
        self.tries, self.seconds, self.state = tries, seconds, {}

    def locked(self, key):
        fails, until = self.state.get(key, (0, 0))
        return max(0, int(until - time.time()))

    def fail(self, key):
        fails, until = self.state.get(key, (0, 0))
        fails += 1
        self.state[key] = (0, time.time() + self.seconds) if fails >= self.tries else (fails, until)

    def clear(self, key):
        self.state.pop(key, None)


lockout = Lockout()


def current_user():
    if "user" not in g:
        uid = session.get("uid")
        g.user = get_db().execute("SELECT * FROM users WHERE id=?", (uid,)).fetchone() if uid else None
    return g.user


def login_required(view):
    @functools.wraps(view)
    def wrapped(*a, **kw):
        if not current_user():
            flash("Please sign in first.")
            return redirect(url_for("login", next=request.path))
        return view(*a, **kw)
    return wrapped


def display_name(user_row):
    if not user_row:
        return "LawHa sample"
    return "A private member" if user_row["anonymous"] else user_row["name"]


PLAIN_REASONS = {
    "value": "LawHa doesn't say what a work is worth.",
    "authenticity": "This says the work is authentic or original. Only the owner can vouch for that.",
    "history": "This mentions a museum, show, award or reputation. Is it true?",
    "year": "This year isn't in what you told us.",
    "name": "This name isn't in what you told us.",
    "model": "The AI added this from its own knowledge, not from you.",
    "paperwork": "The paperwork and what you typed don't match.",
}


def plain_reason(f):
    quote = re.search(r"“(.*)”", f["reason"])
    kind = f["key"].split(":")[0]
    text = PLAIN_REASONS.get(kind, f["reason"])
    if "from your notes" in f["reason"]:
        text += " (It came from your own notes.)"
    if kind == "paperwork":
        return text + " " + f["reason"].split(": ", 1)[-1]
    return text + (f" “{quote.group(1)}”" if quote else "")


server.add_template_filter(lambda s: json.loads(s or "{}"), "fromjson")


@server.context_processor
def inject():
    return {"me": current_user(), "csrf_token": session.get("csrf", ""), "ROLES": ROLES, "SOURCES": SOURCES,
            "FIELD_LABELS": FIELD_LABELS, "FORM_SOURCES": FORM_SOURCES, "MEDIUMS": MEDIUMS, "PHOTO_STYLES": PHOTO_STYLES, "BOX_SHAPES": BOX_SHAPES,
            "photo_style_of": photo_style_of, "display_name": display_name, "work_img": work_img,
            "plain_reason": plain_reason, "inv_blurb": inv_blurb, "samples_on": db.samples_on(), "unread": unread_count()}


def inv_blurb(w, owner=False, n=110) -> str:
    """A quick description for an Inventory row. The owner sees their own words about the work (or
    the AI's reading if they made one); others only ever see the material and size."""
    basics = " · ".join(x for x in (w["medium"], w["size"]) if x)
    text = ""
    if owner:
        try:
            reading = json.loads(w["about"] or "{}").get("reading", "")
        except (ValueError, TypeError, AttributeError):
            reading = ""
        text = " ".join((w["notes"] or w["description"] or reading or "").split())
        if len(text) > n:
            text = text[:n].rsplit(" ", 1)[0].rstrip(",.;:") + "…"
    return text or basics


def unread_count() -> int:
    u = current_user()
    if not u:
        return 0
    return get_db().execute("SELECT COUNT(*) FROM messages WHERE to_user=? AND read=0", (u["id"],)).fetchone()[0]


def log_activity(text, link="", public=True):
    u = current_user()
    get_db().execute("INSERT INTO activity (user_id, text, link, public) VALUES (?,?,?,?)",
                     (u["id"] if u else None, text, link, 1 if public else 0))


# ---------- works, facts and photos ----------

def work_facts(w) -> dict:
    sources = json.loads(w["sources"] or "{}")
    return {f: {"value": w[COLUMN[f]] or "", "source": sources.get(f, "unknown")} for f in FACT_FIELDS}


def form_facts(w) -> dict:
    """For the owner's own form only: the facts, plus the AI's first guess in each blank."""
    facts, guesses = work_facts(w), json.loads(w["guesses"] or "{}")
    for name, g in guesses.items():
        if name in facts and not facts[name]["value"] and isinstance(g, dict):
            page = g.get("source") if isinstance(g.get("source"), dict) else {}
            url = page.get("url", "") if str(page.get("url", "")).startswith("https://") else ""
            facts[name] = {"value": g.get("value", ""), "source": "estimate", "why": g.get("why", ""), "doc": bool(g.get("from_doc")),
                           "page": url, "site": urlparse(url).netloc.removeprefix("www.") if url else ""}
    return facts


def edition_from(f) -> str:
    """Two small boxes, "12" of "50", stored as "12/50"."""
    n, of = f.get("edition_n", "").strip()[:8], f.get("edition_of", "").strip()[:8]
    if n or of:
        return f"{n or '?'}/{of or '?'}"
    return f.get("edition", "").strip()[:20]


def medium_from(f) -> str:
    """The medium dropdown, or the text box under "Other"."""
    pick = f.get("medium_pick", "")
    return pick if pick in MEDIUMS else f.get("medium", "").strip()[:200]


def work_dict(w, with_photos=False) -> dict:
    d = {"id": str(w["id"]), "facts": work_facts(w), "notes": w["notes"] or "",
         "has_paperwork": bool(w["paperwork_file"])}
    if with_photos:
        for key, col in (("photo", "photo_file"), ("paperwork", "paperwork_file")):
            if w[col]:
                raw = (db.UPLOADS / w[col]).read_bytes()
                d[key] = "data:image/jpeg;base64," + base64.b64encode(raw).decode()
    return d


DISPLAY_SIDES = (800, 1600, 2400)      # lighter copies for grids and pages; the full photo is for zooming


def work_img(w, token="", size=1600):
    """The work's photo at a display size (size=None for the full photo, for zooming in)."""
    if w["image_url"]:
        return w["image_url"]
    if w["photo_file"]:
        return url_for("media", work_id=w["id"], kind="photo", t=token or None, w=size)
    return ""


def display_copy(name: str, side: int):
    """A smaller copy of a stored photo, made once and kept next to it."""
    from PIL import Image
    small = db.UPLOADS / f"{Path(name).stem}.w{side}.jpg"
    if not small.exists():
        with Image.open(db.UPLOADS / name) as img:
            if max(img.size) <= side:
                return db.UPLOADS / name
            img = img.convert("RGB")
            img.thumbnail((side, side), Image.LANCZOS)
            img.save(small, "JPEG", quality=90, optimize=True, progressive=True)
    return small


PHOTO_STYLES = {"frame": "With frame", "noframe": "Without frame"}
# The box the photo sits in, like a phone's photo editor: the artwork's own shape (from its size),
# or a fixed shape picked from a small dropdown. width / height.
BOX_SHAPES = {"fit": "The artwork's shape", "square": "Square", "tall": "Tall (4:5)", "wide": "Wide (3:2)"}
FIXED_SHAPES = {"square": 1.0, "tall": 0.8, "wide": 1.5}
BOX_BACKGROUND = (244, 241, 236)          # soft paper colour around a work zoomed out to fit
SHOWN_SIDE = 6000


def styled_photo(original: str, style: str, hint=None):
    """Makes the photo people see from the owner's original: a straightened "scan", with or without
    the frame. Returns (file name shown, list of photo problems)."""
    raw = (db.UPLOADS / original).read_bytes()
    try:
        r = scan.make_scan(raw, hint, keep_frame=(style != "noframe"))
    except Exception:
        return original, []
    out = r["scan"]
    if out is None and hint:              # edges not found: fall back to the AI's box
        try:
            out = crop_photo(raw, hint)
        except Exception:
            out = None
    if out is None:
        return original, r["problems"]
    name = secrets.token_hex(16) + ".jpg"
    (db.UPLOADS / name).write_bytes(out)
    return name, r["problems"]


def art_aspect(size_text: str, photo_aspect: float) -> float:
    """The artwork's shape (width / height) from its size, e.g. "100 x 70 cm". Sizes are written either
    way round, so we take whichever reading is closer to the photo. No size: the photo's own shape."""
    nums = [float(n.replace(",", ".")) for n in re.findall(r"\d+(?:[.,]\d+)?", size_text or "")]
    nums = [n for n in nums if n > 0][:2]
    if len(nums) < 2:
        return photo_aspect
    a, b = nums[0] / nums[1], nums[1] / nums[0]
    return a if abs(math.log(a / photo_aspect)) <= abs(math.log(b / photo_aspect)) else b


def view_from(f) -> dict:
    """Where the owner put the photo in its box: shape, zoom (1 = the whole work fits) and the centre
    of the view as fractions of the photo. Empty when they didn't move anything."""
    shape = f.get("view_shape", "fit")
    shape = shape if shape in BOX_SHAPES else "fit"
    def num(k, lo, hi, default):
        try:
            v = float(f.get(k, "") or default)
        except ValueError:
            v = default
        return max(lo, min(hi, v)) if math.isfinite(v) else default
    v = {"shape": shape, "zoom": round(num("view_zoom", 1, 5, 1), 3),
         "x": round(num("view_x", 0, 1, 0.5), 4), "y": round(num("view_y", 0, 1, 0.5), 4)}
    return {} if v == {"shape": "fit", "zoom": 1, "x": 0.5, "y": 0.5} else v


def view_box(W, H, aspect, zoom, x, y):
    """The part of the photo the box shows, in photo pixels: (left, top, width, height). At zoom 1 the
    whole photo fits inside the box; zooming in cuts in. The same sums run in the browser preview."""
    if W / H > aspect:
        vw, vh = W, W / aspect
    else:
        vw, vh = H * aspect, H
    vw, vh = vw / zoom, vh / zoom
    cx = W / 2 if vw >= W else min(max(x * W, vw / 2), W - vw / 2)
    cy = H / 2 if vh >= H else min(max(y * H, vh / 2), H - vh / 2)
    return cx - vw / 2, cy - vh / 2, vw, vh


def framed(name: str, view: dict, size_text: str = "") -> str:
    """Puts a scan in its box the way the owner placed it. Returns the new file (or the same one)."""
    if not view:
        return name
    from PIL import Image
    img = Image.open(db.UPLOADS / name).convert("RGB")
    W, H = img.size
    aspect = FIXED_SHAPES.get(view.get("shape")) or art_aspect(size_text, W / H)
    left, top, vw, vh = view_box(W, H, aspect, view.get("zoom", 1), view.get("x", 0.5), view.get("y", 0.5))
    box = Image.new("RGB", (max(1, round(vw)), max(1, round(vh))), BOX_BACKGROUND)
    box.paste(img, (round(-left), round(-top)))
    box.thumbnail((SHOWN_SIDE, SHOWN_SIDE))
    out = secrets.token_hex(16) + ".jpg"
    box.save(db.UPLOADS / out, "JPEG", quality=95, subsampling=0)
    return out


def photo_style_of(w) -> str:
    return w["photo_style"] if w["photo_style"] in PHOTO_STYLES else "frame"


def save_upload(file_storage) -> str:
    """Cleans an uploaded photo (no GPS/camera data) and stores it in private/uploads."""
    raw = file_storage.read()
    data_url = "data:image/upload;base64," + base64.b64encode(raw).decode()
    clean = clean_photo(data_url)
    name = secrets.token_hex(16) + ".jpg"
    (db.UPLOADS / name).write_bytes(base64.b64decode(clean.split(",", 1)[1]))
    return name


MAX_PDF_BYTES = 15 * 1024 * 1024


def save_paperwork(file_storage):
    """A receipt or certificate: a photo (cleaned like any photo) or a PDF (kept as it is, owner-only).
    Returns (file name, the PDF's words or "", a small copy of the photo for the AI or "")."""
    head = file_storage.stream.read(5)
    file_storage.stream.seek(0)
    if head != b"%PDF-":
        name = save_upload(file_storage)
        return name, "", small_data_url((db.UPLOADS / name).read_bytes(), side=1600)
    raw = file_storage.read()
    if len(raw) > MAX_PDF_BYTES:
        raise PhotoError("That PDF is larger than 15 MB. Please use a smaller one.")
    name = secrets.token_hex(16) + ".pdf"
    (db.UPLOADS / name).write_bytes(raw)
    return name, extract.pdf_text(raw), ""


def member_role(show_id, uid):
    if not uid:
        return None
    r = get_db().execute("SELECT role FROM show_members WHERE show_id=? AND user_id=?", (show_id, uid)).fetchone()
    return r["role"] if r else None


def can_see_work(w, token=""):
    """Public works, your own works, works of someone whose Inventory is on their page, works in a show
    you belong to, or in a show that's shared with you."""
    u = current_user()
    if w["visibility"] == "public" or w["is_sample"]:
        return True
    if u and w["owner_id"] == u["id"]:
        return True
    con = get_db()
    if w["owner_id"] and con.execute("SELECT 1 FROM users WHERE id=? AND inventory_public=1 AND anonymous=0",
                                     (w["owner_id"],)).fetchone():
        return True     # the owner put their whole Inventory on their page
    shows = con.execute("SELECT s.* FROM shows s JOIN show_works sw ON sw.show_id=s.id WHERE sw.work_id=?",
                        (w["id"],)).fetchall()
    for s in shows:
        if s["visibility"] == "public":
            return True
        if s["visibility"] == "link" and token and secrets.compare_digest(token, s["share_token"] or ""):
            return True
        if u and member_role(s["id"], u["id"]):
            return True
    return False


@server.get("/media/work/<int:work_id>/<kind>")
def media(work_id, kind):
    w = get_db().execute("SELECT * FROM works WHERE id=?", (work_id,)).fetchone()
    if not w or kind not in ("photo", "paperwork", "scan"):
        abort(404)
    u = current_user()
    if kind in ("paperwork", "scan"):
        if not (u and w["owner_id"] == u["id"]):     # receipts and certificates: owner only
            abort(404)
    elif not can_see_work(w, request.args.get("t", "")):
        abort(404)
    f = {"photo": w["photo_file"], "scan": w["photo_scan"] or w["photo_file"], "paperwork": w["paperwork_file"]}[kind]
    if not f:
        abort(404)
    style = request.args.get("style")
    if kind == "scan" and style in PHOTO_STYLES and style != w["photo_style"]:
        # a preview of the other look (with or without the frame), made on the spot and not saved
        raw = (db.UPLOADS / (w["photo_original"] or f)).read_bytes()
        try:
            made = scan.make_scan(raw, keep_frame=(style != "noframe"))["scan"]
        except Exception:
            made = None
        resp = send_file(io.BytesIO(made or raw), mimetype="image/jpeg")
        resp.headers["Cache-Control"] = "no-store"
        return resp
    if f.endswith(".pdf"):                      # a PDF of paperwork: downloaded, never opened inside LawHa
        resp = send_file(db.UPLOADS / f, mimetype="application/pdf", as_attachment=True, download_name="paperwork.pdf")
        resp.headers["Cache-Control"] = "no-store"
        return resp
    side = request.args.get("w", type=int)
    path = display_copy(f, side) if side in DISPLAY_SIDES else db.UPLOADS / f
    resp = send_file(path, mimetype="image/jpeg")
    # kept only in the viewer's own browser (never shared caches), so going back and forth is quick
    resp.headers["Cache-Control"] = "private, max-age=600" if w["visibility"] != "public" else "private, max-age=3600"
    return resp


# ---------- browsing (no account needed) ----------

def public_shows(limit=None):
    sql = "SELECT * FROM shows WHERE visibility='public' ORDER BY is_sample ASC, created DESC"
    return get_db().execute(sql + (f" LIMIT {int(limit)}" if limit else "")).fetchall()


@server.get("/")
def home():
    if current_user():
        return redirect(url_for("feed"))
    con = get_db()
    shows = public_shows()
    hero = shows[0] if shows else None
    works = con.execute("SELECT * FROM works WHERE visibility='public' ORDER BY is_sample ASC, source<>'' ASC, created DESC LIMIT 3").fetchall()
    artists = con.execute("SELECT * FROM artists ORDER BY is_sample ASC, id LIMIT 3").fetchall()
    feed = con.execute("SELECT a.*, u.name, u.anonymous FROM activity a LEFT JOIN users u ON u.id=a.user_id "
                       "WHERE a.public=1 ORDER BY a.id DESC LIMIT 5").fetchall()
    return render_template("home.html", hero=hero, works=works, artists=artists, feed=feed)


@server.get("/artworks")
def artworks():
    q, medium = request.args.get("q", "").strip(), request.args.get("medium", "").strip()
    sql, args = "SELECT * FROM works WHERE visibility='public'", []
    if q:
        sql += " AND (title LIKE ? OR artist_name LIKE ? OR medium LIKE ?)"
        args += [f"%{q}%"] * 3
    if medium:
        sql += " AND medium LIKE ?"
        args.append(f"%{medium}%")
    works = get_db().execute(sql + " ORDER BY is_sample ASC, source<>'' ASC, created DESC", args).fetchall()
    media_kinds = ["Oil", "Acrylic", "Watercolour", "Mixed media", "Photography", "Terracotta", "Bronze", "Print"]
    return render_template("artworks.html", works=works, q=q, medium=medium, media_kinds=media_kinds)


@server.get("/artworks/<int:work_id>")
def artwork(work_id):
    w = get_db().execute("SELECT * FROM works WHERE id=?", (work_id,)).fetchone()
    if not w or not can_see_work(w):
        abort(404)
    owner = get_db().execute("SELECT * FROM users WHERE id=?", (w["owner_id"],)).fetchone() if w["owner_id"] else None
    facts = work_facts(w)
    if w["visibility"] != "public" and not (current_user() and w["owner_id"] == current_user()["id"]):
        facts.pop("acquired", None)     # seen through someone's Inventory: the basics only
    is_owner = bool(current_user() and w["owner_id"] == current_user()["id"])
    posts = work_posts(work_id) if (w["visibility"] == "public" or is_owner) else []
    # the page reads like a printed record: how it was got is the owner's alone, never on the public record
    acquired = facts.pop("acquired", None)
    if not is_owner:
        acquired = None
    shows = get_db().execute("SELECT s.id, s.title, s.venue, s.start_date FROM show_works sw JOIN shows s ON s.id=sw.show_id "
                             "WHERE sw.work_id=? AND s.visibility='public' ORDER BY s.start_date, s.id", (work_id,)).fetchall()
    about = json.loads(w["about"] or "{}") if (is_owner or (w["about_public"] and w["visibility"] == "public")) else {}
    if not is_owner:
        about = {k: v for k, v in about.items() if k not in ("to_check", "documenting")}   # advice for the owner only
    return render_template("artwork.html", w=w, owner=owner, facts=facts, line=facts_line({"facts": facts}), about=about,
                           posts=posts, POST_KINDS=POST_KINDS, POST_MAX=POST_MAX, is_owner=is_owner,
                           acquired=acquired, shows=shows, record_no=record_number(w), shared_on=long_date(w["created"]))


@server.get("/artworks/<int:work_id>/record.pdf")
def artwork_record_pdf(work_id):
    """The work's record as a one-page PDF, laid out like its page: only what anyone who can see
    the page already sees (never how it was got, notes, paperwork, AI guesses or prices)."""
    w = get_db().execute("SELECT * FROM works WHERE id=?", (work_id,)).fetchone()
    me = current_user()
    if not w or not me or w["owner_id"] != me["id"]:      # only the owner can download their piece's PDF
        abort(404)
    owner = get_db().execute("SELECT * FROM users WHERE id=?", (w["owner_id"],)).fetchone() if w["owner_id"] else None
    facts = work_facts(w)
    facts.pop("acquired", None)
    artist = facts["artist"]["value"]
    if w["is_sample"]:
        intro = "A sample work, to show how LawHa looks."
    elif w["source"]:
        intro = "From a museum's open collection, which anyone may use" + (f": a work by {artist}." if artist else ".") \
            + (f" {w['credit']}" if w["credit"] else "")
    else:
        intro = f"A work by {artist or 'an artist not named yet'}" \
            + (f", shared on LawHa by {display_name(owner).rstrip('.')}." if owner else ".")
    labels = {"year": "Year", "edition": "Edition"}
    rows = [("Title", f"\u201c{w['title']}\u201d" if w["title"] else "Untitled")]
    rows += [(labels.get(k, FIELD_LABELS[k]), f["value"]) for k, f in facts.items() if f["value"] and k != "title"]
    shows = get_db().execute("SELECT s.title, s.venue, s.start_date FROM show_works sw JOIN shows s ON s.id=sw.show_id "
                             "WHERE sw.work_id=? AND s.visibility='public' ORDER BY s.start_date, s.id", (work_id,)).fetchall()
    shown = ("Shown in " + "; ".join(s["title"] + (f", {s['venue']}" if s["venue"] else "")
                                     + (f" / {s['start_date'][:4]}" if s["start_date"] else "") for s in shows) + ".") if shows else ""
    photo = display_copy(w["photo_file"], 1600) if w["photo_file"] else None
    data = export_mod.build_record({"intro": intro, "facts": rows, "shown": shown, "artist": artist, "photo": photo,
                                    "foot_left": "" if (w["is_sample"] or w["source"]) else f"Shared · {long_date(w['created'])}",
                                    "foot_right": record_number(w)})
    name = re.sub(r"[^A-Za-z0-9]+", "-", w["title"] or "artwork").strip("-")[:60] or "artwork"
    resp = send_file(io.BytesIO(data), mimetype="application/pdf", as_attachment=True, download_name=f"{name}-LawHa-record.pdf")
    resp.headers["Cache-Control"] = "no-store"
    return resp


def record_number(w) -> str:
    """LawHa's own number for a work's page, like the number on a printed card: LAWHA · 2026 · 0007."""
    return f"LAWHA · {(w['created'] or '')[:4] or '----'} · {w['id']:04d}"


def long_date(stamp: str) -> str:
    try:
        d = datetime.datetime.strptime((stamp or "")[:10], "%Y-%m-%d")
    except ValueError:
        return ""
    return f"{d.day} {d.strftime('%B %Y')}".upper()


def sync_artists(con):
    """Every artist named on a work someone shared with everyone gets a page, even if they haven't
    joined LawHa. Private works never create one."""
    con.execute("INSERT INTO artists (name) SELECT DISTINCT trim(w.artist_name) FROM works w "
                "WHERE w.visibility='public' AND trim(coalesce(w.artist_name,''))<>'' AND NOT EXISTS "
                "(SELECT 1 FROM artists a WHERE lower(a.name)=lower(trim(w.artist_name)))")
    con.commit()


def artist_works(con, name, limit=200):
    return con.execute("SELECT * FROM works WHERE visibility='public' AND lower(trim(artist_name))=lower(?) "
                       "ORDER BY created DESC LIMIT ?", (name.strip(), limit)).fetchall()


_photo_jobs, _photo_lock = set(), threading.Lock()
_photo_tried = {}                 # artist id -> when a lookup last failed, to wait before trying again
PHOTO_RETRY_SECONDS = 15 * 60


def artist_photo_job(a, has_works):
    """What to look up for an artist with no picture: their portrait, and one of their own works
    only when there are no shared works on LawHa to show instead. None when there's nothing to do."""
    if a["image_url"] or a["photo_file"] or a["is_sample"] or a["photo_checked"] in ("done", "removed"):
        return None
    if os.environ.get("MOCK") == "1" or os.environ.get("LAWHA_ARTIST_PHOTOS", "1") == "0":
        return None
    if a["photo_checked"] == "no-portrait":
        return None if has_works else "all"
    return "portrait" if has_works else "all"


def find_artist_photo(artist_id, name, job, fetch=None):
    """Looks up and saves a picture. Runs in the background so pages never wait for other sites."""
    fetch = fetch or artist_photos._get
    try:
        found = artist_photos.find_picture(name, fetch, want_works=(job == "all"))
        fname = ""
        if found:
            fname = f"artist-{artist_id}-{secrets.token_hex(6)}.jpg"
            (db.UPLOADS / fname).write_bytes(artist_photos.as_jpeg(fetch(found["url"])))
    except Exception:
        # a source was busy or didn't answer: leave the artist unchecked so a later visit tries
        # again (start_artist_photos waits a while between tries)
        _photo_tried[artist_id] = time.time()
        return
    con = db.connect(DB_FILE)
    try:
        if found:
            con.execute("UPDATE artists SET photo_file=?, photo_kind=?, photo_credit=?, photo_link=?, photo_checked='done' "
                        "WHERE id=? AND coalesce(photo_file,'')=''",
                        (fname, found["kind"], found["credit"][:300], found["link"][:300], artist_id))
        else:
            con.execute("UPDATE artists SET photo_checked=? WHERE id=?",
                        ("no-portrait" if job == "portrait" else "done", artist_id))
        con.commit()
    finally:
        con.close()


def start_artist_photos(rows, limit=3):
    """rows: (artist, has_works). Starts at most a few lookups per page view."""
    started = 0
    for a, has_works in rows:
        job = artist_photo_job(a, has_works)
        if not job or started >= limit or time.time() - _photo_tried.get(a["id"], 0) < PHOTO_RETRY_SECONDS:
            continue
        with _photo_lock:
            if a["id"] in _photo_jobs:
                continue
            _photo_jobs.add(a["id"])
        started += 1

        def run(aid=a["id"], name=a["name"], job=job):
            try:
                find_artist_photo(aid, name, job)
            finally:
                with _photo_lock:
                    _photo_jobs.discard(aid)
        threading.Thread(target=run, daemon=True).start()


def artist_picture(a, first_work=None):
    """The picture for an artist: their own, their portrait from the web, one of their works shared
    on LawHa, and only then one of their works from the web."""
    if a["image_url"]:
        return {"src": a["image_url"]}
    photo = {"src": url_for("artist_media", artist_id=a["id"]), "credit": a["photo_credit"],
             "link": a["photo_link"], "kind": a["photo_kind"]} if a["photo_file"] else None
    if photo and photo["kind"] == "portrait":
        return photo
    if first_work:
        return {"src": work_img(first_work, size=800), "work": True}
    return photo or {}


def artist_list(con, q=""):
    """Artists with a page: those who joined, and those named on at least one shared work."""
    sync_artists(con)
    sql, args = "SELECT * FROM artists", []
    if q:
        sql += " WHERE name LIKE ? OR location LIKE ?"
        args = [f"%{q}%"] * 2
    out = []
    for a in con.execute(sql + " ORDER BY name", args).fetchall():
        works = artist_works(con, a["name"], 1)
        if not (a["user_id"] or a["is_sample"] or works):
            continue                          # named only on works that are now private
        pic = artist_picture(a, works[0] if works else None)
        out.append({"a": a, "img": pic.get("src", ""), "pic": pic, "has_works": bool(works)})
    start_artist_photos([(x["a"], x["has_works"]) for x in out])
    return out


@server.get("/artists")
def artists():
    q = request.args.get("q", "").strip()
    return render_template("artists.html", artists=artist_list(get_db(), q), q=q)


@server.get("/artists/<int:artist_id>")
def artist(artist_id):
    con, u = get_db(), current_user()
    sync_artists(con)
    a = con.execute("SELECT * FROM artists WHERE id=?", (artist_id,)).fetchone()
    if not a:
        abort(404)
    works = artist_works(con, a["name"])
    if not (a["user_id"] or a["is_sample"] or works):
        abort(404)
    claimed = u and con.execute("SELECT 1 FROM artist_claims WHERE artist_id=? AND user_id=?",
                                (artist_id, u["id"])).fetchone()
    start_artist_photos([(a, bool(works))])
    pic = artist_picture(a)            # the works are on the page already, so no work photo here
    followed, followers = follow_state("artist", artist_id)
    museum_only = bool(works) and all(w["source"] for w in works)
    return render_template("artist.html", a=a, works=works, claimed=claimed, pic=pic, followed=followed, followers=followers,
                           museum_only=museum_only)


@server.get("/media/artist/<int:artist_id>")
def artist_media(artist_id):
    a = get_db().execute("SELECT photo_file FROM artists WHERE id=?", (artist_id,)).fetchone()
    if not a or not a["photo_file"]:
        abort(404)
    resp = send_file(db.UPLOADS / a["photo_file"], mimetype="image/jpeg")
    resp.headers["Cache-Control"] = "public, max-age=86400"
    return resp


@server.post("/artists/<int:artist_id>/photo/remove")
@login_required
def artist_photo_remove(artist_id):
    """The artist (once their page is linked to their account) can take the picture down."""
    con, u = get_db(), current_user()
    a = con.execute("SELECT * FROM artists WHERE id=? AND user_id=?", (artist_id, u["id"])).fetchone()
    if not a:
        abort(404)
    if a["photo_file"]:
        (db.UPLOADS / a["photo_file"]).unlink(missing_ok=True)
    con.execute("UPDATE artists SET photo_file='', photo_kind='', photo_credit='', photo_link='', photo_checked='removed' "
                "WHERE id=?", (artist_id,))
    con.commit()
    flash("Picture removed. It won't come back.")
    return redirect(url_for("artist", artist_id=artist_id))


@server.get("/artists/named")
def artist_named():
    """From an artist's name on a work to their page."""
    con = get_db()
    sync_artists(con)
    a = con.execute("SELECT id FROM artists WHERE lower(name)=lower(?)", (request.args.get("n", "").strip(),)).fetchone()
    if not a:
        abort(404)
    return redirect(url_for("artist", artist_id=a["id"]))


@server.post("/artists/<int:artist_id>/claim")
@login_required
def artist_claim(artist_id):
    """An artist says "this page is me". We note it and confirm with them before linking it to
    their account; until then the page stays as it is."""
    con, u = get_db(), current_user()
    a = con.execute("SELECT * FROM artists WHERE id=? AND user_id IS NULL AND is_sample=0", (artist_id,)).fetchone()
    if not a:
        abort(404)
    con.execute("INSERT OR IGNORE INTO artist_claims (artist_id, user_id, note) VALUES (?,?,?)",
                (artist_id, u["id"], request.form.get("note", "").strip()[:500]))
    con.commit()
    flash("Thank you. We'll get in touch to confirm it's you, then link this page to your account.")
    return redirect(url_for("artist", artist_id=artist_id))


@server.get("/viewing")
def viewing():
    return render_template("viewing.html", shows=public_shows())


def show_view(s, token=""):
    con = get_db()
    rows = con.execute("SELECT w.*, sw.label FROM show_works sw JOIN works w ON w.id=sw.work_id "
                       "WHERE sw.show_id=? ORDER BY sw.position, sw.rowid", (s["id"],)).fetchall()
    items = [{"w": r, "line": facts_line({"facts": work_facts(r)}), "label": r["label"],
              "img": work_img(r, token)} for r in rows]
    hosts = con.execute("SELECT u.* FROM show_members m JOIN users u ON u.id=m.user_id WHERE m.show_id=? "
                        "ORDER BY m.role DESC", (s["id"],)).fetchall()
    return render_template("show.html", s=s, items=items, hosts=hosts, token=token)


@server.get("/viewing/<int:show_id>")
def show_public(show_id):
    s = get_db().execute("SELECT * FROM shows WHERE id=?", (show_id,)).fetchone()
    if not s:
        abort(404)
    u = current_user()
    if s["visibility"] != "public" and not (u and member_role(s["id"], u["id"])):
        abort(404)
    return show_view(s)


@server.get("/v/<token>")
def show_link(token):
    s = get_db().execute("SELECT * FROM shows WHERE share_token=? AND visibility IN ('link','public')",
                         (token,)).fetchone()
    if not s:
        abort(404)
    return show_view(s, token)


# ---------- accounts ----------

@server.route("/signup", methods=["GET", "POST"])
def signup():
    if request.method == "POST":
        f = request.form
        email, name, role = f.get("email", "").strip().lower(), f.get("name", "").strip(), f.get("role", "")
        pw = f.get("password", "")
        error = None
        if not re.fullmatch(r"[^@\s]+@[^@\s]+\.[^@\s]+", email):
            error = "Please enter a valid email."
        elif not name:
            error = "Please enter your name (or your gallery's name)."
        elif role not in ROLES:
            error = "Please choose collector, artist or gallery."
        elif len(pw) < 10:
            error = "Please use a password of at least 10 characters."
        elif get_db().execute("SELECT 1 FROM users WHERE email=?", (email,)).fetchone():
            error = "There's already an account with that email. Try signing in."
        if error:
            flash(error)
            return render_template("signup.html", form=f), 400
        con = get_db()
        cur = con.execute("INSERT INTO users (email, name, role, anonymous, pw_hash) VALUES (?,?,?,?,?)",
                          (email, name, role, 1 if f.get("anonymous") else 0, generate_password_hash(pw)))
        if role == "artist":
            con.execute("INSERT INTO artists (name, user_id) VALUES (?,?)", (name, cur.lastrowid))
        con.commit()
        session.clear()
        session["csrf"] = secrets.token_urlsafe(32)   # fresh token after signing in
        session["uid"] = cur.lastrowid
        session.permanent = True
        flash("Welcome to LawHa.")
        return redirect(url_for("inventory"))
    return render_template("signup.html", form={})


@server.route("/login", methods=["GET", "POST"])
def login():
    if request.method == "POST":
        email, pw = request.form.get("email", "").strip().lower(), request.form.get("password", "")
        wait = lockout.locked(email)
        if wait:
            flash(f"Too many tries. Please wait {wait} seconds.")
            return render_template("login.html", email=email), 429
        u = get_db().execute("SELECT * FROM users WHERE email=?", (email,)).fetchone()
        if u and check_password_hash(u["pw_hash"], pw):
            lockout.clear(email)
            session.clear()
            session["csrf"] = secrets.token_urlsafe(32)
            session["uid"] = u["id"]
            session.permanent = True
            nxt = request.args.get("next", "")
            return redirect(nxt if nxt.startswith("/") and not nxt.startswith("//") else url_for("home"))
        lockout.fail(email)
        flash("That email and password don't match.")
        return render_template("login.html", email=email), 401
    return render_template("login.html", email="")


@server.post("/logout")
def logout():
    session.clear()
    return redirect(url_for("home"))


@server.route("/profile", methods=["GET", "POST"])
@login_required
def profile():
    u = current_user()
    if request.method == "POST":
        f = request.form
        role = f.get("role") if f.get("role") in ROLES else u["role"]
        get_db().execute("UPDATE users SET name=?, role=?, bio=?, location=?, anonymous=?, taste=? WHERE id=?",
                         (f.get("name", "").strip() or u["name"], role, f.get("bio", "").strip()[:1000],
                          f.get("location", "").strip()[:120], 1 if f.get("anonymous") else 0,
                          f.get("taste", "").strip()[:1000], u["id"]))
        if role == "artist" and not get_db().execute("SELECT 1 FROM artists WHERE user_id=?", (u["id"],)).fetchone():
            get_db().execute("INSERT INTO artists (name, user_id) VALUES (?,?)", (u["name"], u["id"]))
        get_db().commit()
        flash("Saved.")
        return redirect(url_for("profile"))
    return render_template("profile.html", u=u)


# ---------- for you: recommendations ----------

@server.get("/for-you")
@login_required
def for_you():
    u = current_user()
    result, when = matching.load(get_db(), u["id"])
    return render_template("for_you.html", u=u, me_text=matching.member_text(get_db(), u), result=result, when=when,
                           KINDS=matching.KINDS)


@server.post("/for-you/refresh")
@login_required
def for_you_refresh():
    u = current_user()
    me_text = matching.member_text(get_db(), u)
    if not me_text.strip():
        flash("Tell us a little first: say what you're into, or add a work.")
        return redirect(url_for("profile"))
    result = matching.recommend(me_text, matching.items_for(get_db(), u), tier=request.form.get("tier", "cheap"))
    matching.save(get_db(), u["id"], result)
    if result.get("note"):
        flash(result["note"])
    return redirect(url_for("feed"))


# ---------- inventory: your own works ----------

TILES = {"small": "Small", "wide": "Wide", "tall": "Tall", "big": "Big"}
BACKGROUNDS = {"#f7f4ef": "Paper", "#ffffff": "White", "#e9e4da": "Linen", "#1d1d1b": "Charcoal",
               "#23362c": "Deep green", "#7a3b2e": "Terracotta", "#1f2a44": "Night blue"}


def collection_look(u):
    """The member's choices for their collection page, with safe defaults."""
    try:
        look = json.loads(u["collection_look"] or "{}")
    except (ValueError, TypeError):
        look = {}
    bg = look.get("bg", "")
    if not re.fullmatch(r"#[0-9a-fA-F]{6}", bg or ""):
        bg = "#f7f4ef"
    fit = look.get("fit") if look.get("fit") in ("whole", "fill") else "whole"
    r, g_, b = (int(bg[i:i + 2], 16) for i in (1, 3, 5))
    return {"bg": bg, "fit": fit, "dark": (0.299 * r + 0.587 * g_ + 0.114 * b) < 128}


def arranged(rows):
    """Works in the owner's order: placed ones first by their place, then new ones, newest first."""
    rows = list(rows)
    placed = sorted([w for w in rows if w["position"] is not None], key=lambda w: w["position"])
    new = sorted([w for w in rows if w["position"] is None], key=lambda w: w["created"] or "", reverse=True)
    return new + placed


@server.get("/collection")
@login_required
def collection():
    """My collection: the works you share with everyone, laid out your way. This is what others see on your page."""
    u, con = current_user(), get_db()
    works = arranged(con.execute("SELECT * FROM works WHERE owner_id=? AND visibility='public'", (u["id"],)).fetchall())
    private = con.execute("SELECT COUNT(*) FROM works WHERE owner_id=? AND visibility<>'public'", (u["id"],)).fetchone()[0]
    return render_template("collection.html", works=works, look=collection_look(u), private=private, POST_MAX=POST_MAX)


INV_SORTS = {"mine": "My order", "title": "Title", "artist": "Artist", "year": "Year", "newest": "Newest first"}
INV_GROUPS = {"none": "No groups", "artist": "By artist", "medium": "By material", "shared": "Shared or only me"}
INV_VIEWS = {"list": "List", "grid": "Grid"}


def inventory_look(u):
    try:
        look = json.loads(u["inventory_look"] or "{}")
    except (ValueError, TypeError):
        look = {}
    return {"sort": look.get("sort") if look.get("sort") in INV_SORTS else "mine",
            "group": look.get("group") if look.get("group") in INV_GROUPS else "none",
            "view": "list"}           # Safi: the Inventory is always a list


def _year_key(w):
    m = re.search(r"\d{3,4}", w["year"] or "")
    return (0, int(m.group())) if m else (1, 0)


def inventory_groups(rows, look, visitor=False):
    """Every work, in the owner's chosen order and groups: [(group name or '', [works])]."""
    rows, sort = list(rows), look["sort"]
    if sort == "mine":
        placed = sorted([w for w in rows if w["inv_position"] is not None], key=lambda w: w["inv_position"])
        new = sorted([w for w in rows if w["inv_position"] is None], key=lambda w: w["created"] or "", reverse=True)
        rows = new + placed
    elif sort == "newest":
        rows.sort(key=lambda w: (w["created"] or "", w["id"]), reverse=True)
    elif sort == "year":
        rows.sort(key=lambda w: (_year_key(w), (w["title"] or "").lower()))
    else:
        col = "title" if sort == "title" else "artist_name"
        rows.sort(key=lambda w: ((w[col] or "").strip() == "", (w[col] or "").strip().lower()))
    group = look["group"]
    if group == "shared" and visitor:
        group = "none"
    if group == "none":
        return [("", rows)]
    label = {"artist": lambda w: (w["artist_name"] or "").strip() or "Artist unknown",
             "medium": lambda w: (w["medium"] or "").strip() or "Material not given",
             "shared": lambda w: "Shared with everyone" if w["visibility"] == "public" else "Only you"}[group]
    out = {}
    for w in rows:
        out.setdefault(label(w), []).append(w)
    unknown = ("Artist unknown", "Material not given")
    keys = sorted(out, key=lambda k: (k in unknown, k != "Shared with everyone", k.lower()))
    return [(k, out[k]) for k in keys]


@server.get("/inventory")
@login_required
def inventory():
    """Inventory: every work you own or made, private to you unless you put it on your page."""
    u, con = current_user(), get_db()
    look = inventory_look(u)
    rows = con.execute("SELECT * FROM works WHERE owner_id=?", (u["id"],)).fetchall()
    return render_template("inventory.html", groups=inventory_groups(rows, look), count=len(rows), look=look,
                           INV_SORTS=INV_SORTS, INV_GROUPS=INV_GROUPS, INV_VIEWS=INV_VIEWS)


@server.post("/inventory/look")
@login_required
def inventory_look_save():
    u, f = current_user(), request.form
    look = inventory_look(u)
    for k, allowed in (("sort", INV_SORTS), ("group", INV_GROUPS), ("view", INV_VIEWS)):
        if f.get(k) in allowed:
            look[k] = f[k]
    get_db().execute("UPDATE users SET inventory_look=? WHERE id=?", (json.dumps(look), u["id"]))
    get_db().commit()
    return redirect(url_for("inventory"))


@server.post("/inventory/public")
@login_required
def inventory_public():
    u, con = current_user(), get_db()
    on = request.form.get("public") == "on"
    if on and u["anonymous"]:
        flash("Your name is private, so you have no page to show your Inventory on. You can change that in Profile and privacy.")
        return redirect(url_for("inventory"))
    con.execute("UPDATE users SET inventory_public=? WHERE id=?", (1 if on else 0, u["id"]))
    con.commit()
    flash("Your Inventory is on your page. Others see each work's photo, title, artist, year, material and size, never your notes, "
          "paperwork or how you got it." if on else "Your Inventory is private again.")
    return redirect(url_for("inventory"))


@server.route("/inventory/order", methods=["GET", "POST"])
@login_required
def inventory_order():
    """Put the Inventory in your own order with the arrows."""
    u, con = current_user(), get_db()
    rows = con.execute("SELECT * FROM works WHERE owner_id=?", (u["id"],)).fetchall()
    if request.method == "POST":
        mine = {w["id"] for w in rows}
        order = [int(x) for x in request.form.getlist("order") if x.isdigit() and int(x) in mine]
        for pos, wid in enumerate(order):
            con.execute("UPDATE works SET inv_position=? WHERE id=? AND owner_id=?", (pos, wid, u["id"]))
        look = inventory_look(u)
        look["sort"] = "mine"
        con.execute("UPDATE users SET inventory_look=? WHERE id=?", (json.dumps(look), u["id"]))
        con.commit()
        flash("Saved your order.")
        return redirect(url_for("inventory"))
    works = inventory_groups(rows, {"sort": "mine", "group": "none", "view": "list"})[0][1]
    return render_template("inventory_order.html", works=works)


@server.get("/members/<int:member_id>/inventory")
def member_inventory(member_id):
    con = get_db()
    m = con.execute("SELECT * FROM users WHERE id=? AND anonymous=0 AND inventory_public=1", (member_id,)).fetchone()
    if not m:
        abort(404)
    rows = con.execute("SELECT * FROM works WHERE owner_id=?", (member_id,)).fetchall()
    look = inventory_look(m)
    return render_template("member_inventory.html", m=m, groups=inventory_groups(rows, look, visitor=True),
                           count=len(rows), look=look)


@server.route("/inventory/arrange", methods=["GET", "POST"])
@login_required
def arrange():
    """The owner lays out their collection like a grid of tiles: order, tile sizes, background."""
    u, con = current_user(), get_db()
    works = arranged(con.execute("SELECT * FROM works WHERE owner_id=? AND visibility='public'", (u["id"],)).fetchall())
    if request.method == "POST":
        f = request.form
        mine = {w["id"] for w in works}
        order = [int(x) for x in f.getlist("order") if x.isdigit() and int(x) in mine]
        for pos, wid in enumerate(order):
            tile = f.get(f"tile_{wid}", "small")
            con.execute("UPDATE works SET position=?, tile=? WHERE id=? AND owner_id=?",
                        (pos, tile if tile in TILES else "small", wid, u["id"]))
        bg = f.get("bg_custom") if f.get("bg") == "custom" else f.get("bg")
        look = {"bg": bg if re.fullmatch(r"#[0-9a-fA-F]{6}", bg or "") else "#f7f4ef",
                "fit": f.get("fit") if f.get("fit") in ("whole", "fill") else "whole"}
        con.execute("UPDATE users SET collection_look=? WHERE id=?", (json.dumps(look), u["id"]))
        con.commit()
        flash("Saved your layout.")
        return redirect(url_for("collection"))
    return render_template("arrange.html", works=works, look=collection_look(u), TILES=TILES, BACKGROUNDS=BACKGROUNDS)


def work_line(w):
    return ", ".join(x for x in ((w["title"] or "Untitled"), w["artist_name"] and "by " + w["artist_name"], w["year"],
                                 w["medium"], w["series"] and "series " + w["series"]) if x) + \
        (". " + w["description"][:200] if w["description"] else "")


@server.post("/members/me/summary")
@login_required
def member_summary():
    """The AI drafts a summary of you from what you've shared. Only you see it until you choose to show it."""
    con, u = get_db(), current_user()
    if request.form.get("action") in ("show", "hide"):
        con.execute("UPDATE users SET summary_public=? WHERE id=?", (1 if request.form["action"] == "show" else 0, u["id"]))
        con.commit()
        flash("Your summary is on your page." if request.form["action"] == "show" else "Your summary is hidden.")
        return redirect(url_for("member", member_id=u["id"]))
    facts = [f"{ROLES.get(u['role'], '')} on LawHa", u["location"] and "Based in " + u["location"], u["bio"]]
    facts += ["Shares: " + work_line(w) for w in con.execute(
        "SELECT * FROM works WHERE owner_id=? AND visibility='public' ORDER BY created DESC LIMIT 25", (u["id"],))]
    facts += ["Posted: " + p["body"][:200] for p in con.execute(
        "SELECT body FROM posts WHERE user_id=? AND body<>'' ORDER BY id DESC LIMIT 8", (u["id"],))]
    result = extract.summarize("a member (" + ROLES.get(u["role"], "member").lower() + ")", facts)
    if result.get("summary"):
        con.execute("UPDATE users SET summary=?, summary_at=CURRENT_TIMESTAMP WHERE id=?", (result["summary"], u["id"]))
        con.commit()
        flash("Here's your summary. Only you can see it until you press \"Show on my page\".")
    else:
        flash(result["note"])
    return redirect(url_for("member", member_id=u["id"]))


@server.post("/collection/story")
@login_required
def collection_story():
    """The AI writes the story of your collection from the works you share and what you wrote about
    them. Only you see it until you choose to show it on your page."""
    con, u = get_db(), current_user()
    action = request.form.get("action")
    if action in ("show", "hide"):
        con.execute("UPDATE users SET story_public=? WHERE id=?", (1 if action == "show" else 0, u["id"]))
        con.commit()
        flash("The story is on your page." if action == "show" else "The story is hidden from your page.")
        return redirect(url_for("collection") + "#story")
    works = con.execute("SELECT * FROM works WHERE owner_id=? AND visibility='public' ORDER BY created", (u["id"],)).fetchall()
    facts = ["Shares: " + work_line(w) for w in works[:30]]
    for p in con.execute("SELECT p.body, w.title FROM posts p JOIN works w ON w.id=p.work_id WHERE p.user_id=? "
                         "AND w.owner_id=? AND w.visibility='public' AND p.body<>'' ORDER BY p.id DESC LIMIT 10", (u["id"], u["id"])):
        facts.append(f"The owner wrote about {p['title'] or 'Untitled'}: {p['body'][:300]}")
    result = extract.collection_story(facts) if works else {"note": extract.collection_story([])["note"]}
    if result.get("story"):
        con.execute("UPDATE users SET story=?, story_at=CURRENT_TIMESTAMP WHERE id=?", (result["story"], u["id"]))
        con.commit()
        flash("Here's the story of your collection. Only you can see it until you press \"Show on my page\".")
    else:
        flash(result["note"])
    return redirect(url_for("collection") + "#story")


@server.post("/artists/<int:artist_id>/summary")
@login_required
def artist_summary(artist_id):
    """A summary of an artist from the works members shared. Any member can ask for one while the
    artist hasn't joined; once they have, only the artist can."""
    con, u = get_db(), current_user()
    a = con.execute("SELECT * FROM artists WHERE id=?", (artist_id,)).fetchone()
    if not a or (a["user_id"] and a["user_id"] != u["id"]):
        abort(404)
    works = artist_works(con, a["name"], 30)
    facts = [a["location"] and "Based in " + a["location"], a["bio"], a["audience"] and "Hopes to reach: " + a["audience"]]
    facts += ["Work: " + work_line(w) for w in works]
    result = extract.summarize(f"the artist {a['name']}" + ("" if a["user_id"] else ", from works members shared"), facts)
    if result.get("summary"):
        con.execute("UPDATE artists SET summary=?, summary_at=CURRENT_TIMESTAMP WHERE id=?", (result["summary"], artist_id))
        con.commit()
    else:
        flash(result["note"])
    return redirect(url_for("artist", artist_id=artist_id))


def work_summary(w) -> str:
    """The short text under a work in an export: the reading from "About this work" if the owner
    made one, else the owner's own description."""
    try:
        about = json.loads(w["about"] or "{}")
    except (ValueError, TypeError):
        about = {}
    return (about.get("reading") or w["description"] or "").strip()


@server.route("/inventory/export", methods=["GET", "POST"])
@login_required
def export():
    """Pick works and make a PDF (or a spreadsheet) of them, laid out the way you like."""
    u, con = current_user(), get_db()
    rows = con.execute("SELECT * FROM works WHERE owner_id=?", (u["id"],)).fetchall()
    # the order on screen: My collection's when you come from there, otherwise your Inventory's
    works = arranged(rows) if request.args.get("shared") else [w for _, ws in inventory_groups(rows, inventory_look(u)) for w in ws]
    if request.method == "GET":
        pre = {int(x) for x in request.args.getlist("work") if x.isdigit()}
        if request.args.get("shared"):          # from My collection: the shared pieces start ticked
            pre = {w["id"] for w in works if w["visibility"] == "public"}
        return render_template("export.html", works=works, LAYOUTS=export_mod.LAYOUTS, PAPERS=export_mod.PAPERS, pre=pre,
                               FIELDS=export_mod.FIELDS, DEFAULT_FIELDS=export_mod.DEFAULT_FIELDS,
                               today=datetime.date.today().strftime("%B %Y"), csv=bool(request.args.get("csv")))
    f = request.form
    chosen = list(dict.fromkeys(int(x) for x in f.getlist("work") if x.isdigit()))
    mine = {w["id"]: w for w in works}
    picked = [mine[i] for i in chosen if i in mine]      # the file keeps the order the picker showed
    if not picked:
        flash("Pick at least one work.")
        return redirect(url_for("export"))
    opts = {"fields": [x for x in f.getlist("field") if x in export_mod.FIELDS] or export_mod.DEFAULT_FIELDS,
            "layout": f.get("layout"), "paper": f.get("paper"), "summary": bool(f.get("summary")),
            "cover": bool(f.get("cover")), "cover_title": f.get("cover_title", "").strip()[:120],
            "cover_subtitle": f.get("cover_subtitle", "").strip()[:200]}
    items = []
    for w in picked:
        facts = {k: v["value"] for k, v in work_facts(w).items()}
        photo = w["photo_file"] and db.UPLOADS / w["photo_file"]
        items.append({"facts": facts, "photo": photo if photo and photo.exists() else None, "summary": work_summary(w),
                      "intro": f"A work by {facts['artist'] or 'an artist not named yet'}, from {display_name(u).rstrip('.')}'s collection.",
                      "foot_left": f"Made · {long_date(datetime.date.today().isoformat())}", "foot_right": record_number(w)})
    name = re.sub(r"[^A-Za-z0-9]+", "-", opts["cover_title"] or "my-collection").strip("-").lower() or "my-collection"
    if f.get("format") == "csv":
        return send_file(io.BytesIO(export_mod.build_csv(items, opts)), mimetype="text/csv",
                         as_attachment=True, download_name=name + ".csv")
    return send_file(io.BytesIO(export_mod.build_pdf(items, opts)), mimetype="application/pdf",
                     as_attachment=True, download_name=name + ".pdf")


@server.get("/members/<int:member_id>")
def member(member_id):
    """A member's page: who they are and the works they share, laid out their way."""
    con = get_db()
    m = con.execute("SELECT * FROM users WHERE id=? AND anonymous=0", (member_id,)).fetchone()
    if not m:
        abort(404)
    works = arranged(con.execute("SELECT * FROM works WHERE owner_id=? AND visibility='public'", (member_id,)).fetchall())
    posts = con.execute("SELECT COUNT(*) FROM posts WHERE user_id=?", (member_id,)).fetchone()[0]
    summary = m["summary"] if m["summary_public"] else ""
    story = m["story"] if m["story_public"] else ""
    me = current_user()
    followed, followers = follow_state("member", member_id)
    return render_template("member.html", m=m, works=works, look=collection_look(m), posts=posts, summary=summary, story=story,
                           mine=bool(me and me["id"] == m["id"]), followed=followed, followers=followers)


def own_work(work_id):
    w = get_db().execute("SELECT * FROM works WHERE id=? AND owner_id=?", (work_id, current_user()["id"])).fetchone()
    if not w:
        abort(404)
    return w


@server.route("/inventory/new", methods=["GET", "POST"])
@login_required
def work_new():
    """The quick way in: a few boxes and one comment box. The AI reads the comment, code keeps only
    what's really in it, and the owner checks everything on the review screen before sharing."""
    if request.method == "POST":
        f = request.form
        try:
            photo = save_upload(request.files["photo"]) if request.files.get("photo") and request.files["photo"].filename else None
            papers, doc_text, doc_img = (save_paperwork(request.files["paperwork"]) if request.files.get("paperwork")
                                         and request.files["paperwork"].filename else (None, "", ""))
        except PhotoError as e:
            flash(str(e))
            return render_template("work_new.html", form=f), 400
        comments = f.get("comments", "").strip()[:2000]
        values = {n: "" for n in FACT_FIELDS}
        values.update({"title": f.get("title", "").strip()[:200], "artist": f.get("artist", "").strip()[:200],
                       "year": f.get("year", "").strip()[:20]})
        typed = {n: v for n, v in values.items() if v}
        # the document first: facts copied word for word from the owner's certificate or receipt
        doc = extract.read_document(doc_text, doc_img) if papers else {"facts": {}}
        if papers and papers.endswith(".pdf") and not doc_text:
            flash("LawHa couldn't find any words in that PDF (it may be a scanned picture). "
                  "It's saved; to have it read, add a photo of it instead.")
        from_doc, differs = [], []
        for name, val in doc["facts"].items():
            if name not in values:
                continue
            if values[name]:
                if extract._doc_norm(values[name]) != extract._doc_norm(val):
                    differs.append(f"{FIELD_LABELS[name].lower()}: \"{val}\"")
                continue
            values[name] = val
            from_doc.append(name)
        if differs:
            flash("Your document says " + "; ".join(differs) + ". LawHa kept what you typed. Check it below.")
        raw = (db.UPLOADS / photo).read_bytes() if photo else b""
        read = extract.read_work(comments, small_data_url(raw) if raw else "",
                                 known={n: v for n, v in values.items() if v})
        filled = []
        for name, val in read["facts"].items():
            if name in values and (not values[name] or name in from_doc):
                values[name] = val             # the owner's own words win over the document's
                filled.append(name)
                if name in from_doc:
                    from_doc.remove(name)
        guesses = {n: g for n, g in read["guesses"].items() if n in values and not values[n]}
        sources = {n: ("paperwork" if n in from_doc else "memory" if values[n] else "estimate" if n in guesses else "unknown")
                   for n in FACT_FIELDS}
        original, style, problems = None, f.get("photo_style", "frame"), []
        style = style if style in PHOTO_STYLES else "frame"
        if photo:                              # a clean "scan" of the artwork; the original is kept
            shown, problems = styled_photo(photo, style, read["crop"])
            if shown != photo:
                photo, original = shown, photo
        con = get_db()
        cols = [COLUMN[n] for n in FACT_FIELDS]
        cur = con.execute(f"INSERT INTO works (owner_id, {', '.join(cols)}, sources, guesses, notes, visibility, photo_file,"
                          f" photo_scan, photo_original, photo_style, photo_check, paperwork_file)"
                          f" VALUES (?{', ?' * len(cols)}, ?, ?, ?, 'private', ?, ?, ?, ?, ?, ?)",
                          [current_user()["id"]] + [values[n] for n in FACT_FIELDS]
                          + [json.dumps(sources), json.dumps(guesses), comments, photo, photo, original, style,
                             json.dumps(problems), papers])
        con.commit()
        want = "public" if f.get("visibility") == "public" else "private"
        return redirect(url_for("work_form", work_id=cur.lastrowid, review=1, want=want, filled=",".join(filled),
                                doc=",".join(from_doc) or None))
    return render_template("work_new.html", form={})


@server.route("/inventory/<int:work_id>/edit", methods=["GET", "POST"])
@login_required
def work_form(work_id=None):
    w = own_work(work_id) if work_id else None
    if request.method == "POST":
        f = request.form
        values, sources, guesses = {}, {}, {}
        old_guesses = json.loads(w["guesses"] or "{}") if w else {}
        typed = {n: f.get(n, "").strip()[:200] for n in FACT_FIELDS}
        typed["medium"], typed["edition"] = medium_from(f), edition_from(f)
        for name in FACT_FIELDS:
            src = f.get(f"src_{name}", "unknown")
            src = src if src in FORM_SOURCES else "unknown"
            if src == "unknown" and typed[name] and typed[name] != ((w[COLUMN[name]] if w else "") or ""):
                src = "memory"                # newly typed words are never dropped because a menu wasn't changed
            if src == "estimate":             # still only a guess: kept apart, never shown to others
                if typed[name]:
                    old = old_guesses.get(name) or {}
                    guesses[name] = {"value": typed[name], "why": old.get("why", "AI first guess")}
                    if old.get("from_doc") and old.get("value") == typed[name]:
                        guesses[name]["from_doc"] = True
                    if old.get("source") and old.get("value") == typed[name]:
                        guesses[name]["source"] = old["source"]     # keep the link while it's the same guess
                values[name], sources[name] = "", ("estimate" if typed[name] else "unknown")
                continue
            val = "" if src == "unknown" else typed[name]
            values[name], sources[name] = val, (src if val else "unknown")
        try:
            photo = save_upload(request.files["photo"]) if request.files.get("photo") and request.files["photo"].filename else None
            papers, doc_text, doc_img = (save_paperwork(request.files["paperwork"]) if request.files.get("paperwork")
                                         and request.files["paperwork"].filename else (None, "", ""))
        except PhotoError as e:
            flash(str(e))
            return render_template("work_form.html", w=w, form=f), 400
        doc_found = []
        if papers and w:                      # new paperwork on a saved work: its facts fill the blanks,
            for name, val in extract.read_document(doc_text, doc_img)["facts"].items():   # to be checked first
                if name in values and not values[name]:
                    guesses[name] = {"value": val, "why": "Copied from your document", "from_doc": True}
                    sources[name] = "estimate"
                    doc_found.append(name)
        vis = "public" if f.get("visibility") == "public" else "private"
        con = get_db()
        cols = [COLUMN[n] for n in FACT_FIELDS]
        if w:
            sets = ", ".join(f"{c}=?" for c in cols)
            con.execute(f"UPDATE works SET {sets}, sources=?, guesses=?, notes=?, visibility=? WHERE id=?",
                        [values[n] for n in FACT_FIELDS] + [json.dumps(sources), json.dumps(guesses),
                                                           f.get("notes", "").strip()[:2000], vis, w["id"]])
            if papers:
                if w["paperwork_file"]:
                    (db.UPLOADS / w["paperwork_file"]).unlink(missing_ok=True)
                con.execute("UPDATE works SET paperwork_file=? WHERE id=?", (papers, w["id"]))
            style = f.get("photo_style") if f.get("photo_style") in PHOTO_STYLES else photo_style_of(w)
            view = {} if photo else view_from(f)
            old_view = json.loads(w["photo_adjust"] or "{}")
            refit = view and view.get("shape") == "fit" and typed["size"] != (w["size"] or "")
            files = {"original": w["photo_original"] or w["photo_file"], "scan": w["photo_scan"] or w["photo_file"],
                     "shown": w["photo_file"]}
            problems, changed = None, False
            if photo:                         # a new photo: new scan, no adjustments yet
                files["original"] = photo
                files["scan"], problems = styled_photo(photo, style)
                changed = True
            elif w["photo_file"] and style != w["photo_style"]:   # same photo, new look (or first scan)
                files["scan"], problems = styled_photo(files["original"], style)
                changed = True
            if files["scan"] and (changed or view != old_view or refit):
                files["shown"] = framed(files["scan"], view, typed["size"])
                keep = set(files.values())
                for old in {w["photo_file"], w["photo_scan"], w["photo_original"]} - keep - {None}:
                    (db.UPLOADS / old).unlink(missing_ok=True)
                con.execute("UPDATE works SET photo_file=?, photo_scan=?, photo_original=?, photo_style=?, photo_adjust=? WHERE id=?",
                            (files["shown"], files["scan"], files["original"] if files["original"] != files["shown"] else None,
                             style, json.dumps(view), w["id"]))
            if problems is not None:
                con.execute("UPDATE works SET photo_check=? WHERE id=?", (json.dumps(problems), w["id"]))
                if photo and problems:
                    flash("Your photo is saved, but it could be better: " + " ".join(problems))
            wid = w["id"]
        else:
            cur = con.execute(f"INSERT INTO works (owner_id, {', '.join(cols)}, sources, notes, visibility, photo_file, paperwork_file)"
                              f" VALUES (?{', ?' * len(cols)}, ?, ?, ?, ?, ?)",
                              [current_user()["id"]] + [values[n] for n in FACT_FIELDS]
                              + [json.dumps(sources), f.get("notes", "").strip()[:2000], vis, photo, papers])
            wid = cur.lastrowid
        if vis == "public" and (not w or w["visibility"] != "public"):
            log_activity(f"shared a work: {values['title'] or 'Untitled'}", url_for("artwork", work_id=wid))
        con.commit()
        if doc_found:
            flash("LawHa read your document and filled " + ", ".join(FIELD_LABELS[n].lower() for n in doc_found)
                  + ". Check them below, then save again.")
            return redirect(url_for("work_form", work_id=wid, review=1))
        flash("Saved to your collection.")
        return redirect(url_for("inventory"))
    review = request.args.get("review") == "1"
    filled = [x for x in request.args.get("filled", "").split(",") if x in FIELD_LABELS]
    from_doc = [x for x in request.args.get("doc", "").split(",") if x in FIELD_LABELS]
    want = request.args.get("want") if request.args.get("want") in ("public", "private") else None
    return render_template("work_form.html", w=w, form={}, facts=form_facts(w) if w else None,
                           review=review, filled=filled, from_doc=from_doc, want=want)


@server.post("/inventory/<int:work_id>/about")
@login_required
def work_about(work_id):
    """Asks the AI for an "About this work" write-up. Only the photo and the work's own details are
    sent (never the owner's comment, notes, where they got it, or their name). Owner-only."""
    w = own_work(work_id)
    details = {n: v["value"] for n, v in work_facts(w).items() if v["value"] and n != "acquired"}
    f = w["photo_scan"] or w["photo_file"]
    photo = small_data_url((db.UPLOADS / f).read_bytes()) if f else ""
    posts = [r["body"] for r in get_db().execute("SELECT body FROM posts WHERE work_id=? AND user_id=? AND body<>'' "
                                                   "ORDER BY id DESC LIMIT 5", (w["id"], w["owner_id"]))]
    about = extract.about_work(details, photo, posts=posts)
    if about.get("note"):
        flash(about["note"])
    else:     # a new write-up starts private again, until the owner has read it and chooses to show it
        get_db().execute("UPDATE works SET about=?, about_at=CURRENT_TIMESTAMP, about_public=0 WHERE id=?", (json.dumps(about), w["id"]))
        get_db().commit()
    if request.form.get("next") == "page":
        return redirect(url_for("artwork", work_id=w["id"]) + "#dossier")
    return redirect(url_for("work_form", work_id=w["id"]) + "#about")


@server.post("/inventory/<int:work_id>/about/show")
@login_required
def work_about_show(work_id):
    """The owner shows the mini dossier on the work's page, or hides it again."""
    w = own_work(work_id)
    on = request.form.get("action") == "show" and w["about"] not in (None, "", "{}")
    get_db().execute("UPDATE works SET about_public=? WHERE id=?", (1 if on else 0, w["id"]))
    get_db().commit()
    flash("The dossier is on this work's page for everyone who can see it." if on else "The dossier is only for you again.")
    return redirect(url_for("artwork", work_id=w["id"]) + "#dossier")


@server.post("/inventory/<int:work_id>/delete")
@login_required
def work_delete(work_id):
    w = own_work(work_id)
    con = get_db()
    con.execute("DELETE FROM show_works WHERE work_id=?", (w["id"],))
    for p in con.execute("SELECT photo_file FROM posts WHERE work_id=? AND photo_file IS NOT NULL", (w["id"],)).fetchall():
        (db.UPLOADS / p["photo_file"]).unlink(missing_ok=True)
    con.execute("DELETE FROM posts WHERE work_id=?", (w["id"],))     # the posts about it go too
    con.execute("DELETE FROM works WHERE id=?", (w["id"],))
    for col in ("photo_file", "photo_scan", "photo_original", "paperwork_file"):
        if w[col]:
            (db.UPLOADS / w[col]).unlink(missing_ok=True)
            for copy in db.UPLOADS.glob(Path(w[col]).stem + ".w*.jpg"):
                copy.unlink(missing_ok=True)
    con.commit()
    flash("Deleted, including its photos.")
    return redirect(url_for("inventory"))


# ---------- curation studio: build a show, AI labels, approve, co-host ----------

@server.get("/studio")
@login_required
def studio():
    shows = get_db().execute("SELECT s.*, m.role FROM shows s JOIN show_members m ON m.show_id=s.id "
                             "WHERE m.user_id=? ORDER BY s.created DESC", (current_user()["id"],)).fetchall()
    return render_template("studio.html", shows=shows)


@server.post("/studio/new")
@login_required
def studio_new():
    title = request.form.get("title", "").strip()[:120]
    if not title:
        flash("Please give the show a name.")
        return redirect(url_for("studio"))
    con = get_db()
    cur = con.execute("INSERT INTO shows (owner_id, title, share_token) VALUES (?,?,?)",
                      (current_user()["id"], title, db.new_token()))
    con.execute("INSERT INTO show_members (show_id, user_id, role) VALUES (?,?, 'host')", (cur.lastrowid, current_user()["id"]))
    con.commit()
    return redirect(url_for("studio_show", show_id=cur.lastrowid))


def load_show_for_member(show_id, host_only=False):
    s = get_db().execute("SELECT * FROM shows WHERE id=?", (show_id,)).fetchone()
    role = member_role(show_id, current_user()["id"]) if s else None
    if not s or not role or (host_only and role != "host"):
        abort(404)
    return s, role


def show_rows(show_id):
    return get_db().execute("SELECT w.*, sw.label, sw.model_flags, sw.confirmed, sw.approved, sw.added_by "
                            "FROM show_works sw JOIN works w ON w.id=sw.work_id WHERE sw.show_id=? "
                            "ORDER BY sw.position, sw.rowid", (show_id,)).fetchall()


def show_input(s, rows, with_photos=False):
    return {"title": s["title"], "note": s["note"], "works": [work_dict(r, with_photos) for r in rows]}


def item_flags(text, corpus, model_flags, confirmed):
    flags = find_flags(text or "", corpus) + [f for f in json.loads(model_flags or "[]")]
    seen, out = set(), []
    for f in flags:
        if f["key"] not in seen:
            seen.add(f["key"])
            out.append(dict(f, done=f["key"] in confirmed, removed="removed|" + f["key"] in confirmed))
    return out


def review_state(s, rows):
    """What the publish lock checks, built from the database (never from the page)."""
    show = show_input(s, rows)
    return {
        "show": show,
        "statement": {"text": s["statement"], "approved": bool(s["statement_approved"]),
                      "confirmed": json.loads(s["statement_confirmed"] or "[]")},
        "works": [{"id": str(r["id"]), "label": r["label"], "approved": bool(r["approved"]),
                   "confirmed": json.loads(r["confirmed"] or "[]"),
                   "model_flag_keys": [f["key"] for f in json.loads(r["model_flags"] or "[]")]} for r in rows],
    }


@server.get("/studio/<int:show_id>")
@login_required
def studio_show(show_id):
    s, role = load_show_for_member(show_id)
    rows = show_rows(show_id)
    show = show_input(s, rows)
    items = []
    for r in rows:
        conf = json.loads(r["confirmed"] or "[]")
        items.append({"w": r, "line": facts_line({"facts": work_facts(r)}), "img": work_img(r),
                      "flags": item_flags(r["label"], input_corpus(show, str(r["id"])), r["model_flags"], conf)})
    st_flags = item_flags(s["statement"], input_corpus(show), "[]", json.loads(s["statement_confirmed"] or "[]"))
    in_show = {r["id"] for r in rows}
    mine = [w for w in get_db().execute("SELECT * FROM works WHERE owner_id=? ORDER BY created DESC",
                                        (current_user()["id"],)).fetchall() if w["id"] not in in_show]
    members = get_db().execute("SELECT u.*, m.role AS member_role FROM show_members m JOIN users u ON u.id=m.user_id "
                               "WHERE m.show_id=? ORDER BY m.role DESC", (show_id,)).fetchall()
    blockers = ready_to_publish(review_state(s, rows)) if rows else ["Add at least one work."]
    names = {f"Work {r['id']}": f"“{r['title'] or 'Untitled'}”" for r in rows}
    blockers = [re.sub(r"Work \d+", lambda m: names.get(m.group(0), m.group(0)), b).replace("Show statement", "The introduction")
                for b in blockers]
    return render_template("studio_show.html", s=s, role=role, items=items, st_flags=st_flags, mine=mine,
                           members=members, blockers=blockers)


@server.post("/studio/<int:show_id>/details")
@login_required
def studio_details(show_id):
    s, _ = load_show_for_member(show_id, host_only=True)
    f = request.form
    get_db().execute("UPDATE shows SET title=?, subtitle=?, note=?, venue=?, start_date=?, end_date=? WHERE id=?",
                     (f.get("title", "").strip()[:120] or s["title"], f.get("subtitle", "").strip()[:160],
                      f.get("note", "").strip()[:1500], f.get("venue", "").strip()[:120],
                      f.get("start_date", "")[:10], f.get("end_date", "")[:10], s["id"]))
    get_db().commit()
    flash("Saved.")
    return redirect(url_for("studio_show", show_id=show_id))


@server.post("/studio/<int:show_id>/add")
@login_required
def studio_add(show_id):
    s, _ = load_show_for_member(show_id)
    w = own_work(request.form.get("work_id", type=int))    # members add their own works only
    con = get_db()
    n = con.execute("SELECT COUNT(*) FROM show_works WHERE show_id=?", (show_id,)).fetchone()[0]
    con.execute("INSERT OR IGNORE INTO show_works (show_id, work_id, added_by, position) VALUES (?,?,?,?)",
                (show_id, w["id"], current_user()["id"], n))
    unpublish(s)
    con.commit()
    return redirect(url_for("studio_show", show_id=show_id))


@server.post("/studio/<int:show_id>/remove/<int:work_id>")
@login_required
def studio_remove(show_id, work_id):
    s, role = load_show_for_member(show_id)
    row = get_db().execute("SELECT * FROM show_works WHERE show_id=? AND work_id=?", (show_id, work_id)).fetchone()
    if not row or (role != "host" and row["added_by"] != current_user()["id"]):
        abort(404)
    get_db().execute("DELETE FROM show_works WHERE show_id=? AND work_id=?", (show_id, work_id))
    get_db().commit()
    return redirect(url_for("studio_show", show_id=show_id))


def unpublish(s):
    """Any change to what's in a show takes it back to draft until it's approved again."""
    if s["visibility"] != "draft":
        get_db().execute("UPDATE shows SET visibility='draft' WHERE id=?", (s["id"],))
        flash("The show is back to draft until everything is approved again.")


@server.post("/studio/<int:show_id>/write")
@login_required
def studio_write(show_id):
    s, _ = load_show_for_member(show_id, host_only=True)
    rows = show_rows(show_id)
    if not rows:
        flash("Add at least one work first.")
        return redirect(url_for("studio_show", show_id=show_id))
    try:
        show = show_input(s, rows, with_photos=True)
        res = call_model(show, request.form.get("tier", "cheap"))
        data = check(res["data"], show)
    except Exception as e:   # show the real reason instead of a blank page
        flash(f"The labels couldn't be written: {e}")
        return redirect(url_for("studio_show", show_id=show_id))
    con = get_db()
    for wd in data["works"]:
        model_flags = [f for f in wd["flags"] if f["key"].startswith(("model:", "paperwork:"))]
        con.execute("UPDATE show_works SET label=?, model_flags=?, confirmed='[]', approved=0 WHERE show_id=? AND work_id=?",
                    (wd["label"], json.dumps(model_flags), show_id, int(wd["id"])))
    con.execute("UPDATE shows SET statement=?, statement_confirmed='[]', statement_approved=0, visibility='draft' WHERE id=?",
                (data["statement"]["text"], show_id))
    con.commit()
    flash("Labels written. Read each one, deal with anything marked in red, then approve it.")
    return redirect(url_for("studio_show", show_id=show_id))


def _remove_sentence(text, snippet):
    parts = re.findall(r"[^.!?]+[.!?]*\s*", text or "") or [text or ""]
    return "".join(p for p in parts if snippet.lower() not in p.lower()).strip()


@server.post("/studio/<int:show_id>/item")
@login_required
def studio_item(show_id):
    """Edit, remove-a-flag, keep-a-flag or approve one label (or the introduction, work_id=0). Host only."""
    s, _ = load_show_for_member(show_id, host_only=True)
    f = request.form
    work_id, action = f.get("work_id", type=int), f.get("action", "")
    con = get_db()
    rows = show_rows(show_id)
    show = show_input(s, rows)
    if work_id:
        r = next((x for x in rows if x["id"] == work_id), None)
        if not r:
            abort(404)
        text, confirmed, corpus, mflags = r["label"], json.loads(r["confirmed"] or "[]"), input_corpus(show, str(work_id)), r["model_flags"]
    else:
        text, confirmed, corpus, mflags = s["statement"], json.loads(s["statement_confirmed"] or "[]"), input_corpus(show), "[]"
    approved = None
    key = f.get("key", "")
    if action == "save":
        text, approved = f.get("text", "").strip()[:3000], False
    elif action == "remove" and ":" in key:
        kind, snippet = key.split(":", 1)
        if kind in ("model", "paperwork"):
            confirmed += [key, "removed|" + key]       # the host says they've taken it out by editing
        else:
            text = _remove_sentence(text, snippet)
        approved = False
    elif action == "keep" and key:
        confirmed.append(key)
    elif action in ("approve", "unapprove"):
        open_flags = [x for x in item_flags(text, corpus, mflags, confirmed) if not x["done"]]
        if action == "approve" and open_flags:
            flash("Deal with everything marked in red first.")
            return redirect(url_for("studio_show", show_id=show_id) + f"#w{work_id}")
        approved = action == "approve"
    if work_id:
        con.execute("UPDATE show_works SET label=?, confirmed=?, approved=COALESCE(?, approved) WHERE show_id=? AND work_id=?",
                    (text, json.dumps(sorted(set(confirmed))), approved, show_id, work_id))
    else:
        con.execute("UPDATE shows SET statement=?, statement_confirmed=?, statement_approved=COALESCE(?, statement_approved) WHERE id=?",
                    (text, json.dumps(sorted(set(confirmed))), approved, show_id))
    if approved is False:
        unpublish(s)
    con.commit()
    return redirect(url_for("studio_show", show_id=show_id) + f"#w{work_id}")


@server.post("/studio/<int:show_id>/visibility")
@login_required
def studio_visibility(show_id):
    s, _ = load_show_for_member(show_id, host_only=True)
    vis = request.form.get("visibility")
    if vis not in ("draft", "link", "public"):
        abort(400)
    if vis != "draft":
        rows = show_rows(show_id)
        blockers = ready_to_publish(review_state(s, rows)) if rows else ["Add at least one work."]
        if blockers:
            flash("Not ready yet: " + " ".join(blockers))
            return redirect(url_for("studio_show", show_id=show_id))
    con = get_db()
    con.execute("UPDATE shows SET visibility=? WHERE id=?", (vis, show_id))
    if vis == "public" and s["visibility"] != "public":
        log_activity(f"opened a show: {s['title']}", url_for("show_public", show_id=show_id))
    con.commit()
    flash({"draft": "The show is a draft again: only members can see it.",
           "link": "Anyone with the link can now see the show.",
           "public": "The show is now in Viewing for everyone."}[vis])
    return redirect(url_for("studio_show", show_id=show_id))


@server.post("/studio/<int:show_id>/new-link")
@login_required
def studio_new_link(show_id):
    load_show_for_member(show_id, host_only=True)
    get_db().execute("UPDATE shows SET share_token=? WHERE id=?", (db.new_token(), show_id))
    get_db().commit()
    flash("New link made. The old link no longer works.")
    return redirect(url_for("studio_show", show_id=show_id))


@server.post("/studio/<int:show_id>/delete")
@login_required
def studio_delete(show_id):
    load_show_for_member(show_id, host_only=True)
    con = get_db()
    for t in ("show_works", "show_members"):
        con.execute(f"DELETE FROM {t} WHERE show_id=?", (show_id,))
    con.execute("UPDATE collab_requests SET show_id=NULL WHERE show_id=?", (show_id,))
    con.execute("DELETE FROM shows WHERE id=?", (show_id,))
    con.commit()
    flash("Show deleted. Your works are still in your collection.")
    return redirect(url_for("studio"))



# ---------- the Feed: posts, shared works, shows and artists, picked for you ----------

POST_MAX = 2000


def who(row, prefix=""):
    """A member's public name on the Feed (private members stay unnamed)."""
    return "A private member" if row[prefix + "anonymous"] else (row[prefix + "name"] or "Someone")


def feed_entries(u):
    """Everything public on LawHa, newest first: members' posts, works they chose to share, shows that
    are open to everyone, and artists. For a signed-in member, things that share words with what
    they're into get a plain "why you're seeing this", and come a little higher."""
    con = get_db()
    me_text = matching.member_text(con, u) if u else ""
    out = []
    for p in con.execute("SELECT p.*, u.name, u.anonymous, u.role, w.id AS wid, w.title AS wtitle, w.artist_name AS wartist,"
                         " w.visibility AS wvis, w.photo_file AS wphoto, w.image_url AS wimage FROM posts p"
                         " JOIN users u ON u.id=p.user_id LEFT JOIN works w ON w.id=p.work_id ORDER BY p.id DESC LIMIT 60"):
        work = None
        if p["wid"] and p["wvis"] == "public":          # a work that's been made private again drops out
            work = {"id": p["wid"], "title": p["wtitle"] or "Untitled", "artist": p["wartist"],
                    "img": p["wimage"] or (url_for("media", work_id=p["wid"], kind="photo", w=1600) if p["wphoto"] else "")}
        if p["wid"] and not work:
            continue                            # a post about a work that's private again
        out.append({"kind": "post", "id": p["id"], "when": p["created"], "author": who(p), "author_id": p["user_id"],
                    "role": p["role"], "anonymous": p["anonymous"], "body": p["body"], "work": work,
                    "img": url_for("post_media", post_id=p["id"], w=1600) if p["photo_file"] else "",
                    "label": POST_KINDS.get(p["kind"] or "", "") if p["kind"] else "",
                    "mine": bool(u and u["id"] == p["user_id"]), "text": p["body"] + " " + (p["wtitle"] or "")})
    posted = {e["work"]["id"] for e in out if e["work"]}       # a work already in a post isn't shown twice
    for w in con.execute("SELECT w.*, u.name, u.anonymous, u.role FROM works w LEFT JOIN users u ON u.id=w.owner_id "
                         "WHERE w.visibility='public' AND w.source='' ORDER BY w.created DESC LIMIT 60"):
        if w["id"] in posted:
            continue
        out.append({"kind": "work", "id": w["id"], "when": w["created"], "w": w,
                    "author": who(w) if w["owner_id"] else "", "author_id": w["owner_id"], "role": w["role"],
                    "anonymous": w["anonymous"], "line": facts_line({"facts": work_facts(w)}),
                    "text": " ".join(x or "" for x in (w["title"], w["artist_name"], w["medium"], w["description"]))})
    for w in museum_picks(con):
        out.append({"kind": "work", "id": w["id"], "when": "", "w": w, "museum": True, "author": "", "author_id": None,
                    "role": "", "anonymous": 0, "line": facts_line({"facts": work_facts(w)}),
                    "text": " ".join(x or "" for x in (w["title"], w["artist_name"], w["medium"]))})
    for s in public_shows(20):
        out.append({"kind": "show", "id": s["id"], "when": s["created"], "s": s,
                    "text": " ".join(x or "" for x in (s["title"], s["subtitle"], s["statement"]))})
    for x in sorted(artist_list(con), key=lambda x: -x["a"]["id"])[:20]:
        a = x["a"]
        out.append({"kind": "artist", "id": a["id"], "when": "", "a": a, "img": x["img"], "pic": x["pic"],
                    "text": " ".join(x or "" for x in (a["name"], a["bio"], a["location"], a["audience"], a["summary"]))})
    fol = following(u["id"]) if u else {"member": set(), "artist": set(), "artist_names": set()}
    for e in out:
        e["why"], e["followed"] = "", False
        if e.get("author_id") in fol["member"] and not e.get("anonymous"):
            e["followed"], e["why"] = True, f"You follow {e['author']}."
        elif e["kind"] == "work" and (e["w"]["artist_name"] or "").strip().lower() in fol["artist_names"]:
            e["followed"], e["why"] = True, f"You follow {e['w']['artist_name'].strip()}."
        elif e["kind"] == "post" and e["work"] and (e["work"]["artist"] or "").strip().lower() in fol["artist_names"]:
            e["followed"], e["why"] = True, f"You follow {e['work']['artist'].strip()}."
        elif e["kind"] == "artist" and e["id"] in fol["artist"]:
            e["followed"], e["why"] = True, "You follow this artist."
        if not e["why"] and me_text and not (e["kind"] == "post" and e["mine"]):
            common = matching.shared(me_text, e["text"])[:3]
            if common:
                e["why"] = f"You both mention {matching.and_list(common)}."
    # works from museums' open collections are mixed in a few at a time, after members' things,
    # unless you follow the artist
    museum = [e for e in out if e.get("museum") and not e["followed"]]
    dated = sorted([e for e in out if e["kind"] != "artist" and e not in museum], key=lambda e: e["when"] or "", reverse=True)
    # newest from people and artists you follow first (up to ten), then up to six that fit what
    # you're into, then everything by date
    followed_first = [e for e in dated if e["followed"]][:10]
    fits = [e for e in dated if e["why"] and not e["followed"]][:6]
    dated = followed_first + fits + [e for e in dated if e not in followed_first and e not in fits]
    artists = sorted([e for e in out if e["kind"] == "artist"], key=lambda e: (e["a"]["source"] == "museum", not e["why"]))
    mixed = []                                  # an interesting artist after every few cards,
    for i, e in enumerate(dated):               # and a museum work every few cards
        mixed.append(e)
        if i % 4 == 3 and artists:
            mixed.append(artists.pop(0))
        if i % 3 == 1 and museum:
            mixed.append(museum.pop(0))
    return mixed + museum + artists[:2]


def museum_picks(con, n=8):
    """A handful of works from museums' open collections for the Feed, a different handful each day."""
    rows = con.execute("SELECT * FROM works WHERE visibility='public' AND source<>''").fetchall()
    day = datetime.date.today().toordinal()
    return sorted(rows, key=lambda w: (w["id"] * 2654435761 + day * 40503) % 1000003)[:n]


_public_art = {"started": False}


@server.before_request
def start_public_art():
    """With LAWHA_PUBLIC_ART=1, brings in public-domain works from museums' open collections once,
    in the background, after the server starts (anything already in is skipped)."""
    if _public_art["started"] or os.environ.get("LAWHA_PUBLIC_ART") != "1" or os.environ.get("MOCK") == "1":
        return
    _public_art["started"] = True

    def run():
        con = db.connect(DB_FILE)
        try:
            db.init(con)
            public_art.import_works(con, db.UPLOADS)
        except Exception:
            pass
        finally:
            con.close()
    threading.Thread(target=run, daemon=True).start()


@server.get("/feed")
def feed():
    u = current_user()
    picks, when = (matching.load(get_db(), u["id"]) if u else (None, None))
    mine = get_db().execute("SELECT id, title FROM works WHERE owner_id=? AND visibility='public' ORDER BY created DESC",
                            (u["id"],)).fetchall() if u else []
    return render_template("feed.html", entries=feed_entries(u), picks=picks, when=when, my_public=mine,
                           KINDS=matching.KINDS, POST_MAX=POST_MAX)


POST_KINDS = {"": "A post", "angle": "Another angle", "setting": "Where it lives", "making": "The artist at work",
              "artist": "The artist", "writing": "Something I wrote", "detail": "A close-up"}


def back_to(default):
    nxt = request.form.get("next", "")
    return nxt if nxt.startswith("/") and not nxt.startswith("//") else default


@server.post("/feed/post")
@login_required
def feed_post():
    u, f = current_user(), request.form
    body = f.get("body", "").strip()[:POST_MAX]
    work_id = f.get("work_id", type=int)
    kind = f.get("kind", "") if f.get("kind", "") in POST_KINDS else ""
    if work_id and not get_db().execute("SELECT 1 FROM works WHERE id=? AND owner_id=? AND visibility='public'",
                                        (work_id, u["id"])).fetchone():
        work_id = None                          # only your own works that you've shared with everyone
    photo = request.files.get("photo")
    if not body and not (photo and photo.filename):
        flash("Write a few words or add a photo first.")
        return redirect(back_to(url_for("feed")))
    photo_file = None
    if photo and photo.filename:
        try:
            photo_file = save_upload(photo)
        except Exception:
            flash("That photo couldn't be read. Please try a JPG or PNG.")
            return redirect(back_to(url_for("feed")))
    get_db().execute("INSERT INTO posts (user_id, body, work_id, kind, photo_file) VALUES (?,?,?,?,?)",
                     (u["id"], body, work_id, kind if work_id else "", photo_file))
    get_db().commit()
    flash("Posted. It's on the Feed." + (" Your name is private, so it shows as \"A private member\"." if u["anonymous"] else ""))
    return redirect(back_to(url_for("feed")))


def can_see_post(p):
    """Posts are public, except one about a work that's been made private again (then only its author)."""
    u = current_user()
    if u and u["id"] == p["user_id"]:
        return True
    if not p["work_id"]:
        return True
    w = get_db().execute("SELECT visibility FROM works WHERE id=?", (p["work_id"],)).fetchone()
    return bool(w and w["visibility"] == "public")


@server.get("/media/post/<int:post_id>")
def post_media(post_id):
    p = get_db().execute("SELECT * FROM posts WHERE id=?", (post_id,)).fetchone()
    if not p or not p["photo_file"] or not can_see_post(p):
        abort(404)
    side = request.args.get("w", type=int)
    path = display_copy(p["photo_file"], side) if side in DISPLAY_SIDES else db.UPLOADS / p["photo_file"]
    resp = send_file(path, mimetype="image/jpeg")
    resp.headers["Cache-Control"] = "private, max-age=3600"
    return resp


def work_posts(work_id):
    con = get_db()
    return [dict(p, author=who(p), img=url_for("post_media", post_id=p["id"], w=1600) if p["photo_file"] else "",
                 full=url_for("post_media", post_id=p["id"]) if p["photo_file"] else "")
            for p in con.execute("SELECT p.*, u.name, u.anonymous, u.role FROM posts p JOIN users u ON u.id=p.user_id "
                                 "WHERE p.work_id=? ORDER BY p.id DESC", (work_id,)).fetchall()]


@server.post("/feed/post/<int:post_id>/delete")
@login_required
def feed_post_delete(post_id):
    con = get_db()
    if not con.execute("SELECT 1 FROM posts WHERE id=? AND user_id=?", (post_id, current_user()["id"])).fetchone():
        abort(404)
    p = con.execute("SELECT photo_file FROM posts WHERE id=?", (post_id,)).fetchone()
    con.execute("DELETE FROM posts WHERE id=?", (post_id,))
    con.commit()
    if p["photo_file"]:
        (db.UPLOADS / p["photo_file"]).unlink(missing_ok=True)
    flash("Post deleted.")
    return redirect(back_to(url_for("feed")))


# ---------- Social: messages and collaboration ----------

def can_message(uid, other_id):
    """You can message any member who shows their name, and reply to anyone who wrote to you."""
    con = get_db()
    other = con.execute("SELECT * FROM users WHERE id=? AND id<>?", (other_id, uid)).fetchone()
    if not other:
        return None
    if other["anonymous"] and not con.execute("SELECT 1 FROM messages WHERE from_user=? AND to_user=?",
                                              (other_id, uid)).fetchone():
        return None
    return other


@server.get("/people/search")
@login_required
def people_search():
    """Name bar for Social: matching members as you type. Private members are never listed."""
    q = request.args.get("q", "").strip()[:40]
    if not q:
        return jsonify([])
    like = "%" + q.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_") + "%"
    rows = get_db().execute(
        "SELECT id, name, role, location FROM users WHERE id<>? AND anonymous=0 AND name LIKE ? ESCAPE '\\' "
        "ORDER BY CASE WHEN name LIKE ? ESCAPE '\\' THEN 0 ELSE 1 END, name LIMIT 8",
        (current_user()["id"], like, like[1:])).fetchall()
    return jsonify([{"id": r["id"], "name": r["name"], "about": " · ".join(x for x in (ROLES.get(r["role"], ""), r["location"] or "") if x)}
                    for r in rows])


def _like(q):
    return "%" + q.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_") + "%"


def social_search_results(q, uid, limit=8):
    """Search across LawHa for Social: people (never private ones, never you), artists with a page,
    shared works, and matching words (materials, series) to search by. Private works are never searched."""
    con, like = get_db(), _like(q)
    people = con.execute(
        "SELECT id, name, role, location FROM users WHERE id<>? AND anonymous=0 AND "
        "(name LIKE ? ESCAPE '\\' OR location LIKE ? ESCAPE '\\' OR bio LIKE ? ESCAPE '\\') ORDER BY name LIMIT ?",
        (uid, like, like, like, limit)).fetchall()
    shown = {p["id"] for p in people}
    artists = [x["a"] for x in artist_list(con, q) if x["a"]["user_id"] not in shown][:limit]   # no double for artists who joined
    works = con.execute(
        "SELECT * FROM works WHERE visibility='public' AND (title LIKE ? ESCAPE '\\' OR artist_name LIKE ? ESCAPE '\\' "
        "OR medium LIKE ? ESCAPE '\\' OR series LIKE ? ESCAPE '\\') ORDER BY created DESC LIMIT ?",
        (like, like, like, like, limit)).fetchall()
    terms = sorted({r[0].strip() for r in con.execute(
        "SELECT medium FROM works WHERE visibility='public' AND medium LIKE ? ESCAPE '\\' UNION "
        "SELECT series FROM works WHERE visibility='public' AND series LIKE ? ESCAPE '\\'", (like, like)) if r[0] and r[0].strip()},
        key=str.lower)[:4]
    return people, artists, works, terms


@server.get("/social/search/suggest")
@login_required
def social_search_suggest():
    q = request.args.get("q", "").strip()[:40]
    if not q:
        return jsonify([])
    people, artists, works, terms = social_search_results(q, current_user()["id"], 5)
    out = [{"kind": "Search", "label": f"Search for \u201c{q}\u201d", "url": url_for("social_search", q=q)}]
    out += [{"kind": "Person", "label": p["name"], "about": " · ".join(x for x in (ROLES.get(p["role"], ""), p["location"] or "") if x),
             "url": url_for("member", member_id=p["id"])} for p in people]
    out += [{"kind": "Artist", "label": a["name"], "about": "Artist" + ("" if a["user_id"] else " · not on LawHa yet"),
             "url": url_for("artist", artist_id=a["id"])} for a in artists]
    out += [{"kind": "Word", "label": t, "about": "Works in this", "url": url_for("social_search", q=t)} for t in terms]
    out += [{"kind": "Work", "label": w["title"] or "Untitled", "about": w["artist_name"] or "Artist unknown",
             "img": work_img(w, size=800), "url": url_for("artwork", work_id=w["id"])} for w in works]
    return jsonify(out)


@server.get("/social/search")
@login_required
def social_search():
    q = request.args.get("q", "").strip()[:40]
    people, artists, works, terms = social_search_results(q, current_user()["id"], 30) if q else ([], [], [], [])
    return render_template("social_search.html", q=q, people=people, artists=artists, works=works, terms=terms)


# ---------- following: members and artist pages ----------

def follow_target(kind, target_id):
    """The member or artist page that can be followed, or None. Private (anonymous) members can't be."""
    con = get_db()
    if kind == "member":
        return con.execute("SELECT * FROM users WHERE id=? AND anonymous=0", (target_id,)).fetchone()
    if kind == "artist":
        return con.execute("SELECT * FROM artists WHERE id=?", (target_id,)).fetchone()
    return None


def follow_state(kind, target_id):
    """(do I follow it, how many followers) for a member or artist page."""
    con, u = get_db(), current_user()
    n = con.execute("SELECT COUNT(*) FROM follows WHERE kind=? AND target_id=?", (kind, target_id)).fetchone()[0]
    mine = bool(u and con.execute("SELECT 1 FROM follows WHERE follower_id=? AND kind=? AND target_id=?",
                                  (u["id"], kind, target_id)).fetchone())
    return mine, n


def following(uid):
    """Who a member follows: {"member": {ids}, "artist": {ids}, "artist_names": {lowercase names}}."""
    con = get_db()
    out = {"member": set(), "artist": set(), "artist_names": set()}
    for r in con.execute("SELECT kind, target_id FROM follows WHERE follower_id=?", (uid,)):
        out[r["kind"]].add(r["target_id"])
    if out["artist"]:
        marks = ",".join("?" * len(out["artist"]))
        out["artist_names"] = {r[0].strip().lower() for r in con.execute(
            f"SELECT name FROM artists WHERE id IN ({marks})", tuple(out["artist"]))}
    return out


@server.post("/follow")
@login_required
def follow():
    u, f = current_user(), request.form
    kind, target_id = f.get("kind", ""), f.get("id", type=int)
    t = follow_target(kind, target_id) if target_id else None
    if not t or (kind == "member" and t["id"] == u["id"]):
        abort(404)
    con = get_db()
    if f.get("action") == "unfollow":
        con.execute("DELETE FROM follows WHERE follower_id=? AND kind=? AND target_id=?", (u["id"], kind, target_id))
    else:
        con.execute("INSERT OR IGNORE INTO follows (follower_id, kind, target_id) VALUES (?,?,?)", (u["id"], kind, target_id))
    con.commit()
    default = url_for("member", member_id=target_id) if kind == "member" else url_for("artist", artist_id=target_id)
    return redirect(back_to(default))


@server.get("/social/following")
@login_required
def social_following():
    con, uid = get_db(), current_user()["id"]
    people = con.execute("SELECT u.* FROM follows f JOIN users u ON u.id=f.target_id WHERE f.follower_id=? "
                         "AND f.kind='member' AND u.anonymous=0 ORDER BY f.id DESC", (uid,)).fetchall()
    artists = con.execute("SELECT a.* FROM follows f JOIN artists a ON a.id=f.target_id WHERE f.follower_id=? "
                          "AND f.kind='artist' ORDER BY f.id DESC", (uid,)).fetchall()
    followers = con.execute("SELECT COUNT(*) FROM follows WHERE kind='member' AND target_id=?", (uid,)).fetchone()[0]
    return render_template("social_following.html", people=people, artists=artists, followers=followers)


@server.get("/social")
@login_required
def social():
    return redirect(url_for("social_messages"))


@server.get("/social/messages")
@login_required
def social_messages():
    con, uid = get_db(), current_user()["id"]
    talks = con.execute(
        "SELECT CASE WHEN m.from_user=? THEN m.to_user ELSE m.from_user END AS other, MAX(m.id) AS last_id,"
        " SUM(CASE WHEN m.to_user=? AND m.read=0 THEN 1 ELSE 0 END) AS new FROM messages m"
        " WHERE m.from_user=? OR m.to_user=? GROUP BY other ORDER BY last_id DESC", (uid, uid, uid, uid)).fetchall()
    rows = []
    for t in talks:
        o = con.execute("SELECT * FROM users WHERE id=?", (t["other"],)).fetchone()
        last = con.execute("SELECT * FROM messages WHERE id=?", (t["last_id"],)).fetchone()
        rows.append({"u": o, "name": who(o), "last": last, "new": t["new"], "mine": last["from_user"] == uid})
    return render_template("social_messages.html", talks=rows, other=None)


@server.route("/social/messages/<int:other_id>", methods=["GET", "POST"])
@login_required
def social_thread(other_id):
    con, uid = get_db(), current_user()["id"]
    other = can_message(uid, other_id)
    if not other:
        abort(404)
    if request.method == "POST":
        body = request.form.get("body", "").strip()[:POST_MAX]
        if body:
            con.execute("INSERT INTO messages (from_user, to_user, body) VALUES (?,?,?)", (uid, other_id, body))
            con.commit()
        return redirect(url_for("social_thread", other_id=other_id) + "#end")
    con.execute("UPDATE messages SET read=1 WHERE from_user=? AND to_user=?", (other_id, uid))
    con.commit()
    msgs = con.execute("SELECT * FROM messages WHERE (from_user=? AND to_user=?) OR (from_user=? AND to_user=?) ORDER BY id",
                       (uid, other_id, other_id, uid)).fetchall()
    return render_template("social_thread.html", other=other, name=who(other), msgs=msgs)


@server.post("/social/collaborate/suggest")
@login_required
def social_suggest():
    u = current_user()
    me_text = matching.member_text(get_db(), u)
    if not me_text.strip():
        flash("Tell us a little first: say what you're into, or add a work.")
        return redirect(url_for("profile"))
    result = matching.recommend(me_text, matching.people_items(get_db(), u), tier=request.form.get("tier", "cheap"))
    matching.save_people(get_db(), u["id"], result)
    if result.get("note"):
        flash(result["note"])
    return redirect(url_for("circle"))

# ---------- inner circle: collaboration requests and activity ----------

@server.get("/social/collaborate")
@server.get("/circle")
@login_required
def circle():
    con, uid = get_db(), current_user()["id"]
    incoming = con.execute("SELECT r.*, u.name, u.anonymous, u.role, s.title AS show_title FROM collab_requests r "
                           "JOIN users u ON u.id=r.from_user LEFT JOIN shows s ON s.id=r.show_id "
                           "WHERE r.to_user=? ORDER BY r.id DESC", (uid,)).fetchall()
    outgoing = con.execute("SELECT r.*, u.name, u.anonymous, u.role, s.title AS show_title FROM collab_requests r "
                           "JOIN users u ON u.id=r.to_user LEFT JOIN shows s ON s.id=r.show_id "
                           "WHERE r.from_user=? ORDER BY r.id DESC", (uid,)).fetchall()
    people = con.execute("SELECT * FROM users WHERE id<>? AND anonymous=0 ORDER BY name", (uid,)).fetchall()
    my_shows = con.execute("SELECT s.* FROM shows s JOIN show_members m ON m.show_id=s.id WHERE m.user_id=? AND m.role='host'",
                           (uid,)).fetchall()
    feed = con.execute("SELECT a.*, u.name, u.anonymous FROM activity a LEFT JOIN users u ON u.id=a.user_id "
                       "WHERE a.public=1 ORDER BY a.id DESC LIMIT 30").fetchall()
    suggestions, when = matching.load_people(con, uid)
    if suggestions:     # drop anyone who has since made their name private or left
        ok = {p["id"] for p in people}
        suggestions["items"] = [s for s in suggestions["items"] if int(s["id"].split(":")[1]) in ok]
    return render_template("circle.html", incoming=incoming, outgoing=outgoing, people=people, my_shows=my_shows,
                           feed=feed, preselect=next((p for p in people if p["id"] == request.args.get("to", type=int)), None),
                           suggestions=suggestions, when=when,
                           me_text=matching.member_text(con, current_user()))


@server.post("/circle/request")
@login_required
def circle_request():
    con, uid = get_db(), current_user()["id"]
    to = con.execute("SELECT * FROM users WHERE id=? AND id<>? AND anonymous=0", (request.form.get("to", type=int), uid)).fetchone()
    if not to:
        flash("Please choose who to ask.")
        return redirect(url_for("circle"))
    show_id = request.form.get("show_id", type=int)
    if show_id and member_role(show_id, uid) != "host":
        abort(404)
    con.execute("INSERT INTO collab_requests (from_user, to_user, show_id, message) VALUES (?,?,?,?)",
                (uid, to["id"], show_id or None, request.form.get("message", "").strip()[:1000]))
    con.commit()
    flash(f"Request sent to {to['name']}.")
    return redirect(url_for("circle"))


@server.post("/circle/request/<int:req_id>/<answer>")
@login_required
def circle_answer(req_id, answer):
    con, uid = get_db(), current_user()["id"]
    r = con.execute("SELECT * FROM collab_requests WHERE id=? AND to_user=? AND status='pending'", (req_id, uid)).fetchone()
    if not r or answer not in ("accept", "decline"):
        abort(404)
    con.execute("UPDATE collab_requests SET status=? WHERE id=?", ("accepted" if answer == "accept" else "declined", req_id))
    if answer == "accept":
        if r["show_id"]:
            con.execute("INSERT OR IGNORE INTO show_members (show_id, user_id, role) VALUES (?,?, 'cohost')", (r["show_id"], uid))
        log_activity("started a collaboration", "", public=True)
    con.commit()
    flash("Accepted. You can now add your works to that show (Social, Collaborate, Your shows)." if answer == "accept" and r["show_id"]
          else ("Accepted." if answer == "accept" else "Declined."))
    return redirect(url_for("circle"))


@server.errorhandler(404)
def not_found(_e):
    return render_template("message.html", title="Not found", text="That page doesn't exist, or it's private."), 404


@server.errorhandler(400)
def bad_request(e):
    return render_template("message.html", title="Something went wrong", text=getattr(e, "description", "")), 400


@server.errorhandler(413)
def too_big(_e):
    return render_template("message.html", title="Too large", text="Those photos are too large. Please use photos under 10 MB."), 413


if __name__ == "__main__":
    # 127.0.0.1 = only this computer can open it. Debug mode stays off: its console can run any code.
    server.run(host="127.0.0.1", port=5000, debug=False)
# Hosted version: gunicorn runs `server` instead (see Procfile). Debug stays off there too.
