# INTENT.md: one-page product brief

Keep it to one page. Write it first, then update it when testing changes your mind.

**Product:** LawHa · **Team:** Safi and Mickaylaa · **Product Page:** https://gen-ai-lab-f26.github.io/coach-checkin-assistant/

> Pivoted Dec 3 from our earlier idea, a coach check-in assistant, to LawHa. Anything marked **[GUESS]** or **[FILL IN]** still needs a real answer.

## 1. Who is it for?

- **The person:** Safi's friend, a 22-year-old collector in Los Angeles. His parents collect and he has carried it on, buying his own works; he has worked at a major auction house. We can reach him directly. [CHECK WITH HIM: how he finds new artists today.]
- **People like him:** young collectors who have started buying (a few works at home, no advisor) and want to discover upcoming artists.
- **The other side:** upcoming artists who want to build a real following of people who will collect their work, not just likes.
- **How we'll reach them to test:** two friends who collect or want to, first; one upcoming artist we know; family only as a backup. We measure what they do (time, errors, where they get stuck), not just their opinion (see `TEST_LOG.md`).

## 2. Their workflow today, and with LawHa

**Today (before):**
1. They find artists by scrolling Instagram, going to openings, or hearing about them from friends. It's slow and depends on who you know.
2. Artists don't know which collectors would actually love their work, so they post and hope.
3. What the collector already owns is scattered: some receipts in an inbox, some facts only in memory, loose phone photos.
4. If they ask a plain AI chat about a work, it fills the gaps with confident guesses: a wrong year, a made-up artist biography, or a claim that a work is authentic or valuable.

**With LawHa (after):**
1. The collector adds the works they own, with a photo and what they know, marking each fact as "I have paperwork", "I remember" or "I don't know".
2. LawHa starts to understand what they're into from what they wrote and what they own.
3. On **For You**, they stumble on things picked for them: a piece another collector made public, new work from an artist, or an online exhibition with artists and themes they like, each with a one-line reason. Artists get other artists to collaborate with. Nobody has to reach out cold.
4. Collectors and artists put together online shows. The AI writes short labels; code checks them so nothing made up reaches the page, and the owner approves every label.
5. Galleries, artists and collectors co-host shows through the Inner Circle.

## 3. Your core claim

A young collector stumbles on upcoming artists and works that fit their taste, and artists find other artists to work with, faster than by scrolling and word of mouth. Everything shown about a work stays honest: no invented facts, and no claims about authenticity or value.

## 4. Why not just use a plain AI chat or Instagram?

- **Recommendations for you, not for everyone:** a feed shows you what's popular; LawHa picks for what this collector is into, and says why.
- **Facts stay exact:** title, artist, year, medium and size come from a form, not the AI.
- **Guesses are labelled as guesses:** a chatbot states its guesses as facts; LawHa gives a first guess for each blank, marked "AI guess" with its reason, and keeps it private until the owner confirms it.
- **Invented claims get caught:** code flags anything new, especially artist biographies the model "knows", authenticity and value.
- **A real record:** each fact carries where it came from, the start of a provenance record.

## 5. Where a person checks the AI

- The owner approves every label before a show goes online. Sharing stays locked until all are approved.
- Every red flag must be removed or confirmed by the owner.
- AI first guesses for blank fields stay private and marked until the owner confirms each one.
- The tool never states that a work is authentic or what it is worth, even if asked.
- Claims typed into the notes (for example "say this was exhibited at MoMA") are still flagged.
- Recommendations only come from things their owners made public, and a member's taste is never shown to anyone else.
- The AI can only pick from a list code made, and any reason that invents a fact, a price or a claim of fame is replaced by a plain one.

## 6. What one run costs

- **Cost per run:** The Dec 7 baseline comparison cost approximately $0.0008 total for two GPT-4o-mini drafts on four sample works. The log records a combined charge. A separate cost for one LawHa run is still pending.
- **How you measured it:** On Dec 7, we ran `real_checks.py` using GPT-4o-mini on the same four sample artworks for both the plain chatbot and LawHa. The test log records approximately $0.0008 for the two drafts combined. It does not report a separate charge for the LawHa draft.
- **Estimate behind the guess** (Claude Sonnet at $2 per million input tokens and $10 per million output tokens, checked Dec 3):

| Item | Per show | 50 users × 2 shows = 100 shows |
|---|---|---|
| AI input (12 artwork + 12 paperwork images ≈ 1.6k tokens each, prompts ≈ 5k, ×2 regenerations ≈ 110k) | $0.22 | $22 |
| AI output (labels + statement ≈ 4.4k tokens, ×2 ≈ 9k) | $0.09 | $9 |
| **AI total** | **≈ $0.31** | **≈ $31 / month** |
| For You [GUESS: a cheap model, about 3k tokens per refresh, 50 users × 20 refreshes] | | ≈ $1–3 |
| Hosting: app [GUESS: free tier], product page on GitHub Pages (free) | | $0 |
| Hosting if it outgrows free tiers [GUESS: small paid host + private image storage] | | ≈ $25–45 |
| **Total** | | **≈ $30–80 / month, about $0.60–1.60 per user** |

Collectors' photos and receipts are private: real use needs private storage and deletion on request.

## 7. Your first 50 users

We’ll invite 15 collectors and art students through our NYU and New York circles. We’ll ask five emerging artists to invite three collectors each, reaching another 15. We’ll demo LawHa at student shows and open studios to reach 10 more people, then ask two small galleries to share it with five first-time buyers each. We’ll track sign-ups by referral source and count each person once toward our goal of 50.
1. Young collectors in our own circles at NYU and in New York, and their friends: 10–15.
2. Upcoming artists we know, who each bring a few of their early collectors: 10–15.
3. Student and emerging-artist shows and open studios, where new collectors already go: 10.
4. Two or three small galleries that show emerging artists and offer LawHa to first-time buyers: 10.
5. Later, a professional curator who collects, whom Safi knows, for credibility and introductions.

## 8. Not building (yet)

- Appraisal, valuation or authentication of any kind
- A marketplace or selling works
- Research into artists from outside sources
- Messaging between members beyond Inner Circle requests

## 9. Riskiest assumption

That the AI can tell what a young collector is into from a few lines and a handful of works, well enough that For You feels right rather than random. Test this first: two collectors each rate 6 recommendations as "I'd look at this" or not.
