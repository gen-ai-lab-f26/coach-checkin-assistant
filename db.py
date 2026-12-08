"""LawHa's database (SQLite, one file in private/, which is git-ignored).

Everything a member adds stays in one private folder: accounts, works, shows, photos.
On a laptop that is private/. On the hosted version it is the host's private disk,
set with LAWHA_DATA_DIR, so it survives restarts and new deploys.
Sample content (made-up artists and works with stock photos) is marked is_sample=1.
"""
import json
import os
import secrets
import sqlite3
from pathlib import Path

ROOT = Path(__file__).resolve().parent
PRIVATE = Path(os.environ.get("LAWHA_DATA_DIR") or ROOT / "private")
UPLOADS = PRIVATE / "uploads"
DB_PATH = PRIVATE / "lawha.db"

SCHEMA = """
CREATE TABLE IF NOT EXISTS users (
  id INTEGER PRIMARY KEY,
  email TEXT UNIQUE NOT NULL,
  name TEXT NOT NULL,
  role TEXT NOT NULL CHECK (role IN ('collector','artist','gallery')),
  bio TEXT DEFAULT '',
  location TEXT DEFAULT '',
  anonymous INTEGER DEFAULT 0,
  taste TEXT DEFAULT '',              -- what I'm into (used only for my own recommendations)
  pw_hash TEXT NOT NULL,
  created TEXT DEFAULT CURRENT_TIMESTAMP
);
CREATE TABLE IF NOT EXISTS artists (
  id INTEGER PRIMARY KEY,
  name TEXT NOT NULL,
  bio TEXT DEFAULT '',
  location TEXT DEFAULT '',
  image_url TEXT DEFAULT '',
  audience TEXT DEFAULT '',
  user_id INTEGER REFERENCES users(id),
  is_sample INTEGER DEFAULT 0
);
CREATE TABLE IF NOT EXISTS works (
  id INTEGER PRIMARY KEY,
  owner_id INTEGER REFERENCES users(id),
  artist_name TEXT DEFAULT '',
  title TEXT DEFAULT '',
  year TEXT DEFAULT '',
  medium TEXT DEFAULT '',
  size TEXT DEFAULT '',
  acquired TEXT DEFAULT '',
  sources TEXT DEFAULT '{}',          -- field -> paperwork | memory | unknown
  notes TEXT DEFAULT '',
  description TEXT DEFAULT '',        -- sample works only
  photo_file TEXT,                    -- private/uploads/<name>, cleaned of GPS
  paperwork_file TEXT,
  image_url TEXT DEFAULT '',          -- sample works only (stock photo)
  visibility TEXT DEFAULT 'private' CHECK (visibility IN ('private','public')),
  is_sample INTEGER DEFAULT 0,
  created TEXT DEFAULT CURRENT_TIMESTAMP
);
CREATE TABLE IF NOT EXISTS shows (
  id INTEGER PRIMARY KEY,
  owner_id INTEGER REFERENCES users(id),
  title TEXT NOT NULL,
  subtitle TEXT DEFAULT '',
  note TEXT DEFAULT '',
  statement TEXT DEFAULT '',
  statement_confirmed TEXT DEFAULT '[]',
  statement_approved INTEGER DEFAULT 0,
  venue TEXT DEFAULT '',
  start_date TEXT DEFAULT '',
  end_date TEXT DEFAULT '',
  cover_url TEXT DEFAULT '',
  visibility TEXT DEFAULT 'draft' CHECK (visibility IN ('draft','link','public')),
  share_token TEXT,
  is_sample INTEGER DEFAULT 0,
  created TEXT DEFAULT CURRENT_TIMESTAMP
);
CREATE TABLE IF NOT EXISTS show_works (
  show_id INTEGER REFERENCES shows(id),
  work_id INTEGER REFERENCES works(id),
  added_by INTEGER REFERENCES users(id),
  label TEXT DEFAULT '',
  model_flags TEXT DEFAULT '[]',      -- flags the AI raised about itself (outside knowledge, paperwork)
  confirmed TEXT DEFAULT '[]',        -- flag keys the host said are true
  approved INTEGER DEFAULT 0,
  position INTEGER DEFAULT 0,
  PRIMARY KEY (show_id, work_id)
);
CREATE TABLE IF NOT EXISTS show_members (
  show_id INTEGER REFERENCES shows(id),
  user_id INTEGER REFERENCES users(id),
  role TEXT NOT NULL CHECK (role IN ('host','cohost')),
  PRIMARY KEY (show_id, user_id)
);
CREATE TABLE IF NOT EXISTS collab_requests (
  id INTEGER PRIMARY KEY,
  from_user INTEGER REFERENCES users(id),
  to_user INTEGER REFERENCES users(id),
  show_id INTEGER REFERENCES shows(id),
  message TEXT DEFAULT '',
  status TEXT DEFAULT 'pending' CHECK (status IN ('pending','accepted','declined')),
  created TEXT DEFAULT CURRENT_TIMESTAMP
);
CREATE TABLE IF NOT EXISTS activity (
  id INTEGER PRIMARY KEY,
  user_id INTEGER REFERENCES users(id),
  text TEXT NOT NULL,
  link TEXT DEFAULT '',
  public INTEGER DEFAULT 1,
  created TEXT DEFAULT CURRENT_TIMESTAMP
);
CREATE TABLE IF NOT EXISTS posts (     -- a member's post on the Feed: a few words, maybe one of their shared works
  id INTEGER PRIMARY KEY,
  user_id INTEGER NOT NULL REFERENCES users(id),
  body TEXT NOT NULL DEFAULT '',
  work_id INTEGER REFERENCES works(id),
  kind TEXT DEFAULT '',                -- for a post about a work: another angle, the artist at work...
  photo_file TEXT,                     -- an optional photo with the post (cleaned like work photos)
  created TEXT DEFAULT CURRENT_TIMESTAMP
);
CREATE TABLE IF NOT EXISTS artist_claims (  -- "this is me": an artist asking to take over their page
  id INTEGER PRIMARY KEY,
  artist_id INTEGER NOT NULL REFERENCES artists(id),
  user_id INTEGER NOT NULL REFERENCES users(id),
  note TEXT DEFAULT '',
  status TEXT DEFAULT 'pending',
  created TEXT DEFAULT CURRENT_TIMESTAMP,
  UNIQUE (artist_id, user_id)
);
CREATE TABLE IF NOT EXISTS follows (  -- a member following another member, or an artist's page
  id INTEGER PRIMARY KEY,
  follower_id INTEGER NOT NULL REFERENCES users(id),
  kind TEXT NOT NULL CHECK (kind IN ('member','artist')),
  target_id INTEGER NOT NULL,
  created TEXT DEFAULT CURRENT_TIMESTAMP,
  UNIQUE (follower_id, kind, target_id)
);
CREATE TABLE IF NOT EXISTS messages (  -- one-to-one messages between members (Social > Messages)
  id INTEGER PRIMARY KEY,
  from_user INTEGER NOT NULL REFERENCES users(id),
  to_user INTEGER NOT NULL REFERENCES users(id),
  body TEXT NOT NULL,
  read INTEGER DEFAULT 0,
  created TEXT DEFAULT CURRENT_TIMESTAMP
);
CREATE TABLE IF NOT EXISTS people_matches (  -- the AI's "people to meet" picks, per member
  user_id INTEGER PRIMARY KEY REFERENCES users(id),
  data TEXT NOT NULL,
  created TEXT DEFAULT CURRENT_TIMESTAMP
);
CREATE TABLE IF NOT EXISTS matches (
  user_id INTEGER PRIMARY KEY REFERENCES users(id),
  data TEXT NOT NULL,
  created TEXT DEFAULT CURRENT_TIMESTAMP
);
"""

