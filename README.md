# LawHa

> **One line:** LawHa helps young collectors discover upcoming artists. The AI learns what each collector is into and recommends pieces, new works and online exhibitions they'll care about, and helps artists find other artists to work with. Collectors also keep an honest record of what they own and put together online shows.

- **Team:** Safi and Mickaylaa
- **Product Page:** https://gen-ai-lab-f26.github.io/coach-checkin-assistant/
- **Brief:** [`INTENT.md`](./INTENT.md) · **Tests:** [`TEST_LOG.md`](./TEST_LOG.md)

## Run it on your computer

You need Python 3.11 or newer.

**Windows (PowerShell):**

```powershell
py -m venv .venv
.venv\Scripts\python -m pip install -r requirements.txt
copy .env.example .env
.venv\Scripts\python app.py
```

**Mac:**

```bash
python3 -m venv .venv
.venv/bin/pip install -r requirements.txt
cp .env.example .env
.venv/bin/python app.py
```

Then open http://127.0.0.1:5000. Browse without an account, or click **Join** to make one.

**Starts empty:** LawHa shows only what members add. Set `LAWHA_SAMPLES=1` in `.env` to fill it with made-up sample art for practice; set it back to 0 and the samples are removed on the next start.

**Practice mode:** set `MOCK=1` in `.env` to try everything with a canned answer. It needs no API key and costs nothing. For real labels, put your OpenRouter key in `.env` and set `MOCK=0`.

## Put it online (Railway)

So testers don't need your laptop on. About $5 a month on Railway's Hobby plan.

1. Sign up at railway.com with GitHub, choose the Hobby plan, and create a project from this repo (`main`).
2. Add a **Volume** to the service, mounted at `/data`. This is the private disk for the database and photos.
3. Under **Variables** add: `OPENROUTER_API_KEY`, `MOCK=0`, `LAWHA_SECRET_KEY` (any long random text), `LAWHA_DATA_DIR=/data`, `LAWHA_HTTPS=1`. Leave `LAWHA_SAMPLES` out.
4. Railway starts it with the `Procfile` (gunicorn, one worker). Under **Settings → Networking**, click **Generate Domain** for the link.

Never commit the key. It lives only in Railway's Variables and your own `.env`.

## Check it

```bash
python check.py
```

Runs 120 free checks: the label guardrails, reading the owner's comments, the prompt-injection test, the sharing lock, photo cleaning, sign-in, recommendations, and who can see what. It uses a throwaway database, so it never touches your real one.

`python cost_check.py sample_collection.json --tier cheap --runs 10` drafts the same show ten times and reports the cost. This one spends real credit.

`python real_checks.py` runs the fair baseline (a plain AI prompt vs LawHa, same model, same made-up works) and the "meant to break it" checks with the real model. It costs under a cent; results go in TEST_LOG.md.

## Where things live

| File | What it's for |
| --- | --- |
| `app.py` | The web app: pages, accounts, For You, inventory, studio, inner circle |
| `matching.py` | For You recommendations, and the checks on the AI's reasons |
| `guardrails.py` | Code that checks the AI: facts line, unknowns, red flags, the sharing lock |
| `core.py` | The prompt and the AI call (OpenRouter, private providers only) |
| `privacy.py` | Cleans photos: removes location and camera details, checks type and size |
| `db.py` | The local database, stored in `private/` |
| `templates/`, `static/` | The pages and the look |
| `sample_gallery.json` | Made-up sample artists, works and shows, with stock photos. Only loaded when `LAWHA_SAMPLES=1` (the checks use it); real use starts empty |
| `docs/index.md` | Our public Product Page |

## Private by design

Your database, photos and paperwork are stored in `private/`, and approved show exports in `exports/`. Both are git-ignored, as are `.env` and all photo files outside `docs/`. Never upload a real collector's photos or receipts to this repo: it's public.

## Make your commits count

Everyone on the team commits on at least two different days each week. Set your name and the email on your GitHub account once:

```bash
git config --global user.name "Your Name"
git config --global user.email "you@example.com"
```

Commits made on GitHub's website count automatically.
