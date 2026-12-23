![Van Winkle. Wake up the answers you’ve already written.](docs/cover.jpg)

# Van Winkle

Wakes up the answers you've already written. Free, and it lives in Claude.

Van Winkle fills in RFPs, security questionnaires and vendor assessments from your own past answers and policies, in the customer's own file.

- **Their file, still their file.** Answers go into the original Excel, Word or CSV. Dropdowns, formulas, colors and layout stay, and the script reads the file back to check.
- **Every answer has a source.** A number, date or certification that isn't in the source is refused, not smoothed over.
- **What nobody knows goes to a person.** Each colleague gets a small Excel sheet with only their questions, and needs no Claude, account or seat. The same goes for whoever approves.
- **Old answers don't pass as new.** Each has a date. After 12 months, or when a certificate runs out, it has to be checked again.
- **No other customer's name.** Names are taken out when an answer is learned and checked for before one is saved.

## Install

In Claude Code:

```
/plugin marketplace add MarkLernReBar/van-winkle
/plugin install van-winkle@van-winkle
```

Then say **"set up Van Winkle"** and hand over two or three questionnaires you've already answered. Then: "answer this one".

## What it doesn't do

It doesn't log in to portals such as Ariba, Whistic or OneTrust: it prepares the answers to paste. It doesn't read .xls files or open locked ones. It checks numbers, dates and names against the source, but not whether an ordinary sentence is true, so a person approves before anything goes out.

## This is a beta

What has been tried, so you know what you're trusting:

- **Fresh Claudes, made-up company.** Two sessions that had never seen the plugin filled in 51 reworded and trick questions. 40 of the 42 with a past answer came out as expected; on the other two they were cautious and left something for a colleague to confirm. All 9 with no answer on file were left blank. Nothing was invented. We wrote both the questions and the answer key.
- **Two real published forms,** a completed HECVAT and a CAIQ-Lite. All their questions were found. The HECVAT was blanked and refilled from its own past answers, and read back.

What hasn't:

- A questionnaire a customer actually sent, start to finish.
- The finished files opened in Microsoft Excel or Word. They were checked with LibreOffice and by reading them back.
- Exports from Loopio or Responsive. Spreadsheets should work like any other; nobody has tried one.
- A person using it on Windows. The automated tests pass there, and on Mac and Linux.

Check every answer before it goes out, and [open an issue](https://github.com/MarkLernReBar/van-winkle/issues) when it gets one wrong. Please don't paste a customer's questionnaire there.

## Your data

Everything is plain text in one folder of yours. The scripts use Python's standard library, make no network connections and read no passwords. The library holds what you told customers about your security: share the folder with care. `forget` erases a questionnaire for good.

MIT license. Not affiliated with any of the products named here.
