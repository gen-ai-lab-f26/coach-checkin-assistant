# AGENTS.md: rules for your coding agent

Your agent reads this file first. Keep it short and current.

## Project

- **What this builds:** A local web app where a coach pastes a call transcript and gets a client recap (wins, challenges, next steps) plus a private follow-up checklist. Code checks every next step and follow-up against a quote from the transcript; the coach must fix or confirm flagged items before approving. Nothing is ever sent.
- **Who it's for:** see `INTENT.md`
- **Stack:** Python 3.11+, Flask, one HTML page (`coach/static/index.html`), the OpenRouter API. Logic and guardrails live in `coach/core.py`.
- **Product Page:** `docs/index.md`, plain Markdown that GitHub Pages turns into the team's public page. Fill it only with facts from `INTENT.md` and `TEST_LOG.md`, and leave a [bracket] where the team has no answer yet.

## Commands

- **Install:** `python3 -m venv .venv && source .venv/bin/activate && pip install -r requirements.txt && cp .env.example .env` (then put the key in `.env`)
- **Run:** `python app.py` then open http://localhost:5000 (set `MOCK=1` in `.env` to try it without an API key)
- **Check:** `python tools/check.py` (guardrail checks, free) · `python tools/cost_check.py samples/sample_01_synthetic.txt --tier cheap --runs 10` (10-run cost check, spends credit)

## Rules

1. **Plan first.** Before changing more than one file, propose a short plan and wait for a yes.
2. **Small changes.** One change at a time, small enough to explain in a sentence.
3. **Explain it.** Say what changed, why, what could break, and how you checked it.
4. **Check your work.** Run the checks and record the results in `TEST_LOG.md`. Never invent a result.
5. **No secrets in code.** Read keys from `.env`. Add new variable names to `.env.example`, never their values.
6. **Ask before acting on the world.** Don't send messages, spend money or publish anything without a person's OK.
7. **Stop when stuck.** If a fix fails twice, stop, say what failed, and ask before trying a third way.