# Columns added after the first version: older databases get them on start.
NEW_COLUMNS = {"users": {"taste": "TEXT DEFAULT ''",
                         # how the member's collection page looks: background colour, whole works or filled tiles
                         "collection_look": "TEXT DEFAULT '{}'",
                         # an AI-written summary of the member, shown only once they choose to
                         "summary": "TEXT DEFAULT ''", "summary_public": "INTEGER DEFAULT 0", "summary_at": "TEXT",
                         # the private Inventory: how it's sorted, grouped and shown, and whether it's on their page
                         "inventory_look": "TEXT DEFAULT '{}'", "inventory_public": "INTEGER DEFAULT 0",
                         # the story of their collection, written by the AI from the works they share
                         "story": "TEXT DEFAULT ''", "story_public": "INTEGER DEFAULT 0", "story_at": "TEXT"},
               "artists": {"audience": "TEXT DEFAULT ''",
                           # an AI-written summary from the works members shared (or the artist's own)
                           "summary": "TEXT DEFAULT ''", "summary_at": "TEXT",
                           # a public-domain picture for artists with none: their portrait, or a
                           # labelled stand-in artwork (artist_photos.py), with its credit and link
                           "photo_file": "TEXT DEFAULT ''", "photo_kind": "TEXT DEFAULT ''",
                           "photo_credit": "TEXT DEFAULT ''", "photo_link": "TEXT DEFAULT ''",
                           "photo_checked": "TEXT DEFAULT ''",
                           # 'museum' for artists added with works from museums' open collections
                           "source": "TEXT DEFAULT ''"},
               # Dec 7: series and numbered prints, AI first guesses (kept apart from the owner's
               # facts), and the uncropped photo when LawHa crops to the artwork.
               "works": {"series": "TEXT DEFAULT ''", "edition": "TEXT DEFAULT ''",
                         "guesses": "TEXT DEFAULT '{}'", "photo_original": "TEXT",
                         # how the photo is shown (scan with or without frame, or the original) and
                         # what the photo check found (blurry, too dark, glare...)
                         "photo_style": "TEXT DEFAULT ''", "photo_check": "TEXT DEFAULT '[]'",
                         # the scan before the owner's own turn and trims, and those adjustments
                         "photo_scan": "TEXT", "photo_adjust": "TEXT DEFAULT '{}'",
                         # "About this work": the AI's write-up for the owner only, and when it was made
                         "about": "TEXT DEFAULT '{}'", "about_at": "TEXT",
                         # the owner chose to show the write-up (the mini dossier) on the work's page
                         "about_public": "INTEGER DEFAULT 0",
                         # the owner's layout of their collection: tile size and place
                         "tile": "TEXT DEFAULT 'small'", "position": "INTEGER",
                         # the owner's own order in their Inventory list
                         "inv_position": "INTEGER",
                         # works from museums' open collections (public_art.py): which museum,
                         # its id there, the museum's page, and the credit line
                         "source": "TEXT DEFAULT ''", "source_id": "TEXT DEFAULT ''",
                         "source_url": "TEXT DEFAULT ''", "credit": "TEXT DEFAULT ''"}}


