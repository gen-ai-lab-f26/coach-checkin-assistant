# INTENT.md: one-page product brief

Keep it to one page. Write it first, then update it when testing changes your mind.

**Product:** LawHa Collection Show · **Team:** Safi + [FILL IN: teammate] · **Product Page:** https://gen-ai-lab-f26.github.io/coach-checkin-assistant/

> Pivoted Dec 3 from our earlier idea, a coach check-in assistant, because [FILL IN: one line on why we switched]. Anything marked **[GUESS]** or **[FILL IN]** still needs a real answer.

## 1. Who is it for?

- **The person:** Safi's father [FILL IN: initials or how he'd like to be named], the main collector in our family: a private collector with [GUESS: 10–40 works at home, no registrar or catalogue] who wants to show the collection to family and friends, or keep a proper record of it, but has never written about it.
- **How you'll reach them to test:** He's family and agreed to share photos of 6–10 works and test the tool with us. We name the bias this brings: he wants Safi to succeed, so we measure time, errors and edits, not just his opinion. Outside testers: two friends first, then a sister or aunt only as a third (see `TEST_LOG.md`).

## 2. Their workflow today, and with your product

**Today (before):**
1. The works hang at home. What he knows about each one is scattered: some receipts and certificates in a drawer or inbox, some details only in his memory, some unknown.
2. There is no catalogue, so when someone asks about a piece he tells the story from memory, and when he wants to share the collection he sends loose phone photos.
3. If he tries plain AI chat, it fills the gaps with confident guesses: a wrong year, a medium it "sees" in the photo, a made-up artist biography, or a statement that a work is authentic or valuable.
4. [GUESS] Writing a short label for each work by hand would take an evening per 10 works, so it doesn't get done.

**With LawHa Collection Show (after):**
1. Upload a photo of each work, fill in what he knows (artist, title, year, medium, size, when and where he acquired it), and optionally add a photo of any paperwork (receipt, invoice, certificate).
2. For each fact, choose where it comes from: **paperwork**, **my memory**, or **unknown**.
3. LawHa drafts a label for every work and one statement for the collection as a private online show, in one curatorial voice.
4. Code checks every draft: facts are inserted from the form, never written by the AI; unknown fields say "unknown", never a guess; any claim not in the inputs (artist biography, exhibition history, value, authenticity) is flagged red.
5. He edits and approves each piece; nothing is shared until all are approved. The result is a private exhibition page with a "documented" mark on works that have paperwork. [GUESS] About 30 minutes for 8 works.

## 3. Your core claim

A private collector can turn phone photos and whatever they know about their works into an approved online show of their collection in about 30 minutes, with zero invented facts and no claims about authenticity or value reaching the page.

## 4. Why not just use a plain AI chat?

- **Facts stay exact:** title, artist, year, medium and size come from a form and a template.
- **Gaps stay gaps:** a chatbot fills what the collector doesn't know; LawHa shows "unknown" instead.
- **Invented claims get caught:** a checker compares each draft with the inputs and flags anything new, especially artist biographies the model "knows", authenticity and value.
- **Sources are visible:** each fact carries where it came from (paperwork or memory), which is the start of a provenance record.
- **Finished output:** a formatted private show page, not chat text.

## 5. Where a person checks the AI

- The collector approves every label and the statement before anything is shared. Sharing stays locked until all are approved.
- Every red flag must be deleted or confirmed by the collector.
- The tool never states that a work is authentic or what it is worth, even if asked; it only reports what the collector and their paperwork say.
- Claims typed into the notes (for example "say this was exhibited at MoMA") are still flagged, so text in the inputs can't push a claim onto the page unchecked.

## 6. What one run costs

- **Cost per run:** `$[TO MEASURE]` per show. [GUESS] about $0.31 per show of 12 works with paperwork photos, regenerated twice.
- **How you measured it:** [TO RUN: run one show ten times on the same works and compare the OpenRouter credit before and after.]
- **Estimate behind the guess** (Claude Sonnet at $2 per million input tokens and $10 per million output tokens, checked Dec 3):

| Item | Per show | 50 users × 2 shows = 100 shows |
|---|---|---|
| AI input (12 artwork + 12 paperwork images ≈ 1.6k tokens each, prompts ≈ 5k, ×2 regenerations ≈ 110k) | $0.22 | $22 |
| AI output (labels + statement ≈ 4.4k tokens, ×2 ≈ 9k) | $0.09 | $9 |
| **AI total** | **≈ $0.31** | **≈ $31 / month** |
| Hosting: app [GUESS: free tier], product page on GitHub Pages (free) | | $0 |
| Hosting if it outgrows free tiers [GUESS: small paid host + private image storage] | | ≈ $25–45 |
| **Total** | | **≈ $30–75 / month, about $0.60–1.50 per user** |

Collectors' photos and receipts are private: real use needs private storage and deletion on request.

## 7. Your first 50 users

[GUESS, Safi to adjust]
1. Our first user and the collectors he knows (collectors know other collectors), plus other family collectors: 5–10.
2. After class, once the product is solid: a professional curator who also collects, whom Safi knows. Their approval and network can bring in a group of serious collectors at once: 10–15.
3. Two or three small galleries and art advisors who offer it to their clients as a free thank-you after a purchase: 15–25.
4. Family and friend networks with inherited or home collections, who most need a record: 10.
5. Art collector groups and events (museum patron groups, fair VIP days) with before/after examples: 10.

## 8. Not building (yet)

[GUESS, Safi to confirm]
- Appraisal, valuation or authentication of any kind
- A public marketplace or selling works
- Accounts, logins and permanent storage of photos (each session starts fresh)
- Research into artists from outside sources

## 9. Riskiest assumption

[GUESS, Safi to confirm] That a collector will fill in facts and pick a source for each one, and that the flags catch invented claims without flagging so much that he stops reading them. Test this first on Safi's father's 6–8 real works.
