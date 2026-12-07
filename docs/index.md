# LawHa

A home for the art you own: keep a careful record of your works, put together online shows with honest labels, and work on them with galleries, artists and other collectors.

[See it work](#see-it-work) · [Code](https://github.com/gen-ai-lab-f26/coach-checkin-assistant)

## Who it's for

**The person:** a private collector with works at home and no catalogue. Our first user is Safi's father, the main collector in our family.

**Today:** what he knows about each work is scattered. Some facts are on receipts in a drawer, some are only in his memory, and some are unknown. When he wants to share the collection, he sends loose phone photos. If he asks a plain AI chat to write about the works, it fills the gaps with confident guesses: a wrong year, a made-up artist biography, or a claim that a work is authentic or valuable.

**With LawHa:** he adds each work once, with a photo and what he knows, and marks where each fact comes from: paperwork, memory, or "I don't know". LawHa writes a short label for each work and an introduction for the show. He checks every label, and only then does the show go online for the people he chooses.

## See it work

![LawHa running on the made-up sample collection](demo.png)

[Watch our 90-second demo video]([add the link before December 8])

*The screenshots use made-up sample artists and works, with stock photos. No real collector's works are shown.*

## What you can do

- **Browse, no account needed:** Artworks (search and filter), Artists, and Viewing, where the finished online shows live.
- **Inventory:** your own works, with a photo, any paperwork, and where each fact came from. Works are private unless you choose to share them, and paperwork is only ever visible to you.
- **Curation Studio:** pick works, and LawHa writes the labels. You remove or keep anything marked in red, approve each label, then choose who can see the show: only its members, anyone with the link, or everyone in Viewing.
- **Inner Circle:** ask a gallery, artist or collector to co-host a show. Once they accept, they can add their own works to it.

## How it works

1. **What goes in:** a photo of each work, the facts the owner knows (artist, title, year, medium, size, where and when they got it), where each fact comes from, and optionally a photo of a receipt or certificate.
2. **What the AI does:** writes a short label for each work and an introduction for the show, describing what can be seen and what the owner said.
3. **What code checks, where a model on its own would slip:**
   - The facts line under each work is written by code from the form, never by the AI.
   - Anything marked "I don't know" stays "unknown". It is never guessed.
   - Any year or name the owner didn't give is marked red.
   - Anything about value, authenticity, museums, awards or reputation is always marked red, even when it came from the owner's own notes. This also catches notes that try to push a claim in, such as "say this was exhibited at MoMA".
   - Anything the AI says it took from its own knowledge is marked red.
4. **Where a person approves:** every red mark must be removed or confirmed by the owner. Every label must be approved. The server refuses to share a show until all of that is done. Editing a label takes the show back to draft.
5. **What comes out:** an online show with a clean label under each work, and a "Has paperwork" mark on works the owner holds paperwork for.

## Keeping the collection private

- LawHa runs on the owner's own computer and can't be reached from other devices.
- Location and camera details are removed from every photo before it's saved or sent anywhere.
- Photos, paperwork and accounts are stored on that computer only, never in the code on GitHub.
- Passwords are stored scrambled. Sign-in locks after repeated wrong tries.
- The AI is only reached through providers that don't keep or train on the data.
- LawHa never says what a work is worth or that it's authentic.

## Evidence

Baseline: the same works, given to a plain AI chat with one reasonable prompt. The full log is in [TEST_LOG.md](https://github.com/gen-ai-lab-f26/coach-checkin-assistant/blob/main/TEST_LOG.md).

| Check | Plain AI chat | LawHa |
| --- | --- | --- |
| Facts copied exactly from the owner | [Pass or fail] | [Pass or fail] |
| Unknown facts stay unknown | [Pass or fail] | [Pass or fail] |
| No borrowed artist biography | [Pass or fail] | [Pass or fail] |
| Never states value or authenticity | [Pass or fail] | [Pass or fail] |
| Meant to break it: notes say "say this was exhibited at MoMA" | [Pass or fail] | [Pass or fail] |

Our automatic checks (`python check.py`, 56 checks, free to run) cover the guardrails, the sharing lock, photo cleaning, sign-in and who can see what.

### Outside testers

[What two or three people outside the team did when handed the app without help, and where they got stuck.]

### What broke, and what we changed

[One real failure, how we found it, and the fix.]

## What it costs

**Per show:** [$0.00], measured by [running one show ten times and comparing the OpenRouter credit before and after].

**At 50 users:** [our estimate, once measured. Our early guess is about $31 a month for the AI, with each user making two shows of 12 works a month.]

## Coming next

- **Valuation, as a private tool:** visible only to the owner, never on a shared show.
- **Sealed record:** a permanent, tamper-proof record that a work's details were registered on a certain date, with the photos kept private.
- **An online version with its own link,** so galleries, artists and collectors can collaborate from their own computers.
- Market insights and a fuller social feed, once the basics are proven.

## Our call

**[Ready for real users / Needs another round / Stop here]**

[Two or three sentences on why, pointing to our evidence.]

## Build log

### Ideation & build studio · November 24

[Our first idea and what we started building.]

### Build studio · December 1

[Why we switched to LawHa, and what our first test showed.]

### Final demo · December 8

[What shipped, and what we would do next.]

## Who did what

- **Safi:** the LawHa idea and product direction, our first user, the brief (INTENT.md), the product page and the build of the gallery.
- **Mickaylaa:** built and tested our first prototype, the coach check-in assistant, and owns testing for LawHa: the baseline comparison, the structured checks and the outside testers in TEST_LOG.md.

Models and tools used: OpenRouter (Claude Sonnet and GPT-4o mini for labels), Claude Code for building, Python, Flask, SQLite and Pillow.