def connect(path=None) -> sqlite3.Connection:
    path = Path(path or DB_PATH)
    path.parent.mkdir(parents=True, exist_ok=True)
    UPLOADS.mkdir(parents=True, exist_ok=True)
    con = sqlite3.connect(path, check_same_thread=False)
    con.row_factory = sqlite3.Row
    con.execute("PRAGMA foreign_keys = ON")
    return con


def init(con: sqlite3.Connection):
    con.executescript(SCHEMA)
    for table, cols in NEW_COLUMNS.items():
        have = {r[1] for r in con.execute(f"PRAGMA table_info({table})")}
        for col, kind in cols.items():
            if col not in have:
                con.execute(f"ALTER TABLE {table} ADD COLUMN {col} {kind}")
    if samples_on():
        if not con.execute("SELECT 1 FROM artists WHERE is_sample=1 LIMIT 1").fetchone():
            seed(con)
        else:
            update_sample_artists(con)
    else:
        remove_samples(con)
    con.commit()


def samples_on() -> bool:
    """Made-up sample content is off unless LAWHA_SAMPLES=1 (used by the checks and for practice)."""
    return os.environ.get("LAWHA_SAMPLES") == "1"


def remove_samples(con: sqlite3.Connection):
    """Takes all made-up sample artists, works and shows out, keeping everything members added."""
    if not con.execute("SELECT 1 FROM artists WHERE is_sample=1 UNION SELECT 1 FROM works WHERE is_sample=1 "
                       "UNION SELECT 1 FROM shows WHERE is_sample=1").fetchone():
        return
    con.execute("DELETE FROM show_works WHERE show_id IN (SELECT id FROM shows WHERE is_sample=1) "
                "OR work_id IN (SELECT id FROM works WHERE is_sample=1)")
    con.execute("DELETE FROM shows WHERE is_sample=1")
    con.execute("DELETE FROM works WHERE is_sample=1")
    con.execute("DELETE FROM artists WHERE is_sample=1")
    con.execute("DELETE FROM matches")          # old For You picks may point at sample items


