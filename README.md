# LawHa

> **One line:** a home for the art you own: keep a careful record of your works, put together online shows with honest labels, and work on them with galleries, artists and other collectors.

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

**Practice mode:** set `MOCK=1` in `.env` to try everything with a canned answer. It needs no API key and costs nothing. For real labels, put your OpenRouter key in `.env` and set `MOCK=0`.

## Check it

```bash
python check.py
```

Runs 56 free checks: the label guardrails, the prompt-injection test, the sharing lock, photo cleaning, sign-in, and who can see what. It uses a throwaway database, so it never touches your real one.

`python cost_check.py sample_collection.json --tier cheap --runs 10` drafts the same show ten times and reports the cost. This one spends real credit.

## Where things live

| File | What it's for |
| --- | --- |
| `app.py` | The web app: pages, accounts, inventory, studio, inner circle |
| `guardrails.py` | Code that checks the AI: facts line, unknowns, red flags, the sharing lock |
| `core.py` | The prompt and the AI call (OpenRouter, private providers only) |
| `privacy.py` | Cleans photos: removes location and camera details, checks type and size |
| `db.py` | The local database, stored in `private/` |
| `templates/`, `static/` | The pages and the look |
| `sample_gallery.json` | Made-up sample artists, works and shows, with stock photos |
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
