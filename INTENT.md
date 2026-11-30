# INTENT.md: one-page product brief

Keep it to one page. Write it first, then update it when testing changes your mind.

**Product:** Coach Check-in Assistant [confirm name] · **Team:** [Names] · **Product Page:** https://gen-ai-lab-f26.github.io/coach-checkin-assistant/

## 1. Who is it for?

- **The person:** A working coach who runs recurring 1:1 client calls. Our first tester is Safi's brother, a coach who already uses AI to summarize his call transcripts. [Add his coaching type, e.g. fitness / life / career, and roughly how many clients he has.]
- **How you'll reach them to test:** Directly through Safi. [Add 1–2 more coaches he can introduce us to before December 8.]

## 2. Their workflow today, and with your product

- **Today (before):** After a call he gets a transcript, pastes it into an AI chat, asks for a summary, then rewrites it by hand into something he can send the client and something he can use himself. [Confirm with him: which tools, how long it takes, what he has to fix each time.]
- **With your product (after):** He uploads the transcript once and gets two things side by side: (1) a client-friendly recap — wins, challenges, next steps — and (2) a private checklist of his own follow-ups. He edits and approves the recap before anything goes to the client.

## 3. Your core claim

[Draft — confirm after the first test:] On a real transcript, the coach can approve the recap with fewer edits, in less time, than his current paste-into-chat routine, and every checklist item traces back to something actually said on the call.

## 4. Why not just use a plain AI chat?

[Draft:]
- Same structure every time, with no prompt to rewrite for each call.
- Two outputs with different audiences: what the client sees vs. what only the coach sees, so private notes don't leak into the recap.
- Code checks each next step and follow-up against the transcript, with a supporting quote, and flags anything it can't find, so nothing invented reaches the client.
- [Optional, only if built:] remembers last session's next steps so the recap can say what got done.

## 5. Where a person checks the AI

The coach reviews and edits the client recap, and ticks off the checklist, before anything is copied or sent. The tool never sends anything on its own.

## 6. What one run costs

- **Cost per run:** `$[ ]`
- **How you measured it:** [Run it ten times on the same transcript in your cube and compare the "On me" credit before and after.]

## 7. Your first 50 users

[Where coaches like him already gather — his own network, coaching certification cohorts, coach communities/groups he's in — and how we'd reach them. Ask him.]

## 8. Not building (yet)

- Recording or transcribing calls (we start from a transcript he already has)
- Sending recaps automatically by email or text
- Calendar, CRM or payment integrations

## 9. Riskiest assumption

[Draft:] That the recap is accurate and in the coach's voice enough that fixing it is faster than writing it himself — and that it doesn't misstate what the client committed to. Test this first on 2–3 of his real (or consented) transcripts.
