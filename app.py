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
import time
import base64
import io
from pathlib import Path

from flask import (Flask, abort, flash, g, redirect, render_template, request, send_file, session, url_for)
from werkzeug.security import check_password_hash, generate_password_hash

import db
import extract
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
    SESSION_COOKIE_SAMESITE="Strict",
    SESSION_COOKIE_SECURE=os.environ.get("LAWHA_HTTPS") == "1",   # hosted: the sign-in cookie only travels over https
    PERMANENT_SESSION_LIFETIME=datetime.timedelta(hours=8),
    MAX_CONTENT_LENGTH=25 * 1024 * 1024,   # a work photo plus a paperwork photo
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
        "default-src 'self'; img-src 'self' data: https://images.unsplash.com; style-src 'self' 'unsafe-inline'; "
        "script-src 'self' 'unsafe-inline'; frame-ancestors 'none'; form-action 'self'; base-uri 'none'")
    if session.get("uid"):
        resp.headers["Cache-Control"] = "no-store"   # no copies of private pages in the browser cache
    return resp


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
            "plain_reason": plain_reason, "samples_on": db.samples_on()}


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
            facts[name] = {"value": g.get("value", ""), "source": "estimate", "why": g.get("why", ""),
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


def work_img(w, token=""):
    if w["image_url"]:
        return w["image_url"]
    if w["photo_file"]:
        return url_for("media", work_id=w["id"], kind="photo", t=token or None)
    return ""


PHOTO_STYLES = {"frame": "With frame", "noframe": "Without frame"}
# The box the photo sits in, like a phone's photo editor: the artwork's own shape (from its size),
# or a fixed shape picked from a small dropdown. width / height.
BOX_SHAPES = {"fit": "The artwork's shape", "square": "Square", "tall": "Tall (4:5)", "wide": "Wide (3:2)"}
FIXED_SHAPES = {"square": 1.0, "tall": 0.8, "wide": 1.5}
BOX_BACKGROUND = (244, 241, 236)          # soft paper colour around a work zoomed out to fit
SHOWN_SIDE = 3200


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
    box.save(db.UPLOADS / out, "JPEG", quality=92)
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


def member_role(show_id, uid):
    if not uid:
        return None
    r = get_db().execute("SELECT role FROM show_members WHERE show_id=? AND user_id=?", (show_id, uid)).fetchone()
    return r["role"] if r else None


def can_see_work(w, token=""):
    """Public works, your own works, works in a show you belong to, or in a show that's shared with you."""
    u = current_user()
    if w["visibility"] == "public" or w["is_sample"]:
        return True
    if u and w["owner_id"] == u["id"]:
        return True
    con = get_db()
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
    resp = send_file(db.UPLOADS / f, mimetype="image/jpeg")
    resp.headers["Cache-Control"] = "no-store" if w["visibility"] != "public" else "private, max-age=300"
    return resp


# ---------- browsing (no account needed) ----------

def public_shows(limit=None):
    sql = "SELECT * FROM shows WHERE visibility='public' ORDER BY is_sample ASC, created DESC"
    return get_db().execute(sql + (f" LIMIT {int(limit)}" if limit else "")).fetchall()


@server.get("/")
def home():
    con = get_db()
    shows = public_shows()
    hero = shows[0] if shows else None
    works = con.execute("SELECT * FROM works WHERE visibility='public' ORDER BY is_sample ASC, created DESC LIMIT 3").fetchall()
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
    works = get_db().execute(sql + " ORDER BY is_sample ASC, created DESC", args).fetchall()
    media_kinds = ["Oil", "Acrylic", "Watercolour", "Mixed media", "Photography", "Terracotta", "Bronze", "Print"]
    return render_template("artworks.html", works=works, q=q, medium=medium, media_kinds=media_kinds)


@server.get("/artworks/<int:work_id>")
def artwork(work_id):
    w = get_db().execute("SELECT * FROM works WHERE id=?", (work_id,)).fetchone()
    if not w or not can_see_work(w):
        abort(404)
    owner = get_db().execute("SELECT * FROM users WHERE id=?", (w["owner_id"],)).fetchone() if w["owner_id"] else None
    facts = work_facts(w)
    return render_template("artwork.html", w=w, owner=owner, facts=facts, line=facts_line({"facts": facts}))


@server.get("/artists")
def artists():
    q = request.args.get("q", "").strip()
    sql, args = "SELECT * FROM artists", []
    if q:
        sql += " WHERE name LIKE ? OR location LIKE ?"
        args = [f"%{q}%"] * 2
    return render_template("artists.html", artists=get_db().execute(sql + " ORDER BY name", args).fetchall(), q=q)


@server.get("/artists/<int:artist_id>")
def artist(artist_id):
    a = get_db().execute("SELECT * FROM artists WHERE id=?", (artist_id,)).fetchone()
    if not a:
        abort(404)
    works = get_db().execute("SELECT * FROM works WHERE visibility='public' AND artist_name=? ORDER BY created DESC",
                             (a["name"],)).fetchall()
    return render_template("artist.html", a=a, works=works)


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
    return redirect(url_for("for_you"))


# ---------- inventory: your own works ----------

@server.get("/inventory")
@login_required
def inventory():
    works = get_db().execute("SELECT * FROM works WHERE owner_id=? ORDER BY created DESC",
                             (current_user()["id"],)).fetchall()
    return render_template("inventory.html", works=works)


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
            papers = save_upload(request.files["paperwork"]) if request.files.get("paperwork") and request.files["paperwork"].filename else None
        except PhotoError as e:
            flash(str(e))
            return render_template("work_new.html", form=f), 400
        comments = f.get("comments", "").strip()[:2000]
        values = {n: "" for n in FACT_FIELDS}
        values.update({"title": f.get("title", "").strip()[:200], "artist": f.get("artist", "").strip()[:200],
                       "year": f.get("year", "").strip()[:20]})
        raw = (db.UPLOADS / photo).read_bytes() if photo else b""
        read = extract.read_work(comments, small_data_url(raw) if raw else "",
                                 known={n: v for n, v in values.items() if v})
        filled = []
        for name, val in read["facts"].items():
            if name in values and not values[name]:
                values[name] = val
                filled.append(name)
        guesses = {n: g for n, g in read["guesses"].items() if n in values and not values[n]}
        sources = {n: ("memory" if values[n] else "estimate" if n in guesses else "unknown") for n in FACT_FIELDS}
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
        return redirect(url_for("work_form", work_id=cur.lastrowid, review=1, want=want, filled=",".join(filled)))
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
            if src == "estimate":             # still only a guess: kept apart, never shown to others
                if typed[name]:
                    old = old_guesses.get(name) or {}
                    guesses[name] = {"value": typed[name], "why": old.get("why", "AI first guess")}
                    if old.get("source") and old.get("value") == typed[name]:
                        guesses[name]["source"] = old["source"]     # keep the link while it's the same guess
                values[name], sources[name] = "", ("estimate" if typed[name] else "unknown")
                continue
            val = "" if src == "unknown" else typed[name]
            values[name], sources[name] = val, (src if val else "unknown")
        try:
            photo = save_upload(request.files["photo"]) if request.files.get("photo") and request.files["photo"].filename else None
            papers = save_upload(request.files["paperwork"]) if request.files.get("paperwork") and request.files["paperwork"].filename else None
        except PhotoError as e:
            flash(str(e))
            return render_template("work_form.html", w=w, form=f), 400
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
        flash("Saved to your inventory.")
        return redirect(url_for("inventory"))
    review = request.args.get("review") == "1"
    filled = [x for x in request.args.get("filled", "").split(",") if x in FIELD_LABELS]
    want = request.args.get("want") if request.args.get("want") in ("public", "private") else None
    return render_template("work_form.html", w=w, form={}, facts=form_facts(w) if w else None,
                           review=review, filled=filled, want=want)


@server.post("/inventory/<int:work_id>/delete")
@login_required
def work_delete(work_id):
    w = own_work(work_id)
    con = get_db()
    con.execute("DELETE FROM show_works WHERE work_id=?", (w["id"],))
    con.execute("DELETE FROM works WHERE id=?", (w["id"],))
    for col in ("photo_file", "photo_scan", "photo_original", "paperwork_file"):
        if w[col]:
            (db.UPLOADS / w[col]).unlink(missing_ok=True)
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
            out.append(dict(f, done=f["key"] in confirmed))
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
            confirmed.append(key)       # the host says they've taken it out by editing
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
    flash("Show deleted. Your works are still in your inventory.")
    return redirect(url_for("studio"))


# ---------- inner circle: collaboration requests and activity ----------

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
    return render_template("circle.html", incoming=incoming, outgoing=outgoing, people=people, my_shows=my_shows,
                           feed=feed, preselect=request.args.get("to", type=int))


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
    flash("Accepted. You can now add your works to that show in the Curation Studio." if answer == "accept" and r["show_id"]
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