def new_token() -> str:
    return secrets.token_urlsafe(24)


# ---------- sample content: made-up artists and works, stock photos ----------

SAMPLE_FILE = ROOT / "sample_gallery.json"


def seed(con: sqlite3.Connection):
    data = json.loads(SAMPLE_FILE.read_text(encoding="utf-8"))
    artist_ids = {}
    for a in data["artists"]:
        cur = con.execute("INSERT INTO artists (name, bio, location, image_url, audience, is_sample) VALUES (?,?,?,?,?,1)",
                          (a["name"], a.get("bio", ""), a.get("location", ""), a.get("image_url", ""), a.get("audience", "")))
        artist_ids[a["name"]] = cur.lastrowid
    work_ids = {}
    for w in data["works"]:
        sources = {f: "memory" if w.get(k) else "unknown" for f, k in (("artist", "artist_name"), ("title", "title"), ("year", "year"), ("medium", "medium"), ("size", "size"))}
        cur = con.execute(
            "INSERT INTO works (artist_name, title, year, medium, size, description, image_url, sources, visibility, is_sample)"
            " VALUES (?,?,?,?,?,?,?,?, 'public', 1)",
            (w["artist_name"], w["title"], w.get("year", ""), w.get("medium", ""), w.get("size", ""),
             w.get("description", ""), w.get("image_url", ""), json.dumps(sources)))
        work_ids[w["title"]] = cur.lastrowid
    for s in data["shows"]:
        cur = con.execute(
            "INSERT INTO shows (title, subtitle, statement, statement_approved, venue, start_date, end_date, cover_url,"
            " visibility, is_sample) VALUES (?,?,?,1,?,?,?,?, 'public', 1)",
            (s["title"], s.get("subtitle", ""), s.get("statement", ""), s.get("venue", ""), s.get("start_date", ""),
             s.get("end_date", ""), s.get("cover_url", "")))
        for i, t in enumerate(s.get("works", [])):
            if t in work_ids:
                con.execute("INSERT INTO show_works (show_id, work_id, label, approved, position) VALUES (?,?,?,1,?)",
                            (cur.lastrowid, work_ids[t], s.get("labels", {}).get(t, ""), i))


def update_sample_artists(con: sqlite3.Connection):
    """Older databases: add sample artists and their "who I'm hoping to reach" text if missing."""
    data = json.loads(SAMPLE_FILE.read_text(encoding="utf-8"))
    for a in data["artists"]:
        row = con.execute("SELECT id, audience FROM artists WHERE name=? AND is_sample=1", (a["name"],)).fetchone()
        if not row:
            con.execute("INSERT INTO artists (name, bio, location, image_url, audience, is_sample) VALUES (?,?,?,?,?,1)",
                        (a["name"], a.get("bio", ""), a.get("location", ""), a.get("image_url", ""), a.get("audience", "")))
        elif not row["audience"] and a.get("audience"):
            con.execute("UPDATE artists SET audience=? WHERE id=?", (a["audience"], row["id"]))
