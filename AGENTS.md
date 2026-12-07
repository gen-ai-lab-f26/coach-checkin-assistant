# AGENTS.md: rules for your coding agent

Your agent reads this file first. Keep it short and current.

## Project

- **What this builds:** LawHa, a local web app for people who own art. Anyone can browse Artworks, Artists and Viewing (online shows). Members keep a private Inventory of their works, build shows in the Curation Studio where the AI writes labels that code checks and the owner approves, and invite galleries, artists or collectors to co-host through the Inner Circle.
- **Who it's for:** see `INTENT.md`.
- **Stack:** Python 3.11+, Flask, Jinja templates, SQLite, Pillow, the OpenRouter API.
  - `app.py`: routes and access rules
  - `guardrails.py`: the checks on the AI
  - `core.py`: the prompt and model call
  - `privacy.py`: photo cleaning
  - `db.py`: the schema and sample content
- **Product Page:** `docs/index.md`. Fill it only with facts from `INTENT.md` and `TEST_LOG.md`, and leave a [bracket] wherever the team has no answer yet.

## Commands

- **Install:** `python -m venv .venv`, then `pip install -r requirements.txt`, then copy `.env.example` to `.env`
- **Run:** `python app.py`, then open http://127.0.0.1:5000 (set `MOCK=1` in `.env` to run without an API key)
- **Check:** `python check.py` (56 checks, free) · `python cost_check.py sample_collection.json --runs 10` (spends credit)

## Rules

1. **Plan first.** Before changing more than one file, propose a short plan and wait for a yes.
2. **Small changes.** One change at a time, small enough to explain in a sentence.
3. **Explain it.** Say what changed, why, what could break, and how you checked it, in plain words.
4. **Check your work.** Run `python check.py` before every commit. Record real results in `TEST_LOG.md`. Never invent a result.
5. **No secrets or private data in the repo.** Never commit `.env`, API keys, the database, `private/`, `exports/`, or any real collector's photos, receipts or certificates. The repo is public.
6. **Keep the protections on.** Never remove or weaken any of these:
   - the localhost-only setting, or debug mode staying off
   - password hashing, the sign-in lockout, or CSRF tokens
   - photo cleaning
   - the zero-data-retention provider setting
   - the server-side sharing lock
   - the access checks on private works and paperwork
7. **Never let the app state value or authenticity.** Facts come from the owner's form, unknowns stay unknown, and claims about value, authenticity, museums or reputation are always flagged for the owner to confirm.
8. **Ask before acting on the world.** Don't send messages, spend money, push or publish anything without a person's OK.
9. **Stop when stuck.** If a fix fails twice, stop, say what failed, and ask before trying a third way.
