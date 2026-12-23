---
name: library
description: >
  Keeps the answer library true: finds answers that are out of date or disagree, gets them checked by the
  right person, retires dead ones, and replaces changed policies. Use when the user says "clean up our
  answers", "what's out of date", "we changed our", "our SOC 2 was renewed", "stop saying", "update the
  answer about", "add this policy", or wants a regular review of the library.
---

# Library

`V` is `python3 "${CLAUDE_PLUGIN_ROOT}/scripts/answers.py" --dir <folder with vanwinkle.json>`.

`V upkeep` lists what disagrees, what is out of date and what will be soon. An answer is good for 12 months from the day it was last sent or checked, or to its `--until` date.

**Work it in this order:** disagreements, then out-of-date answers that come up often, then the rest. Group them by the person who would know and write that person one message, each answer quoted, asking "still true?". Never check an answer yourself: only a person can say it is still true.

- Still true: `V fresh A12 --by "Priya Nair" --until 2027-06-30`
- Changed: `V add --q "same question" --a "new answer" --pick Yes --by "Priya Nair"`. The old one stays in `V history A12`.
- Dead: `V retire A12 --why "Left the Dallas data center in October"`. `restore` brings it back.
- A new version of a document: `V doc new.docx --title "exactly the same title" --on 2027-01-10`.

**When a fact changes** ("our SOC 2 was renewed", "we moved to Azure"), it is rarely in one place. `V find` it under every name it goes by, show the user the whole list, and change them together. Check open questionnaires too: `V status`.

**Never say that again**: `V config never '["unlimited liability", "guarantee"]'`, with the whole list.

**Regular review.** Offer a monthly scheduled task: run `upkeep`, draft the messages, report only what needs someone. It must name the folder. Unattended, it changes nothing.
