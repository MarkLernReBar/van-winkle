---
name: start
description: >
  Sets up Van Winkle: turns questionnaires and RFPs the user has already answered, plus their policies,
  into a library of answers. Use when the user says "set up Van Winkle", "build my answer library",
  "replace Loopio", "move off Responsive or RFPIO", "import our past RFPs", or has just installed it
  and has no answers folder yet.
---

# Start

Get from nothing to a library that can answer the next questionnaire. Two or three past questionnaires are enough to begin. If the user already has a new one in hand, do the least of this that lets you start on it.

`V` is `python3 "${CLAUDE_PLUGIN_ROOT}/scripts/answers.py" --dir <folder>`.

1. **Where it lives.** A folder that stays, one the user has connected or is working in, in a subfolder called `answers`. Look for a `vanwinkle.json` first; if there is one, use it.
   Nowhere lasting to write? Say plainly that the library will vanish with this conversation, and that connecting a folder fixes it.
2. `V init --name "Acme"`. The company's own name, as customers write it.
3. **Past questionnaires**, newest first. Ask for the finished files, or look in a connected drive. For each one:
   - `V learn past.xlsx --customer "Harborline Freight Lines" --alias "Harbor" --on 2026-08-10 --look` shows what it would take. `--on` is the day it was sent: ask or look it up, never guess, because old answers are treated with suspicion. Only know the month? `--on 2026-08` counts from the 1st.
   - Wrong columns? `V look past.xlsx` prints the cells. Then say where things are: `--map "Security:q=B,choice=C,text=D,id=A,rows=5-80"`, or `--map "Cover:skip"`.
   - Run it again without `--look`. It swaps the customer's name for `{customer}`. Give every short form of the name as an `--alias`, so it never turns up in someone else's answers.
4. **Documents**: security policies, SOC 2 summary, insurance certificate, product sheet, standard proposal text.
   `V doc policy.docx --title "Incident response policy" --on 2026-05-01 --until 2027-05-01`. `--until` is for anything that expires. For a PDF, save its words exactly as written to a .txt file, with a blank line between paragraphs, then add that.
5. **Who knows what.** `V config people '[{"name": "Priya Nair", "email": "priya@example.com", "knows": "security, privacy"}]'`. Take it from what you can see and confirm it in one line.
6. **Show them.** `V upkeep`. Lead with what they didn't know: answers that disagree with each other, answers out of date, certificates about to expire. Then `V view` and share the page. If a new questionnaire is already waiting, answer that first and do this after. It names their customers, so it is for their team only.

**Coming from Loopio or Responsive?** Have them export the library to Excel or CSV before the contract ends, and `learn` it like any questionnaire, with `--customer "Loopio library"` and the export date. If the export has a last-reviewed date per answer, split it by year first and learn each part with its own date, so old answers don't look new.

Other settings: `never` (words that must not appear in an answer), `may_name` (customers who agreed to be named), `review_months` (12 by default), `voice` (a line on how they write; follow it when drafting).

Then offer the next step: "Send me the next questionnaire as it comes."
