![Van Winkle. Wake up the answers you’ve already written.](docs/cover.jpg)

# Van Winkle

Wakes up the answers you've already written. Free, and it lives in Claude.

Van Winkle fills in RFPs, security questionnaires and vendor assessments from your own past answers and policies, in the customer's own file.

- **Their file, still their file.** Answers go into the original Excel, Word or CSV. Dropdowns, formulas, colors and layout stay, and the script reads the file back to check.
- **Every answer has a source.** A number, date or certification that isn't in the source is refused, not smoothed over.
- **What nobody knows goes to a person.** Each colleague gets a small Excel sheet with only their questions, and needs no Claude, account or seat. The same goes for whoever approves.
- **Old answers don't pass as new.** Each has a date. After 12 months, or when a certificate runs out, it has to be checked again.
- **No other customer's name.** Names of the customers it knows are taken out when an answer is learned and checked for before one is saved.
- **Leaving Loopio or Responsive?** One step brings in the whole library export: answers, other wordings, topics, owners and the date each was last reviewed. One step takes it all out again as Excel, CSV or JSON.

## Install

In Claude Code:

```
/plugin marketplace add MarkLernReBar/van-winkle
/plugin install van-winkle@van-winkle
```

Then say **"set up Van Winkle"** and hand over two or three questionnaires you've already answered. Then: "answer this one".

## Before you answer: should you bid?

Give Claude a long RFP and ask "should we bid on this?" It lists what the RFP asks for in the buyer's own words, with the section each came from, and checks it against your library. You get a page with the days left, the musts you don't meet or can't show yet, where the points are and what to ask the buyer, and an Excel sheet your team can fill in and hand back. Claude says what it would do and why, but not your chance of winning, which nobody can know. One of you decides, and that is written down. If you bid, the list shows what your answers cover.

**It doesn't find everything.** We marked the requirements by hand in five public tenders, two of them only in part, before the script had seen any. It found 279 of 325 (86%), from 76% in the worst to 93% in the best, and about a third of what it listed wasn't a requirement. It has been improved since. Claude sorts the list and reads what the script passed over, but someone on your team should still read the RFP.

## One link instead of sheets

Say "share it with the team" and Claude puts the questionnaire on a private page. Each colleague sees their own questions first, with our draft and where it came from, and answers, confirms or passes them on, from a phone or a computer. An answer typed on a bad connection is kept and sent later. The approver you choose approves there, with their own sign-in. What they write reaches your files the next time you ask Claude to fetch it, not by itself.

It needs a Claude plan with colleagues on it, such as Team or Enterprise: people outside your organization can't answer there. Everyone you share it with can read every question, draft and answer on it. Your library, its private notes and the names of other customers it knows stay out. Delete the page and its data goes too. Without such a plan, or for one person outside it, the Excel sheets still work.

## What it works with

- **Questionnaires:** .xlsx, .xlsm, .docx and .csv, with dropdowns, tick boxes, or a column each for Yes, No and N/A. A Google Sheet or Doc works once downloaded as Excel or Word. PDFs and portals: Claude copies the questions and you paste the answers.
- **Whatever Claude is connected to.** With a drive, mail or chat connector, Claude can look there for past questionnaires and draft the messages to colleagues.
- **Size:** tried with 5,000 answers and a 1,000-question form. Every step took under five seconds.
- **More than one person:** two people can save to the same folder at once. A crash in the middle of a save leaves the library as it was.

## What it doesn't do

It doesn't log in to portals such as Ariba, Whistic or OneTrust: it prepares the answers to paste. It doesn't read .xls files or open locked ones. It checks numbers, dates and names against the source, but not whether an ordinary sentence is true, so a person approves before anything goes out.

## This is a beta

What has been tried, so you know what you're trusting:

- **Fresh Claudes, made-up company.** Four sessions that had never seen the plugin answered 123 reworded and trick questions, from libraries of 40 to 2,098 answers. Of the 98 with a past answer, 94 came out right and on 4 they were cautious and left something for a colleague. All 25 with no answer on file were left blank. Nothing was invented. The two larger runs used the same 36 questions. We wrote the questions and the answer key.
- **32 public questionnaire files,** among them a HECVAT and five editions of the CAIQ; 23 are sample forms from one open source project. 29 were filled in and compared with the original: every answer was in its place and nothing else had changed.
- **Damage.** Thousands of deliberately broken files, and saves killed halfway. None crashed it or lost an answer.

What hasn't:

- The live page with real colleagues. It was tested with three made-up people at once in a browser, against a stand-in for the database, and in Claude's own page preview, one person at a time.
- A questionnaire a customer actually sent, start to finish.
- The finished files opened in Microsoft Excel or Word. They were checked with LibreOffice and by reading them back.
- A real export from Loopio or Responsive. The import follows the columns in Loopio's help pages and connector, and descriptions of Responsive's export, tested on files made to match.
- A person using it on Windows. The automated tests pass there, and on Mac and Linux.

Check every answer before it goes out, and [open an issue](https://github.com/MarkLernReBar/van-winkle/issues) when it gets one wrong. Please don't paste a customer's questionnaire there.

## Your data

Everything is plain text in one folder of yours. The scripts use Python's standard library, make no network connections and read no passwords. The library holds what you told customers about your security: share the folder with care. `forget` erases a questionnaire for good.

MIT license. Not affiliated with any of the products named here.
