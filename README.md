![Van Winkle. Wake up the answers you’ve already written.](docs/cover.jpg)

# Van Winkle

Wakes up the answers you've already written. Free, and it lives in Claude.

Van Winkle fills in RFPs, security questionnaires and vendor assessments from your own past answers and policies, in the customer's own file.

- **Their file, still their file.** Answers go into the original Excel, Word or CSV. Dropdowns, formulas, colors and layout stay, and the script reads the file back to check.
- **Every answer has a source.** A number, date or certification that isn't in the source is refused or flagged, not smoothed over.
- **What nobody knows goes to a person.** Each colleague gets a small Excel sheet with only their questions, and needs no Claude, account or seat. What they write back is read again before it goes out.
- **Old answers don't pass as new.** Each has a date. After 12 months, or when a certificate runs out, it has to be checked again. Change a policy, and the answers that cite it are held back until someone looks.
- **No other customer's name.** It checks for the names of the customers it knows before an answer is saved. An answer about one customer, such as their price, is marked as theirs and left for a person.
- **Leaving Loopio or Responsive?** One step brings in the whole library export: answers, other wordings, topics, owners and the date each was last reviewed. Lists, bold and links come along. Attachments, tables and pictures stay behind, and it says which columns it left. One step takes it all out again as Excel, CSV or JSON.

## Install

In Claude Code:

```
/plugin marketplace add MarkLernReBar/van-winkle
/plugin install van-winkle@van-winkle
```

Then say **"set up Van Winkle"** and hand over two or three questionnaires you've already answered. Then: "answer this one".

## Before you answer: should you bid?

Give Claude a long RFP and ask "should we bid on this?" It lists what the RFP asks for in the buyer's own words, with the section each came from, and checks it against your library. You get a page with the days left, the musts you don't meet or can't show yet, where the points are and what to ask the buyer, and an Excel sheet your team can fill in and hand back. Claude says what it would do and why, but not your chance of winning, which nobody can know. One of you decides, and that is written down. If you bid, the list shows what your answers cover.

**It doesn't find everything.** A separate Claude marked the requirements in five public tenders, two of them only in part, before the script had seen any. It found 279 of 325 (86%), from 76% in the worst to 93% in the best, and about a third of what it listed wasn't a requirement. It has been improved since. Claude sorts the list and reads what the script passed over, but someone on your team should still read the RFP.

## One link instead of sheets

Say "share it with the team" and Claude puts the questionnaire on a private page. Each colleague sees their own questions first, with our draft and where it came from, and answers, confirms or passes them on, from a phone or a computer. An answer typed on a bad connection is kept and sent later. The approver you choose approves there, with their own sign-in. What they write reaches your files the next time you ask Claude to fetch it, not by itself.

It needs a Claude plan with colleagues on it, such as Team or Enterprise: people outside your organization can't answer there. Everyone you share it with can read every question, draft and answer on it. Your library, its private notes and the names of other customers it knows stay out. Delete the page and its data goes too. Without such a plan, or for one person outside it, the Excel sheets still work.

## What it works with

- **Questionnaires:** .xlsx, .xlsm, .docx and .csv, with dropdowns, tick boxes, or a column each for Yes, No and N/A. A Google Sheet or Doc works once downloaded as Excel or Word. PDFs and portals: Claude copies the questions and you paste the answers.
- **Whatever Claude is connected to.** With a drive, mail or chat connector, Claude can look there for past questionnaires and draft the messages to colleagues.
- **Size:** tried with 5,000 answers and a 1,000-question form. Most steps take a second or two; filling in a form of that size from past answers took about ten.
- **More than one person:** two people can save to the same folder at once on one computer or a shared drive. In a synced folder such as Dropbox, take turns: it warns about second copies and can merge the library. A crash in the middle of a save leaves the library as it was.

## What it doesn't do

It doesn't log in to portals such as Ariba, Whistic or OneTrust: it prepares the answers to paste. It doesn't read .xls files or open locked ones. In a long RFP, pricing, signatures, resumes and attachments are yours to do, and it lists the blanks it left.

It checks numbers, dates and names against the source. Only a person can catch an answer whose numbers and names are real but used wrongly: true of another product or case, promising more than the source does, or answering a different question. When a helper wrote 30 subtly wrong answers it hadn't been built for, it stopped or flagged 19. So a person approves before anything goes out.

**The look of an answer.** Paragraphs, bullets, numbered lists, bold and links are read from the Word files you answered before, and from an export of another tool, and arrive in the customer's Word file as real ones, in that file's own font. In Excel they become plain text, with the address of a link behind its words. Tables, pictures, italics and colors inside an answer are not kept.

## This is a beta

What has been tried, so you know what you're trusting:

- **Fresh Claudes, made-up company.** Four sessions that had never seen the plugin answered 123 reworded and trick questions, from libraries of 40 to 2,098 answers. Of the 98 with a past answer, 94 came out right and on 4 they were cautious and left something for a colleague. All 25 with no answer on file were left blank. Nothing was invented. The two larger runs used the same 36 questions. We wrote the questions and the answer key.
- **More than 50 public questionnaire files,** among them HECVATs and five editions of the CAIQ; 23 are sample forms from one open source project. Some layouts it hadn't seen were read wrongly at first, and those we know of are fixed, except tables inside tables, which it leaves alone, and "tick all that apply", where it ticks one.
- **A 39-page county RFP and a 600-answer move from Loopio,** both made up by us and run twice from start to finish by fresh Claudes. In the last Loopio run all 75 answers were right. In the last RFP run, 118 were filled in and five were wrong or had nothing behind them, mostly colleagues' short replies used as they were. The script now stops replies like those, but it won't stop all of them.
- **Damage.** Thousands of deliberately broken files, and saves killed halfway. None crashed it or lost an answer.

What hasn't:

- The live page with real colleagues. It was tested with three made-up people at once in a browser, against a stand-in for the database, and in Claude's own page preview, one person at a time.
- A questionnaire a customer actually sent, start to finish.
- The finished files opened in Microsoft Excel or Word. They were checked with LibreOffice and by reading them back.
- A real export from Loopio or Responsive. The import follows the columns in Loopio's help pages and connector, and descriptions of Responsive's export, tested on files made to match.
- A person using it on Windows. The automated tests pass there, and on Mac and Linux.

Check every answer before it goes out, and [open an issue](https://github.com/MarkLernReBar/van-winkle/issues) when it gets one wrong. Please don't paste a customer's questionnaire there.

## Your data

Everything is plain text in one folder of yours. The scripts use Python's standard library, make no network connections and read no passwords. Claude itself reads the questionnaire and the answers, as with anything else you give it. The library holds what you told customers about your security: share the folder with care. `forget` erases a questionnaire for good.

MIT license. Not affiliated with any of the products named here.

## Other Claude plugins in this suite

Five free plugins that replace everyday business software inside Claude. Every fact links to its source and people make the decisions.

| Plugin | What it replaces |
| --- | --- |
| [Horseman CRM](https://github.com/MarkLernReBar/horseman-crm) | Headless CRM with quote-linked deal updates and undo |
| [Ichabod](https://github.com/MarkLernReBar/ichabod) | Sales call analysis, deal risk, and coaching tied to transcript quotes |
| [Van Tassel](https://github.com/MarkLernReBar/van-tassel) | Hiring, blind application review, and mobile interview scorecards |
| **Van Winkle** (this repo) | RFP and security questionnaire answers inside the customer's Excel or Word file |
| [Tarry](https://github.com/MarkLernReBar/tarry) | Project scheduling that forecasts finish dates and cascade delays |
