"""Before anyone answers a long RFP: everything it asks for, whether we can show it, and what a person needs to decide to bid.

The words of the RFP are found by this script, sorted by Claude, and never changed by either. It lives in the same
job folder as the questionnaire: jobs/<name>/bid.json, and the RFP's own files in jobs/<name>/rfp/."""
import collections, html, json, os, re, shutil, unicodedata
from datetime import date
import files
from files import Bad

A = None  # answers.py, which runs this
KINDS = {"gate": "Miss one and you are out", "submit": "How to hand it in", "work": "The work", "terms": "Contract terms", "score": "What earns points"}
NEEDS = ("gate", "work", "terms")
MEETS = ("yes", "partly", "no", "unknown")

# --- reading an RFP: blocks of text, each with its place ---

LI = re.compile(r"^(?:[-•·●▪◦*○■□☐☑➢✓–]|[A-Z]{1,4}[ -]?\d{1,3}(?=\s+[A-Z])|\(?[a-zA-Z][.)]|\(?\d{1,2}[.)]|\(?[ivxIVX]{1,5}[.)]{1,2})\s+(?=\S)")
MODAL = re.compile(r"\b(shall|must|will|should|may|is|are|has|have|can)\b", re.I)
NUMBERED = re.compile(r"^(?:(section|sec|article|part|appendix|attachment|exhibit|schedule|annex|chapter|volume|tab|form)\b\.?\s*)?((?:[A-Z]{1,3}[-.])?\d{1,3}(?:\.\d{1,3})*|[A-Z](?:\.\d{1,3})*|[IVXL]+|one|two|three|four|five|six|seven|eight|nine|ten|eleven|twelve)(?:[.):]+|(?=\s|$))\s*[-–—:]*\s*(.*)$", re.I)
OWN = re.compile(r"^((?:[A-Z]{1,3}[-.])?\d{1,3}(?:\.\d{1,3})+)[.)]?\s")


def tidy(s):
    return " ".join(str(s).replace("\xa0", " ").replace("\u200b", "").split())


def norm(s):
    """For comparing words with the RFP: the same letters, whatever the quotes, dashes, spaces and table lines."""
    s = unicodedata.normalize("NFKC", str(s))
    s = re.sub("[‘’‚′`]", "'", re.sub("[“”„″]", '"', re.sub("[‐‑‒–—―−]", "-", s)))
    return " ".join(re.sub(r"[|•·●▪◦○■➢\u00ad\u200b]", " ", s).split())


def heading(t):
    """(depth, number, title) when a line of plain text is a heading."""
    n = len(t.split())
    if not t or n > 16 or len(t) > 130 or re.search(r"[.;,]$", t) and not re.fullmatch(r"[\d.]+", t.split()[0]):
        return None
    m = NUMBERED.match(t)
    m = m if m and (m[1] or re.search(r"\d", m[2]) or re.match(r"\w+[.):]", t)) else None
    caps = t.upper() == t and sum(c.isalpha() for c in t) > 3
    if caps and re.search(r"\b(SHALL|MUST|WILL|SHOULD|REQUIRED TO|SUBJECT TO)\b", t) or re.search(r"__|:$", t) and not (m and m[1]):
        return None
    if m and (m[1] and m[2] or re.search(r"\d\.\d", m[2]) or caps and m[3]):
        if not m[1] and (not m[3] or not (m[3][0].isupper() or m[3][0] in "\"“") or not caps and (n > 12 or re.search(r"\b(shall|must|will|should)\b", t))):
            return None
        if m[1] and not caps and (m[3][:1].islower() or n > 12 or re.search(r"\b(shall|must|will|should|is|are)\b", m[3])):
            return None
        return (1 + m[2].count(".") - m[2].endswith(".0") if not (m[1] or "").lower().startswith(("app", "att", "exh", "sch")) else 1), m[2], m[3] or t
    if caps and n <= 12 and not re.search(r"[|_$]|\d{4,}", t) and not LI.match(t) and not re.search(DATE, t, re.I):
        return 9, "", t
    return None


def alone(lines, k):
    """"2. Minimum Qualifications" after a blank line and with text below it: a heading, and not one of a list."""
    title = lambda t: re.fullmatch(r"(\d{1,2})(?:\.\s*|\s+(?=\S+ \S))([A-Z][^.:;,?!|]*[^\s\d])", t or "")
    m, near = title(tidy(lines[k][2])), next((l for _, _, l in lines[k + 1:] if l and l.strip()), "")
    before = next((l for _, _, l in reversed(lines[max(0, k - 9):k]) if l and l.strip()), "")
    if m and len(m[2].split()) < 9 and not title(tidy(before)) and k + 1 < len(lines) and (not (lines[k + 1][2] or "").strip() or re.match(r"[A-Z]", near.strip()) and not 1 < len(near.split()) < 9) and not title(tidy(near)) and all(w[0].isupper() or w in "a an and by for from in of on or the to with".split() for w in re.findall(r"[^\W\d_][\w'’-]*", m[2])):
        return 1, m[1], m[2]


def from_text(raw, md):
    """Blocks of a text or Markdown file. Text that came out of a PDF has its lines broken and its page headers repeated."""
    lines, page = [], 0
    raw = raw.replace("\r\n", "\n").replace("\r", "\n")
    if md:
        rows = lambda m: "\n" * m[0].count("\n")
        raw = re.sub(r"<!--.*?-->|!\[[^\]]*\]\([^)]*\)", rows, raw, flags=re.S)
        raw = re.sub(r"</t[dh]>\s*<t[dh][^>]*>", lambda m: " | " + rows(m), raw, flags=re.I)
        raw = re.sub(r"</?(?:a|p|div|center|table|thead|tbody|tr|td|th|strong|em|b|i|u|span|small|sup|sub|font|ul|ol|li|h\d)\b[^<>]*>", "", raw, flags=re.I)
        raw = re.sub(r"<br\s*/?>", " ", raw, flags=re.I)
        raw = re.sub(r"\[([^\]]+)\]\((#?)[^)\s]*\)", lambda m: "" if m[2] and re.search(r"\d", m[1]) and len(m[1]) > 14 else m[1], raw)
        raw = re.sub(r"\\([^\w\s])", r"\1", re.sub(r"\\$", "", html.unescape(raw), flags=re.M))
        raw = re.sub(r"(?<!\w)(\*{1,3}|__)(?=\S)|(?<=\S)(\*{1,3}|__)(?!\w)", "", raw)
    for n, l in enumerate(raw.split("\n"), 1):
        while "\f" in l:
            page, l = max(page, 1) + 1, l.replace("\f", "", 1)
        if re.fullmatch(r"\s{20,}\d{1,3}\s*", l):  # a page number alone at the foot
            lines.append((n, page, None))
            continue
        m = re.fullmatch(r"\W*(?:page|pg\.?)\s*\|?\s*(\d+)(?:\s*(?:of|/)\s*\d+)?\W*", l.strip(), re.I) or re.fullmatch(r"(\d+)\s*\|\s*p\s?a\s?g\s?e", l.strip(), re.I)
        if m:
            page = int(m[1]) if re.match(r"\[|\W*[-=<\[]{2}", l.strip()) or not page else page
            lines.append((n, page, None))  # not a paragraph's end, only a page's
            continue
        lines.append((n, page, l.rstrip()))
    pages, aside = {}, {}
    for k, (_, p, l) in enumerate(lines):
        if l and l.strip():
            pages.setdefault(p, []).append(k)
    if len(pages) > 3:  # what stands at the top or the foot of half the pages is no part of the text
        same = lambda k: re.sub(r"\d+", "#", tidy(lines[k][2]))
        edge = [k for K in pages.values() for k in set(K[:4] + K[-4:]) if re.search(r"[^\W\d_]{3}", lines[k][2])]
        many = collections.Counter(t for _, t in {(lines[k][1], same(k)) for k in edge})
        for k in sorted(k for k in edge if many[same(k)] >= max(4, len(pages) / 2)):
            aside.setdefault(same(k), {"t": tidy(lines[k][2]), "at": f"line {lines[k][0]}", "page": lines[k][1], "aside": True})
            lines[k] = (*lines[k][:2], None)
    out, cur = [], None
    gap = turned = False
    width = sorted(len(l) for _, _, l in lines if l and l.strip())
    width, last = width[int(len(width) * .8)] if width else 80, 0
    full = [k for k, (_, _, l) in enumerate(lines[:-1]) if l and len(l) > width * .8]
    loose = sum(not (lines[k + 1][2] or "").strip() for k in full) > len(full) / 2  # a blank after every line, not only after paragraphs

    def add(n, p, t, **kv):
        out.append({"t": t, "at": f"line {n}", "page": p, **kv})
        return out[-1]

    for k, (n, p, l) in enumerate(lines):
        if l is None:
            turned = True
            continue
        t = tidy(l)
        if not t:
            gap = True
            continue
        if re.search(r"(?:\.\s?){5,}\s*\d*$|\t\d+$", l) or re.fullmatch(r"[-=_*~#\s.|:]+", t):
            if re.search(r"[^\W\d_]{3}", t):  # a line of the table of contents, or a price list drawn with dots
                aside[t] = {"t": t, "at": f"line {n}", "page": p, "aside": True}
            if not (md and "|" in t):
                cur, gap, turned = None, False, False
            continue
        m = md and re.match(r"\s{0,3}(#{1,6})\s+(.*?)\s*#*$", l)
        if m:
            h = heading(tidy(m[2])) or NUMBERED.match(tidy(m[2])) and re.search(r"\d", tidy(m[2])[:14]) and heading(re.sub(r"[.;,]$", "", tidy(m[2])))
            out.append({"t": tidy(m[2]), "h": len(m[1]), "num": h[1] if h else "", "title": h[2] if h else tidy(m[2]), "at": f"line {n}", "page": p})
            cur, gap, turned = None, False, False
            continue
        if "|" in l and (md or re.search(r"\S\s+\|\s+\S", l)):
            cells = [c.strip() for c in t.strip("| ").split("|")]
            first = not (cur and cur.get("cells"))
            cur = add(n, p, " | ".join(c for c in cells if c), cells=cells, head=titles(cells) if first else cur["head"])
            gap = turned = False
            continue
        s, tab = LI.match(t), not md and len(re.findall(r"\S\s{4,}(?=\S)", l)) > 1
        h = None if md else heading(t) or (gap or not out) and alone(lines, k)
        if h and cur and not gap and not turned and not re.search(r"[.:;?!]$", cur["t"]) and len(cur["t"]) > width * .6 and not re.match(r"(sec|art|app|att|exh)", t, re.I) and h[0] == 9:
            h = None  # the middle of a sentence that happens to be in capitals
        if h:
            out.append({"t": t, "h": h[0], "num": h[1], "title": h[2], "at": f"line {n}", "page": p, "soft": h[0] == 9})
            cur = None
        elif cur and not cur.get("cells") and not gap and re.match(r"\(\d+\)\s+[a-z%]", t) and not re.search(r"[.:;]$", cur["t"]):
            cur["t"] += " " + t  # "two" at the end of a line, "(2) months" on the next
        elif s or tab or cur is None or cur.get("cells") or OWN.match(t) or gap and (re.search(r"[.:;?!]$", cur["t"]) or not t[0].islower() and not (last > width * .8 and loose)):
            cur = add(n, p, t, li=bool(s), **({"tab": True} if tab else {}))
        elif not md and re.search(r"[.:;?!]$", cur["t"]) and len(tidy(lines[k - 1][2] or "")) < width * .6 and t[0].isupper():
            cur = add(n, p, t, li=False)
        else:
            cur["t"] += t if re.search(r"\w-$", cur["t"]) else " " + t
        gap, turned, last = False, False, len(l)
    for b in out:
        b["t"] = re.sub(r"(\d) (st|nd|rd|th)\b", r"\1\2", b["t"])  # a raised "st" lands on a line of its own
    return out + list(aside.values())


def roman(n):
    s = ""
    for v, r in ((1000, "m"), (900, "cm"), (500, "d"), (400, "cd"), (100, "c"), (90, "xc"), (50, "l"), (40, "xl"), (10, "x"), (9, "ix"), (5, "v"), (4, "iv"), (1, "i")):
        s, n = s + r * (n // v), n % v
    return s


class Numbers:
    """Word counts its numbered headings and lists itself and doesn't write the numbers down. This counts the same way."""

    def __init__(self, f):
        self.of, self.lvl, self.styles, self.n, self.begun = {}, {}, {}, {}, set()
        get = lambda n, tag: next((v for k in [n.kid(tag)] if k is not None for x, v in k.at.items() if x.endswith(":val")), None)
        self.get = get
        if "word/numbering.xml" in f.names:
            t = files.tree(f.part("word/numbering.xml"))
            at = lambda n, a: next((v for x, v in n.at.items() if x.endswith(":" + a)), "")
            for a in t.all("abstractNum"):
                self.lvl[at(a, "abstractNumId")] = {int(at(l, "ilvl") or 0): (int(get(l, "start") or 1), get(l, "numFmt") or "decimal", get(l, "lvlText") or "") for l in a.all("lvl")}
            for x in (k for k in t.all("num")):
                self.of[at(x, "numId")] = get(x, "abstractNumId"), {int(at(o, "ilvl") or 0): int(get(o, "startOverride")) for o in x.all("lvlOverride") if (get(o, "startOverride") or "").isdigit()}
        if "word/styles.xml" in f.names:
            for s in files.tree(f.part("word/styles.xml")).all("style"):
                i = next((v for x, v in s.at.items() if x.endswith(":styleId")), "")
                self.styles[i] = (get(s, "name") or "").lower(), get(s, "basedOn"), s.kid("pPr")

    def style(self, p):
        return self.styles.get(self.get(p.kid("pPr"), "pStyle") if p.kid("pPr") is not None else None, ("",))[0]

    def look(self, p):
        """(heading level or 0, number, is it in a list) of a paragraph"""
        ppr = p.kid("pPr")
        num, lvl, depth = None, None, 0
        chain, s = [ppr] if ppr is not None else [], self.get(ppr, "pStyle") if ppr is not None else None
        for _ in range(12):
            if s not in self.styles:
                break
            name, up, sp = self.styles[s]
            m = re.match(r"heading (\d)", name)
            depth = depth or (int(m[1]) if m else 1 if name in ("title", "subtitle") else 0)
            chain += [sp] if sp is not None else []
            s = up
        for c in chain:
            o = self.get(c, "outlineLvl")
            if o and o.isdigit() and int(o) < 9 and not depth:
                depth = int(o) + 1
            n = c.kid("numPr")
            if n is not None:
                num = num if num is not None else self.get(n, "numId")
                lvl = lvl if lvl is not None else self.get(n, "ilvl")
        if num in (None, "0") or num not in self.of:
            return depth, "", False
        a, over = self.of[num]
        L = self.lvl.get(a, {})
        lvl = int(lvl or (depth - 1 if depth and depth - 1 in L else 0))
        start, fmt, text = L.get(lvl, (1, "bullet", ""))
        if num not in self.begun:
            self.begun.add(num)
            for i, v in over.items():
                self.n.pop((a, i), None)
                L = self.lvl[a] = {**L, i: (v, *L.get(i, (1, "decimal", ""))[1:])}
        self.n[a, lvl] = self.n.get((a, lvl), L.get(lvl, (1,))[0] - 1) + 1
        for k in [k for k in self.n if k[0] == a and k[1] > lvl]:
            del self.n[k]
        if fmt in ("bullet", "none"):
            return depth, "", True

        def one(m):
            i = int(m[1]) - 1
            v, how = self.n.get((a, i), L.get(i, (1,))[0]), L.get(i, (1, "decimal"))[1]
            return {"lowerLetter": lambda: chr(97 + (v - 1) % 26) * ((v - 1) // 26 + 1), "upperLetter": lambda: chr(65 + (v - 1) % 26) * ((v - 1) // 26 + 1), "lowerRoman": lambda: roman(v), "upperRoman": lambda: roman(v).upper(), "decimalZero": lambda: f"{v:02}"}.get(how, lambda: str(v))()
        return depth, re.sub(r"%(\d)", one, text).strip(), True


def from_word(f):
    num, out = Numbers(f), []
    count, toc, aside = {"p": 0, "t": 0}, [False], []

    def para(p, at, inside=False):
        count["p"] += not inside
        t = tidy(f._text(p))
        depth, n, li = num.look(p)
        for box in p.all("txbxContent"):
            u = box.up
            while u is not None and u.tag != "Fallback":
                u = u.up
            if u is None:
                for q in box.all("p"):
                    if tidy(f._text(q)):
                        out.append({"t": tidy(f._text(q)), "at": f"text box by paragraph {count['p']}", "page": 0})
        if not t:
            return
        raw = "".join("\t" if x.tag == "tab" else x.text for x in p.all("t", "tab") if x.up.tag != "tabs")
        toc[0] = bool(re.fullmatch(r"(table of )?contents:?", t, re.I)) or toc[0] and bool(re.search(r"\t\s*\d{1,3}\s*$", raw))
        if toc[0] or num.style(p).startswith("toc ") and re.search(r"\d$", t):
            aside.append({"t": tidy(raw), "at": at or f"paragraph {count['p']}", "page": 0, "aside": True})
            return
        at = at or f"paragraph {count['p']}"
        full = f"{n} {t}" if n and re.search(r"\w", n) else t
        h = heading(full)
        bold = not h and len(t.split()) <= 10 and not re.search(r"[.;,:]$|\b(?:shall|must|will|should|required to)\b|" + DATE, t, re.I) and all(r.kid("rPr") is not None and r.kid("rPr").kid("b") is not None and "0" not in r.kid("rPr").kid("b").at.values() for r in p.all("r") if tidy("".join(x.text for x in r.all("t"))))
        if not inside and (depth and len(t.split()) <= 25 or h or bold and not li):
            m = re.match(r"\W*([\w.\-]*\d[\w.\-]*|[A-Z])[.)]?$", n) if n else None
            out.append({"t": full, "h": depth or (h[0] if h else 9), "num": m[1].rstrip(".") if m else h[1] if h else "", "title": t if m else h[2] if h else t, "at": at, "page": 0, "soft": not depth and (not h or h[0] == 9)})
        else:
            out.append({"t": full, "li": li or bool(LI.match(t)), "at": at, "page": 0, **({"num": n.strip(".()")} if re.search(r"\d\.\d", n) else {})})

    def table(t):
        count["t"] += 1
        k, head = count["t"], None
        trs = [x for y in t.kids for x in ([y] if y.tag == "tr" else y.all("tr") if y.tag in ("sdt", "ins") else [])]
        for r, tr in enumerate(trs, 1):
            tcs = [c for x in tr.kids for c in ([x] if x.tag == "tc" else x.all("tc") if x.tag == "sdt" else [])]
            cells = [tidy(f._text(c)) for c in tcs]
            at = f"table {k}, row {r}"
            if len(tcs) == 1 or any(len(c.split()) > 45 for c in cells):  # a box around running text
                for c in tcs:
                    for x in c.kids:
                        if x.tag == "p":
                            para(x, at, True)
                        elif x.tag == "tbl":
                            table(x)
                        elif x.tag == "sdt":
                            for y in x.all("p"):
                                para(y, at, True)
                continue
            head = titles(cells) if head is None and any(cells) else head
            row(out, cells, head or [], at)

    def walk(n):
        for k in n.kids:
            if k.tag == "p":
                para(k, None)
            elif k.tag == "tbl":
                table(k)
            elif k.tag in ("sdt", "sdtContent", "ins", "customXml", "smartTag"):
                walk(k)

    walk(next(files.tree(f.data).all("body")))
    for part, what in (("word/footnotes.xml", "footnote"), ("word/endnotes.xml", "endnote")):
        if part in f.names:
            for i, x in enumerate(files.tree(f.part(part)).all("footnote", "endnote")):
                if tidy(f._text(x)):
                    out.append({"t": tidy(f._text(x)), "at": f"{what} {i - 1}", "page": 0})
    return out + aside


def titles(cells):
    """The first row of a table, if it can be a row of titles. "General liability | $2,000,000 per claim" is not: that table has none."""
    data = bool(cells and cells[0]) and any(re.fullmatch(r"\d[\d,]*(?:\.\d+)?\s*(?:%|points?|pts)?", c, re.I) for c in cells)
    data = data or any(re.search(r"[$€£]\s?\d|^\d[\d,]*\+?\s*(?:hours?|(?:business |calendar |working )?days?|weeks?|months?|years?|minutes?|cop(?:y|ies)|pages?)\b|" + DATE, c, re.I) or len(c.split()) > 7 and re.search(r"\b(?:shall|must)\b", c, re.I) for c in cells)
    return [] if data else cells


def row(out, cells, head, at):
    if any(cells):
        out.append({"t": " | ".join(c for c in cells if c), "cells": cells, "head": head, "at": at, "page": 0})


def blocks(path):
    ext = path.lower().rpartition(".")[2]
    f = files.read(path)
    if f is not None and f.kind == "word":
        return from_word(f)
    if f is not None:
        out = []
        for s in f.sheets:
            R, W = s.size()
            if not s.cells:
                continue
            out.append({"t": s.name, "h": 1, "num": "", "title": s.name, "at": s.name, "page": 0})
            head = None
            for r in range(1, R + 1):
                cells = [tidy(s.get(r, c)) for c in range(1, W + 1)]
                full = [c for c in cells if c]
                if len(full) == 1:
                    big = full[0]
                    h = heading(big)
                    out.append({"t": big, "at": f"{s.name}, row {r}", "page": 0, **({"h": 2, "num": h[1] if h else "", "title": h[2] if h else big} if len(big.split()) < 9 and not big.endswith(".") else {})})
                elif full:
                    head = titles(cells) if head is None and all(len(c.split()) < 9 for c in full) else head
                    row(out, cells, head or [], f"{s.name}, row {r}")
        return out
    with open(path, "rb") as h:
        raw = h.read(files.LIMIT)
    wide = raw[:2] in (b"\xff\xfe", b"\xfe\xff")
    if raw[:5] == b"%PDF-" or b"\0" in raw[:4000] and not wide:
        raise Bad(f"{os.path.basename(path)} isn't text. For a PDF, save its words to a .txt file, exactly as they are and all of them, with a line like --- PAGE 12 --- where each page starts, and give that")
    try:
        text = raw.decode("utf-16" if wide else "utf-8-sig")
    except UnicodeDecodeError:
        text = raw.decode("cp1252", "replace")
    return from_text(text, ext in ("md", "markdown"))


def places(L):
    """Gives every block the section it is in: its number, its heading, and the headings above that."""
    path = []
    for b in L:
        if b.get("h"):
            lvl = b["h"]
            if b.get("soft"):
                hard = [x for x in path if not x[3]]
                path = hard + [(hard[-1][0] + 1 if hard else 1, "", b["title"], True)]
            else:
                if b["num"].count(".") and b["h"] < 9:
                    lvl = max(lvl, 1 + b["num"].count(".") - b["num"].endswith(".0"))
                path = [x for x in path if x[0] < lvl and not x[3]] + [(lvl, b["num"], b["title"], False)]
        own = OWN.match(b["t"]) if not b.get("h") else None
        b["sec"] = b.get("num") or (own[1] if own else next((n for _, n, _, _ in reversed(path) if n), ""))
        b["head"], b["cols"] = (path[-1][2] if path else ""), b.get("head") or []
        b["over"] = " / ".join(t for _, _, t, _ in path)
    return L


# --- finding what it asks for ---

ACTOR = r"(?:sub-?contractor|contractor|consultant|vendor|supplier|offeror|proposer|proponent|bidder|respondent|tenderer|applicant|provider|awardee|undersigned|you|firm)"
STRONG = re.compile(r"\b(shall|must|mandatory|require[ds]?|provided that|within \w+ (?:\(\d+\) )?(?:business |calendar |working )?(?:hours?|days?|weeks?|months?)|prior (?:written )?(?:approval|consent)|declares?|undertakes?|requirement is|prerequisite|obligat\w+|non-?responsive|non-?responsiveness|disqualif\w+|prohibited|minimum|at least|no later than|not later than|failure (?:to|of the)|fail(?:s|ed)? to|(?:is|are) (?:solely |fully |wholly )?responsible for|responsibility (?:of|to)|agrees?\b|warrants?|certif(?:y|ies)|expected that|is to\b|are to\b|has to|have to|holds? (?:an? )?(?:valid|current|active)|needs? to|expected to|may not|may (?:[\w-]+ ){0,6}only|can ?not|only one|not be (?:accepted|entertained|considered|opened|allowed|permitted|paid|reimbursed|made)|not (?:an? )?(?:allowed|permitted|acceptable|accepted)|(?:may|will|shall|can) (?:not (?:consider|accept|open|pay|reimburse|evaluate)|(?:reject|disqualify|eliminate))|(?:cause|grounds) for|result in (?:\w+ ){0,4}(?:reject|disqualif|eliminat|terminat)\w+|(?:valid|firm|open) for (?:\w+ )?\(?\d+|(?:proposal|bid|response|submission|tender|package)s? (?:contains?|includes?|consists? of|comprises?)|constitutes? (?:\w+ )?(?:acknowledg|accept|agree|consent)\w*|bears? the risk|subject to public disclosure|necessary (?:for|to|that)|(?:not |in)eligible|set[ -]aside for|no [\w\s-]{3,70} (?:may|will|shall) be|will be (?:rejected|returned|considered|deemed|disqualified|excluded|eliminated)|liable|included in the page limit|completed,? (?:and )?(?:attached|signed)|attached and signed|nor may|may be made only|no more than|not (?:to )?exceed|up to a maximum|(?:earnest money|bid (?:bond|security|deposit)|performance bond)\b.{0,30}\d|maximum)\b", re.I)
WILL = re.compile(r"\b(will|would)\b", re.I)
TOLD = re.compile(r"\b(?:proposals?|bids?|offers?|proponents?|offerors?|proposers?|bidders?|vendors?|respondents?|presentations?|discussions?|evaluations?|negotiations?|conference|meeting|contracts?|awards?|addend\w+|amendments?|scores?|points|project|expansion|configuration|information)\b[^,;]{0,60}?\b(?:will|would) (?:not )?(?:then )?(?:also )?(?:be (?:evaluated|notified|reviewed|opened|advised|invited|scored|awarded|held|posted|made|issued|based|publicly|given|ranked|informed|available|determined)|become|result|take place|consist|continue)\b", re.I)
SOFT = re.compile(r"\b(should|encouraged|preferred|preferably|desir(?:ed|able)|recommend(?:ed|s)|requested|please|asked to|invited to|discouraged|limited to|intend(?:s|ing)? to)\b", re.I)
DO = re.compile(r"^\W*(?:\(?\w{1,4}[.)]\s+|\d+(?:\.\d+)+\s+)*(?:succinctly |briefly |clearly |also |then |either |please |kindly |do |(?:if|for|in|at|with|after|before|on|under|to|as|where|when|upon)\b[^,]{0,60}, )*(submit|give|review|make|propose|note|detail|provide|include|describe|discuss|explain|identify|attach|complete|list|state|sign|return|indicate|demonstrate|detail|outline|confirm|furnish|supply|summari[sz]e|deliver|enclose|label|mark|address|email|mail|use|limit|number|maintain|ensure|perform|install|support|train|notify|comply|obtain)\b(?!\s+(?:is|are|was|will|may|by|of|and submittal|proposal\b))", re.I)
NEVER = re.compile(r"^\W*(?:\(?\w{1,4}[.)]\s+)?(?:(?:if|for|in|when)\b[^,]{0,60}, )?(?:please )?(?:do not|don['’]t|never)\b", re.I)
TELL = re.compile(r"^\W*(?:\(?\w{1,4}[.)]\s+)?(?:please |briefly |clearly )?(?:describe|discuss|explain|identify|list|state|indicate|outline|summari[sz]e|enter|mark|check|name|address)\b[^|]*$", re.I)
DATE = r"(?:(?:jan(?:uary)?|feb(?:ruary)?|mar(?:ch)?|apr(?:il)?|may|june?|july?|aug(?:ust)?|sept?(?:ember)?|oct(?:ober)?|nov(?:ember)?|dec(?:ember)?)\.?\s+\d{1,2}(?:st|nd|rd|th)?\b(?:,?\s*\d{4})?|\d{1,2}(?:st|nd|rd|th)?\s+(?:january|february|march|april|may|june|july|august|september|october|november|december)\b(?:,?\s*\d{4})?|\d{1,2}[/.-]\d{1,2}[/.-]\d{2,4}|\d{4}-\d\d-\d\d)"
WHEN = re.compile(r"\b(deadline|due|closing|close[sd]?|receipt|received|questions?|inquir\w+|clarification|submi\w+|conference|site visit|briefing|walk-?through|tour|meeting|rsvp|addend\w+|intent to (?:bid|propose|respond)|go(?:es|ing)?[ -]live|interviews?|presentations?|demonstrations?)\b", re.I)
POINTS = re.compile(r"(?<![\w.,$])(\d{1,4}(?:\.\d+)?)\s*(?:(?:additional|extra|bonus|possible|maximum|total) )?(points?\b|pts\b\.?|%|percent\b)", re.I)
WORTH = re.compile(r"\||\b(worth|max(?:imum)?|possible|total|up to|assigned|allocated|allotted|weight\w*|each|minimum|threshold|available)\b|^\W*\w[^.]{2,80}[(:–-]+\s*\d{1,4}\s*(?:points|pts|%)|\(\d{1,4}\s*(?:points|pts|%)", re.I)
EVAL = re.compile(r"\b(evaluat\w*|criteria|criterion|scor(?:e|ing)|points|weight\w*|selection)\b", re.I)
ASKING = re.compile(r"\b(require(?:d|ments?)|specifications?|scope|qualifications?|deliverables?|submittals?|checklist|mandatory|format|contents?|instructions?|duties|responsibilit\w+|obligations?|insurance|service levels?|forms?|minimum|tasks?)\b", re.I)
HAND = re.compile(r"\b(submi(?:t|ts|tted|ssion)|sealed|cop(?:y|ies)|envelopes?|page limit|pages?|font|margins?|pdf|format|signed|signature|e-?mail(?:ed)?|upload\w*|portal|deadline|late|due|postmark\w*|fax\w*|proposals? (?:must|shall|should|will|may)|bids? (?:must|shall)|in (?:the|its|their|your) (?:proposal|response|bid)|with (?:the|its|their|your) (?:proposal|response|bid)|questions?|complete and return|letters? of|resum\w+|cost proposal|cover letter|amendments? to|withdraw\w*)\b", re.I)
GATE = re.compile(r"\b(minimum (?:\w+ )?(?:qualif\w+|experience|requirements?)|non-?responsive|disqualif\w+|(?:be|is|are) (?:rejected|eliminated)|pass/?\s*fail|mandatory|to be eligible|debar\w+|suspended|(?:must|shall) (?:have|hold(?! (?:an? |the |any |all |each )?(?:[\w-]+ ){0,3}(?:meetings?|sessions?|workshops?|calls?|reviews?|briefings?|training|harmless|conferences?|funds?|data|records?)\b)|possess|be (?:licen[sc]ed|registered|certified|authori[sz]ed))|years['’]? (?:of )?(?:[\w-]+,? (?:and |or )?){0,4}(?:experience|operations?|business|practice|service|existence|track record)|bid bond|bonding|not be considered)\b", re.I)
QUAL = re.compile(r"\b(?:minimum|mandatory|eligib\w+)\b.{0,20}\b(?:qualif\w+|criteri\w+)|\bpass/?\s*(?:or )?fail\b|\beligibility\b", re.I)
LAW = re.compile(r"\b(indemnif\w+|hold harmless|insurance|insurer|liabilit\w+|liable|terminat\w+|breach|default|governing|laws?|warrant\w*|assign(?:ment)?s? (?:the|this|its|any|of|or)|be assigned|confidential\w*|audit\w*|invoic\w+|payments?|taxes|discriminat\w+|intellectual property|ownership|dispute\w*|claims?|lobbying|drug|statut\w+|regulations|appropriat\w+|certifies|convicted)\b", re.I)
TERMS = re.compile(r"\b(terms|conditions|contract|agreement|provisions|insurance|indemn\w+|legal|article|clauses?|federal|certification)\b", re.I)
BUYERS = r"county|city|state|town|township|village|borough|authority|agency|department|district|university|college|board|commission|council|ministry|government|owner|purchaser|buyer|client|court|school|hospital|port|airport|office|bureau|division|administrator|president|secretary|commissioner|we"
PEOPLE = r"staff|personnel|employees?|officers?|managers?|directors?|administrators?|representatives?|officials?|committee|panel|board|council|team|department|office|division|commission|counsel|attorney|clerk|engineers?|coordinators?|designee|evaluators?|leads?|liaison"
CLERK = r"(?:procurement|contracting|purchasing|buying) (?:officer|agent|manager|office|division|department)s?|(?:chief )?procurement (?:officer|official)|(?:evaluation|selection|review) (?:committee|panel|team|board)|evaluators?|project director"
BITES = re.compile(r"\b(reject\w*|disqualif\w*|not (?:accept|consider|open|allow|permit|pay|reimburse)\w*|terminat\w*|withh[eo]ld\w*|deduct\w*|requir\w*|expects?|assess\w*|subject to|suspend\w*|refus\w*|be (?:submitted|named|notified|given|provided|indemnified|entitled|held|informed|reimbursed|able|trained|granted|allowed|permitted|credited|sent)|have (?:full |free |unlimited )?(?:access|the right|title)|own|receive)\b", re.I)


DEFINED = re.compile(r"\W*[\"“][^\"”]{1,60}[\"”].{0,90}?\b(?:means?|refers? to|is the|have (?:the )?(?:equivalent |same )?meanings?)\b", re.I)
NOTOURS = re.compile(r"^\W*(?:\(?\w{1,4}[.)]\s+)?(?:[^,]{0,60}, )?(?:the |this |each )?(?:(?:\w+ )?(?:" + BUYERS + "|" + CLERK + r"|rfp|contract|agreement|schedule|term|section)|it|there)\b(?! will require)", re.I)


def split(t):
    """Sentences, without stopping at Sec. 3, p.m. or U.S."""
    out, last = [], 0
    for m in re.finditer(r"[.!?][\"”’')\]]*\s*(?=[A-Z(“\"•\[])", t):
        before = t[last:m.start() + 1]
        w = re.search(r"([\w.&]*)\.$", before)
        if m[0].rstrip() == m[0] and not re.search(r"[a-z]{3}\.$", before):  # "proposal.Proposals" is a missing space, "No.12" is not
            continue
        if w and (re.fullmatch(r"(?:sec|no|nos|art|inc|corp|co|ltd|mr|mrs|ms|dr|st|ave|vs|e\.g|i\.e|cf|approx|dept|est|fig|ref|para|pp?|vol|jan|feb|mar|apr|aug|sept?|oct|nov|dec|pub|u\.s|[A-Z])", w[1], re.I) and not (w[1].lower() in ("no", "co", "est", "dept", "ref", "vol", "inc", "corp", "ltd") and len(before.split()) > 3 and re.search(r"[a-z]\.$", before) and t[m.end():m.end() + 1].isupper() and w[1].islower() and w[1].lower() != "no")
                  or re.fullmatch(r"[ap]\.m", w[1], re.I) and re.match(r"(?:Pacific|Eastern|Central|Mountain|Atlantic|Alaska|Hawaii|Local|[ECMPA][SDP]?T\b|\()", t[m.end():])):
            continue
        if re.match(r"(?:Stat|Code|Rev|Ann|Admin)\.", t[m.end():]) or not re.search(r"\w{2}", before) or re.fullmatch(r"\W*\w\W*", t[m.end():]):  # the M or D that ends a table's row
            continue
        out.append(t[last:m.end()].strip())
        last = m.end()
    return out + ([t[last:].strip()] if t[last:].strip() else [])


def buyer(names):
    L = [re.escape(n.lower()) for n in names if n] + [BUYERS, CLERK]
    return re.compile(r"^\W*(?:\(?\w{1,4}[.)]\s+)?(?:(?:[^,]{0,90}, )?(?:the|each|every|any|this|all)\s+|[^,]{0,90}, )?(?:(?:[\w&.]+ ){0,4}?)?(?:" + "|".join(L) + r")(?:['’]s?)?(?:\s+(?:of|and|or)\s+(?!its\b)[\w ]{1,40}?)?(?:(?:\s+[\w-]+){0,2}?\s+(?:" + PEOPLE + r"))?(?:\s+(?:also|hereby|then|further|therefore|reasonably|initially|first))?\s+(?:shall|must|will|(?:is|are) (?:not )?(?:responsible|required|obligated|under|liable|bound)|agrees|reserves|may|requires|retains)\b", re.I)


def theirs(s, who):
    """A duty of the buyer's own: "The County shall". One that bites us ("The County shall reject") is not."""
    w = who.match(s)
    if not w or re.search(r"\b(?:shall|must|should)\b", w[0].rpartition(",")[0], re.I) or re.search(r"\b(?:by|responsib\w+ (?:of|to|for)) (?:the |each |any )?" + ACTOR + r"s?\b", s, re.I):
        return False
    m = re.search(r"\b(shall|must|will|is|are|agrees|has|reserves|may|requires|retains)\b", s, re.I)
    if re.search(r"\b" + ACTOR + r"s?\b", s[:m.start()], re.I) or re.search(r"\b" + ACTOR + r"s?\b[^,;]{0,40}\b(shall|must|agrees|is required|are required|(?:sole )?responsibility)\b", s[m.end():], re.I):
        return False
    return not BITES.search(s)


def pull(s, over):
    """(does it ask for something, is it a must) for one sentence"""
    if DEFINED.match(s) or re.search(r'["“](?:shall|must|should|will|may)[,.]?["”]', s, re.I):  # what the words mean, not a demand
        return False, False
    if STRONG.search(s) or WILL.search(s) and not TOLD.search(s) and not NOTOURS.match(s):
        soft = SOFT.search(s) and not re.search(r"\b(shall|must|required|mandatory|rejected|disqualif\w+|non-?responsive|no later than|not be)\b", s, re.I)
        return True, not soft
    if SOFT.search(s):
        return True, bool(re.search(r"\bplease\b|limited to", s, re.I))
    if (DO.match(s) or NEVER.match(s)) and not s.endswith("?") and len(s.split()) > 3:
        return True, True
    if re.search(DATE, s, re.I) and WHEN.search(s) or POINTS.search(s) and WORTH.search(s) and EVAL.search(s + " " + over) and not re.search(r"\bexample\b", s, re.I):
        return True, True
    if re.search(r"\binsurance\b", over, re.I) and re.search(r"\b(insurance|coverage|limits?)\b", s, re.I) and re.search(r"\d|cover", s):
        return True, True
    return False, False


def kind(s, over, cols=""):
    if (POINTS.search(s) and EVAL.search(over + " " + s + " " + cols)) or EVAL.search(cols) and re.search(r"\|\s*\d+(\.\d+)?\s*%?\s*(\||$)", s) or re.search(r"\bpoints\b", s) and EVAL.search(over):
        return "score"
    ours = re.search(r"\b(proposals?|offer\w*|bids?|bidders?|quotations?|respon\w+|submissions?|propos\w+|rfp)\b", s + " " + over, re.I)
    law, hand = TERMS.search(over) and not re.search(r"proposal|submi|instruction", over, re.I), ours and HAND.search(s)
    if TELL.match(s) and not re.search(r"scope|require", over, re.I):
        return "submit"
    last = QUAL.search(over.rpartition(" / ")[2])  # under "Minimum qualifications", also when that stands in a chapter called Terms
    if (GATE.search(s) or last and not re.search(DATE, s, re.I)) and (not law or last or re.search(r"\bminimum (?:\w+ )?qualif\w+", s, re.I)) and not re.search(r"late|deadline", s, re.I):
        return "gate"
    if hand and not law or re.search(DATE, s, re.I) and WHEN.search(s) or re.search(r"\bdisqualif|deadline\b", s, re.I):
        return "submit"
    return "terms" if LAW.search(s) or law else "work"


LISTS = re.compile(r"\b(?:shall|must|should|will|to) (?:\w+ )?(?:contain|include|consist|comprise|submit|attach|enclose|provide|furnish)\b", re.I)


CODED = re.compile(r"[A-Z]{2,4}[ -]?\d{1,3}\s+[A-Z]")  # "SR 6 Proof of insurance": what has a mark of its own is asked for
BELOW = re.compile(r"\b(?:shall|must|should|required)\b.*\b(?:listed|identified|described|named|set out|set forth|shown|specified) below\b", re.I)
JUDGED = re.compile(r"\b(?:evaluat|scor|judg|assess|rank)\w+ (?:\w+ ){0,3}(?:on|by|against|using|according to|criteria)\b", re.I)


def hunt(L, names):
    """Every place in the RFP that seems to ask for something."""
    out, who = [], buyer(names)

    def add(b, t, must=True, under="", mine=None):
        t = t.strip()
        if len(re.findall(r"\w+", t)) < 2 and not b.get("cells"):
            return
        r = {"t": t, "sec": b["sec"], "head": b["head"], "over": b["over"], "at": b["at"], "page": b["page"], "guess": kind(t, b["over"], " ".join(map(str, b["cols"]))), "must": must}
        if under:
            r["under"] = under
        if theirs(t, who) if mine is None else not mine:
            r["theirs"] = True
        out.append(r)

    i = 0
    while i < len(L):
        b = L[i]
        i += 1
        if b.get("aside"):
            continue
        if b.get("h"):
            if POINTS.search(b["t"]) and EVAL.search(b["over"]) or re.search(r"\bpoints\b.*\d{2}", b["t"], re.I):
                add(b, b["t"], mine=True)
            elif len(b["t"].split()) > 6 and re.search(r"\b(shall|must)\b", b["t"]) or re.search(r"\b(attached|completed) and signed\b", b["t"], re.I) or re.search(DATE, b["t"], re.I) and WHEN.search(b["t"]):
                add(b, b["t"])
            continue
        if b.get("cells"):
            cols = " ".join(map(str, b["cols"]))
            if b["cells"] == b["cols"] and not re.search(r"\b(shall|must)\b", b["t"]) and len(b["t"].split()) < 25:
                continue
            asks, must = pull(b["t"], b["over"])
            if not asks and any(re.fullmatch(r"\$|\$?_+", c) for c in b["cells"]):
                continue  # a price to fill in
            number = re.search(r"\|\s*\d{1,4}(\.\d+)?\s*%?\s*(\||$)", b["t"]) and EVAL.search(cols + " " + b["over"]) and re.search(r"point|weight|max|score|%|value", cols, re.I)
            if asks or number or (ASKING.search(cols) or ASKING.search(b["over"])) and max(len(c.split()) for c in b["cells"]) > 1 and sum(bool(c) for c in b["cells"]) > 1:
                must = must if asks else not re.search(r"\b(optional|desir\w+|preferred|nice to have)\b", " ".join(b["cells"]), re.I)
                add(b, b["t"], must)
            continue
        S = split(b["t"])
        below = next((x for x in S if BELOW.search(x)), None) if i < len(L) and L[i].get("li") else None
        if below:  # the list belongs to that sentence, whatever is said after it
            S.append(S.pop(S.index(below)))
        lead = S[-1] if S else ""
        items = []
        if below or lead.endswith(":") or re.search(r"\b(following|include|includes|including)\W*$", lead, re.I) or LISTS.search(lead) and i < len(L) and re.match(r"\W*(?:a|i|1)[.)]", L[i]["t"], re.I):
            while i < len(L) and L[i].get("li") and not L[i].get("h"):
                items.append(L[i])
                i += 1
        for s in S[:-1] if items else S:
            if s.endswith("?") and not re.search(r"\b(shall|must)\b", s):
                continue  # a question to answer, not a rule. open finds those
            asks, must = pull(s, b["over"])
            points = not asks and re.match(r".{3,90}\s\d{1,3}\s*%?$", s) and re.search(r"evaluat|criteri|scor|weight", b["over"], re.I) and len(s.split()) < 16
            if asks or points or re.search(r"\b(mandatory|minimum|compulsory)\b", b["head"], re.I) and len(s.split()) > 2 or b.get("li") and (ASKING.search(b["over"]) or CODED.match(s)) and len(s.split()) > 2 and s is S[0] and not s.endswith("?"):
                add(b, s, must if asks else True)
        if lead.endswith(":") and not items and pull(lead, b["over"])[0]:
            while i < len(L) and not L[i].get("h") and (L[i].get("tab") or re.match(r"[A-Z][^.:;]{2,60}: \S", L[i]["t"])):
                items.append(L[i])  # a table or "Testing: ..." paragraphs, not marked as a list
                i += 1
        if items:
            asks, must = pull(lead, b["over"])
            asks = asks or bool(JUDGED.search(lead))
            mine = not theirs(lead, who)
            tell = [bool(re.search(r"\b(shall|must|(?:is|are|be) required|no later than|disqualified|rejected)\b", x["t"], re.I)) and not x["t"].endswith("?") for x in items]
            if asks and not any(tell) and len(items) < 20 and sum(len(x["t"].split()) for x in items) < 180:
                add(b, lead + "\n" + "\n".join(x["t"] for x in items), must, mine=mine)  # one row for a short list
            else:
                if asks:
                    add(b, lead, must, mine=mine)
                for x, hit in zip(items, tell):
                    if (asks or hit or ASKING.search(b["over"]) or pull(x["t"], x["over"])[0]) and not x["t"].endswith("?"):
                        for k, s in enumerate(split(x["t"])):
                            if k == 0 or pull(s, x["over"])[0]:
                                add(x, s, pull(s, x["over"])[1] or must, "" if k else lead, None if hit or mine else False)
    return out


# --- the job folder ---

TOTAL = re.compile(r"^\W*(?:grand )?total\b[^\d]{0,40}\|\s*(\d+(?:\.\d+)?)\s*(?:points|%)?\s*$|\b(?:total of|out of(?: a (?:possible|total)(?: of)?)?|maximum (?:score )?of)\s+(\d+)\s*(?:points|%)", re.I)
CHANCE = re.compile(r"\b(?:win|winning|success)[\s-]*(?:probability|rate|chances?|odds|likelihood)\b|\b(?:probability|chances?|odds|likelihood|likely)\b[^.]{0,40}\b(?:win\w*|award\w*|success)\b|\b\d+\s*(?:%|percent)[^.]{0,30}\b(?:chance|likely|probab\w+|to win|of winning)\b|\bp-?win\b", re.I)
KEYS = {"n", "words", "kind", "must", "meets", "from", "by", "owner", "need", "where", "q", "ask", "points", "note", "out", "ours"}


def book(o, name):
    b = A.Book(o.dir)
    path, J = A.job(b, name)
    B = A.load(os.path.join(path, "bid.json"))
    if B is None:
        raise Bad(f"{J['name']} has no RFP to go through. Give it one with: rfp <file> --add {J['name']}")
    return b, path, J, B


def keep(path, B):
    A.save(os.path.join(path, "bid.json"), B)


def place(r):
    return ", ".join(x for x in ((f"section {r['sec']}" if r.get("sec") else ""), (f"page {r['page']}" if r.get("page") else ""), r["at"]) if x)


def ours(B):
    return [r for r in B["rows"] if r.get("kind")]


def unsorted_(B):
    return [r for r in B["rows"] if not r.get("kind") and not r.get("out") and not r.get("theirs")]


def when(d, t):
    """Is this day written in this text, whichever way?"""
    d = date.fromisoformat(d)
    m = "January February March April May June July August September October November December".split()[d.month - 1]
    return bool(re.search(rf"\b(?:{m}|{m[:3]}|{m[:4]})\.?\s+0?{d.day}(?:st|nd|rd|th)?\b(?!,?\s*(?!{d.year})\d{{4}})|\b0?{d.day}(?:st|nd|rd|th)?\s+(?:{m}|{m[:3]})\b(?!,?\s*(?!{d.year})\d{{4}})|\b0?{d.month}[/.-]0?{d.day}[/.-](?:{d.year}|{d.year % 100:02})\b|\b0?{d.day}[/.-]0?{d.month}[/.-]{d.year}\b|\b{d}\b", t, re.I))


def says_when(B, d, about):
    """The RFP's own sentence with this date."""
    L = [r for r in B["rows"] if d and when(d, r["t"])]
    L.sort(key=lambda r: (not re.search(about, r["t"], re.I), not re.search(r"\d\s*:\s*\d\d|\b\d+\s*[ap]\.?m\b|noon", r["t"], re.I), r["n"]))
    return L[0] if L else None


DUE, ASK = r"proposals?|bids?|submi|closing|due|received|tender", r"question|inquir|clarif|quer(?:y|ies)"


def past(t):
    """Is the last day written out in this text behind us? 1/2/2027 isn't read: it can be two days."""
    L = []
    for m in re.finditer(DATE, t, re.I):
        k, n, y = re.search(r"[a-z]{3,}", m[0], re.I), re.search(r"\b\d{1,2}(?!\d)", m[0]), re.search(r"\d{4}", m[0])
        if k and n and y:
            try:
                L.append(date(int(y[0]), "janfebmaraprmayjunjulaugsepoctnovdec".index(k[0][:3].lower()) // 3 + 1, int(n[0])))
            except ValueError:
                pass
    return bool(L) and max(L) < A.today()


def written(B, d, about):
    """A date someone set, against the RFP's own words, so that a wrong one is seen."""
    r, left = says_when(B, d, about), (date.fromisoformat(d) - A.today()).days
    out = f"{d}, {days(left)}"
    if not r:
        return out + ". NOTE: this isn't among the dates found in the RFP. Check it"
    out += f". #{r['n']} says \"{A.short(r['t'], 200)}\""
    m = re.search(r"\b(\d{1,2})[/.-](\d{1,2})[/.-]\d{2,4}\b", r["t"])
    if m and int(m[1]) < 13 and int(m[2]) < 13 and m[1] != m[2] and not any(when(d, re.sub(r"\b\d{1,2}[/.-]\d{1,2}[/.-]\d{2,4}\b", "", q["t"])) for q in B["rows"]):
        out += f". NOTE: {m[0]} can be read two ways, day first or month first. Find out which"
    if not re.search(about, r["t"], re.I):
        out += ". NOTE: that is about something else. Check it"
    return out + (". THAT DAY HAS PASSED" if left < 0 else "")


def named_only(L):
    """Attachments the RFP names that aren't in what we were given."""
    P = re.compile(r"\b(attachment|exhibit|appendix|addendum)\s+((?:[A-Z]-?\d{0,2}|\d{1,2})(?:[.-]\d+)?)\b(?!\.\d)", re.I)
    have, named = set(), collections.OrderedDict()
    for b in L:
        for i, m in enumerate(P.finditer(b["t"])):
            k = f"{m[1].capitalize()} {m[2].upper()}"
            if m[2].islower():
                continue
            if b.get("h") and m.start() < 12 or not b.get("h") and b["t"].upper().startswith(k.upper()) and len(b["t"].split()) < 14 and re.search(r"[A-Z]{3}|[:–-]", b["t"]) and not b.get("cells") and not b.get("li"):
                have.add(k)
            named.setdefault(k, b)
    return [[k, place(b)] for k, b in named.items() if k not in have]


def rfp(o):
    """Reads an RFP and lists every place where it seems to ask for something."""
    b = A.Book(o.dir)
    if o.add:
        path, J = A.job(b, o.add)
        B = A.load(os.path.join(path, "bid.json"), {"files": [], "rows": []})
    else:
        if not o.customer or not o.file:
            raise Bad('give the RFP and who it is from: rfp file.docx --customer "Marlow County"')
        name = A.slug(o.name or f"{A.real(o.customer)} {A.today():%Y-%m}")
        path, B = b.p("jobs", name), {"files": [], "rows": []}
        if os.path.exists(os.path.join(path, "job.json")):
            raise Bad(f"there is already a job called {name}. To put this file with it: rfp <file> --add {name}. For another one of theirs, give it its own --name")
        J = {"name": name, "customer": o.customer, "due": None, "opened": str(A.today()), "file": "", "kind": "list", "questions": []}
    names = [J["customer"]] + (o.alias or []) + b.names().get(J["customer"], [])
    seen = {norm(r["t"]).lower(): r for r in B["rows"]}
    new, copies, told, touched = [], [], [], collections.OrderedDict()
    for p in o.file:
        L = [x for x in places(blocks(p)) if not x.get("aside")]
        words = sum(len(x["t"].split()) for x in L)
        if not words:
            raise Bad(f"no text in {os.path.basename(p)}")
        with open(p, "rb") as f:
            data = f.read()
        base, k = os.path.basename(p), 1
        while any(x["name"] == base for x in B["files"]):
            with open(os.path.join(path, "rfp", base), "rb") as f:
                if f.read() == data:
                    raise Bad(f"{base} is already in {J['name']}")
            k += 1
            stem, dot, ext = os.path.basename(p).rpartition(".")
            base = f"{stem} ({k}).{ext}"
        for x in L if B["files"] else []:  # what an addendum says about the places we have already
            for m in re.finditer(r"\b(?:section|sec\.|article|item|attachment|exhibit|appendix)s?\s+([A-Z]?\d+(?:\.\d+)*|[A-Z])\b", x["t"], re.I):
                hit = [q["n"] for q in B["rows"] if q["file"] != base and q["sec"] and (q["sec"] + ".").startswith(m[1].upper() + ".")]
                if hit:
                    touched[A.short(m[0], 40)] = hit
        B["total"] = next((float(m[1] or m[2]) for x in L for m in [TOTAL.search(x["t"].replace(",", ""))] if m and EVAL.search(x["over"] + " " + x["t"] + " " + " ".join(map(str, x["cols"])))), B.get("total"))
        B["files"].append({"name": base, "on": str(A.today())})
        copies.append((base, data))
        got = hunt(L, names)
        again = 0
        for r in got:
            key = norm(r["t"]).lower()
            if key in seen:
                seen[key].setdefault("also", []).append(f"{base}, {place(r)}")
                again += 1
                continue
            seen[key] = r
            r["n"], r["file"] = len(B["rows"]) + 1, base
            B["rows"].append(r)
            new.append(r)
        B["missing"] = [x for x in B.get("missing", []) + named_only(L) if not any(re.match(re.escape(x[0]) + r"\b", h["t"], re.I) for h in L if h.get("h"))]
        B["missing"] = [list(x) for x in dict((k, v) for k, v in B["missing"]).items()]
        told.append(f"{base}: {A.many(words, 'word')}, {A.many(len(got), 'place')} that seem{'s' * (len(got) == 1)} to ask for something" + (f", {again} said before in the same words" if again else ""))
        if re.search(r"\.(docx|docm|dotx)$", p, re.I) and any(n.startswith("word/media/") for n in files.read(p).names):
            told.append(f"  NOTE: {base} has pictures in it. If one of them holds text, that was not read")
        tops = [x for x in L if x.get("h") and not x.get("soft")]
        low = min((x["h"] for x in tops), default=0)
        while tops and sum(x["h"] <= low for x in tops) < 3 and any(x["h"] > low for x in tops):
            low += 1
        heads = [A.short(x["t"], 60) for x in tops if x["h"] <= low]
        told.append(f"  Its sections: {'; '.join(heads[:40])}{f' and {len(heads) - 40} more' if len(heads) > 40 else ''}" if heads else "  NOTE: no headings were recognized, so places are given by line or paragraph only")
    if o.due:
        J["due"] = A.day(o.due)
    if o.ask_by:
        B["ask_by"] = A.day(o.ask_by)
    for x in told:
        print(x)
    R = B["rows"]
    if o.look:
        for r in new[:o.n]:
            print(f"  [{r['guess']}] {place(r)}: {A.short(r['t'], 150)}")
        print((f"  and {len(new) - o.n} more\n" if len(new) > o.n else "") + "Nothing saved yet")
        return
    os.makedirs(os.path.join(path, "rfp"), exist_ok=True)
    for base, data in copies:
        A.put(os.path.join(path, "rfp", base), data)
    if not o.add:
        b.customer(o.customer, o.alias or [])
    keep(path, B)  # before job.json, so that a job never has its RFP go missing
    A.save(os.path.join(path, "job.json"), J)
    print(f"{J['name']}: {len(R)} candidates, {len(unsorted_(B))} to sort" + (f", {sum(bool(r.get('theirs')) for r in R)} set aside as the buyer's own duties (matrix {J['name']} --show theirs)" if any(r.get("theirs") for r in R) else ""))
    L = [r for r in (new if o.add else R) if re.search(DATE, r["t"], re.I) and WHEN.search(r["t"])]
    if L and (o.file or not (J.get("due") and B.get("ask_by"))):
        print("DATES IN IT:")
        for r in L[:20]:
            print(f"  #{r['n']} {place(r)}: {A.short(r['t'], 170)}{' (THAT DAY HAS PASSED)' if past(r['t']) else ''}")
        if len(L) > 20:
            print("  and more: " + ", ".join(f"#{r['n']}" for r in L[20:60]))
        if J.get("due"):
            print(f"Set now: due {J['due']}" + (f", questions by {B['ask_by']}" if B.get("ask_by") else "") + ". If these change that, set it again")
        else:
            print(f"Set them with: rfp --add {J['name']} --due YYYY-MM-DD --ask-by YYYY-MM-DD")
    for d, what, about in ((o.due and J["due"], "due", DUE), (o.ask_by and B["ask_by"], "ask-by", ASK)):
        if d:
            print(f"--{what} {written(B, d, about)}")
    if touched:
        print("PLACES IT NAMES, WITH ROWS OF BEFORE: " + "; ".join(f"{k} ({', '.join('#' + str(i) for i in v[:12])}{' and more' if len(v) > 12 else ''})" for k, v in list(touched.items())[:20]) + ". Where a row no longer holds, leave it out and say which row takes its place")
    if B["missing"]:
        print("NAMED IN IT BUT NOT GIVEN TO US: " + "; ".join(f"{k} ({w})" for k, w in B["missing"][:15]) + (f" and {len(B['missing']) - 15} more" if len(B["missing"]) > 15 else "") + ". Get them and add them, or ask the buyer")


def seek(path, B, words):
    """Where these words are in the RFP. Refuses words that aren't."""
    w = norm(words)
    if len(w.split()) < 3:
        raise Bad("too few words to find. Copy the whole sentence")
    for f in B["files"]:
        L = places(blocks(os.path.join(path, "rfp", f["name"])))
        T = [norm(x["t"]) for x in L]
        for x, t in zip(L, T):
            if w in t:
                return x, f["name"]
        at, whole = [], ""
        for k, t in enumerate(T):
            at.append(len(whole))
            whole += t + " "
        i = whole.find(w)
        if i >= 0:
            return L[max(k for k, a in enumerate(at) if a <= i)], f["name"]
    raise Bad(f"\"{A.short(words, 80)}\" isn't in the RFP in those words. Copy them exactly")


def check(b, r, d, who=None):
    """Applies what was decided about one row, or says why not."""
    if "out" in d:
        if not str(d["out"]).strip():
            raise Bad("say why it is left out")
        for k in KEYS - {"n"} | {"unit"}:
            r.pop(k, None)
        r["out"] = str(d["out"]).strip()
        return
    x = {k: r[k] for k in KEYS | {"unit"} if k in r}
    x.update({k: v for k, v in d.items() if k not in ("n", "words")})
    x.pop("out", None)
    if r.get("theirs") and not str(x.get("ours") or "").strip():
        raise Bad("this reads as the buyer's own duty, not ours. If it does bind us, add \"ours\": \"why\"")
    x["kind"] = x.get("kind") or r["guess"]
    if x["kind"] not in KINDS:
        raise Bad(f"kind has to be one of: {', '.join(KINDS)}")
    x["must"] = x["kind"] == "gate" or (x["must"] if isinstance(x.get("must"), bool) else r["must"])
    if x["kind"] in NEEDS or x.get("meets"):
        x["meets"] = str(x.get("meets") or "unknown").lower().strip(" .!")
        x["meets"] = {"y": "yes", "n": "no", "partial": "partly", "partially": "partly", "in part": "partly", "?": "unknown", "don't know": "unknown", "not sure": "unknown", "tbd": "unknown", "not known yet": "unknown"}.get(x["meets"], x["meets"])
        if x["meets"] not in MEETS:
            raise Bad(f"meets has to be one of: {', '.join(MEETS)}")
    src = x.get("from") or []
    x["from"] = [str(i) for i in ([src] if isinstance(src, str) else src)]
    if d.get("from"):
        for i in x["from"]:
            b.source(i)
    if x.get("meets") in ("yes", "partly") and x["kind"] in NEEDS and not x["from"] and not x.get("by"):
        raise Bad(f"\"{x['meets']}\" needs something behind it: \"from\" with an answer or document in the library, or \"by\" with the person who says so. Otherwise it is unknown, with an owner")
    if x.get("by") and A.AI.fullmatch(str(x["by"])):
        raise Bad("by is a person")
    if x.get("meets") == "partly" and not x.get("need"):
        raise Bad("for partly, say in need what is missing")
    if x["kind"] == "score":
        p = str(x.get("points") or "").strip()
        if not p and r["t"].count(" | "):  # in a table of criteria the last cell is the number
            m = re.fullmatch(r"(\d{1,4}(?:\.\d+)?)\s*(%|points?|pts)?", r["t"].rpartition(" | ")[2].strip(), re.I)
            p = m[0] if m else ""
        found = [(m[1], m[2]) for m in POINTS.finditer(r["t"])] + [(m, "") for m in re.findall(r"(?<![\w.,$])\d{1,4}(?:\.\d+)?(?![\w,])", r["t"])]
        if p:
            m = re.fullmatch(r"(\d+(?:\.\d+)?)\s*(%|points?|pts)?", p, re.I)
            hit = m and next((f for f in found if float(f[0]) == float(m[1]) and (not m[2] or (m[2] == "%") == (f[1][:1] in ("%", "p") and f[1].lower() in ("%", "percent")) or not f[1])), None)
            if not hit:
                raise Bad(f"{p} isn't in the words of this row")
            x["points"], x["unit"] = float(m[1]), "%" if hit[1].lower() in ("%", "percent") or m[2] == "%" else ""
    elif "points" in d:
        raise Bad("only a score row has points")
    if x.get("q"):
        try:
            x["q"] = [int(i) for i in (x["q"] if isinstance(x["q"], list) else [x["q"]])]
        except (TypeError, ValueError):
            raise Bad("q is the number of a question in their form")
    for k in KEYS | {"unit"}:
        r.pop(k, None) if k != "n" else None
    r.update({k: (v.strip() if isinstance(v, str) else v) for k, v in x.items() if v not in ("", None, [])})
    r["drawn"] = b.drawn(r.get("from", []))


def plain(t):
    """Without the empty boxes at the end of a table's row."""
    return re.sub(r"(?: \| (?:\W*|\W*yes\W+no\W*|choose(?: an item)?\.?))+$", "", t, flags=re.I) or t


def gist(r, room=400):
    return A.short(plain(r["t"]).replace("\n", " / "), room)


def passed(path, B):
    """What the RFP says that no row holds, so that a reader can see what the finder left alone. Nothing may be missing from it without a word:
    what is too short to judge by itself comes at the end, many to a line. Only bare numbers, blanks and headings are left out."""
    bare = lambda t: re.sub(r"\W+", " ", re.sub(r"[\s._…]*\d*\s*$", "", t)).strip().lower()
    have, out, seen, rest = "\n".join(norm(r["t"]) for r in B["rows"]), [], set(), []
    for f in B["files"]:
        L, few = places(blocks(os.path.join(path, "rfp", f["name"]))), []
        said = " " + " ".join(bare(x["t"]) for x in L if not x.get("aside")) + " "
        for x in L:
            if x.get("aside"):  # a line of the table of contents says nothing that its heading doesn't
                if re.search(r"[$€£]|\d,\d{3}", x["t"]) or f" {bare(x['t'])} " not in said:
                    few.append(x)
                continue
            blank = x.get("cells") and any(x["cells"][1:]) and all(re.fullmatch(r"\$?[\s_]*", c) for c in x["cells"][1:])
            for t in [x["t"]] if x.get("cells") else split(x["t"]):
                if not re.search(r"[^\W\d_]{3}|[$€£]\s?\d", t) or norm(t) in have or norm(t) in seen or x.get("h") and len(x["t"].split()) < 7 and not STRONG.search(t):
                    continue
                seen.add(norm(t))
                if blank and not STRONG.search(t) or len(t.split()) < 3 and not STRONG.search(t):
                    few.append(dict(x, t=t))
                elif out and out[-1][0] is x:
                    out[-1] = (x, out[-1][1] + " " + t)
                else:
                    out.append((x, t))
        for x in few:
            t = f"{re.sub(r'([._…])(?:[ ]?[._…]){3,}', ' ... ', x['t']).strip()} ({place(dict(x, sec=''))})"
            if rest and rest[-1][0]["file"] == f["name"] and len(rest[-1][1]) + len(t) < 560:
                rest[-1] = (rest[-1][0], rest[-1][1] + "; " + t)
            else:
                rest.append((dict(x, sec="", over="Short lines, blanks to fill in, and what is repeated at the edge of pages", file=f["name"]), t))
    return out + rest


def matrix(o):
    b, path, J, B = book(o, o.job)
    if o.show == "passed":
        L, n, last = passed(path, B), o.n or 120, None
        for k, (x, t) in list(enumerate(L, 1))[o.after:o.after + n]:
            if x["over"] != last:
                last = x["over"]
                print(f"== {x['sec'] + ' ' if x['sec'] else ''}{last or 'before the first heading'}")
            print(f"{k}. {place(x)}: {A.short(t, 600)}")
        print(f"MORE: {len(L) - o.after - n} after these. Go on with --after {o.after + n}" if len(L) > o.after + n else "That is everything in the text we were given that no row holds, down to short lines and the first row of each table. Add what asks something of us with its exact words: {\"words\": \"...\", ...}")
        return
    if o.out:
        return sheet(o, b, path, J, B)
    if o.back:
        return back(o, b, path, J, B)
    if o.file:
        return sort(o, b, path, J, B)
    rows = {r["n"]: r for r in B["rows"]}
    if o.only or o.show:
        covered = cover(J, B)
        pick = {"ours": lambda r: r.get("kind"), "theirs": lambda r: r.get("theirs"), "out": lambda r: r.get("out"), "uncovered": lambda r: r.get("kind") and r["kind"] != "score" and covered[r["n"]][0] != "yes", "all": lambda r: True}
        want = set(A.nums(o.only)) if o.only else None
        L = [r for r in B["rows"] if (r["n"] in want if want is not None else pick[o.show](r)) and r["n"] > o.after]
        n = len(L) if o.only else o.n or 80
        for r in L[:n]:
            how = f"OUT, {r['out']}" if r.get("out") else "THE BUYER'S" if r.get("theirs") and not r.get("kind") else "NOT SORTED" if not r.get("kind") else " ".join(x for x in (r["kind"] + ("" if r["must"] else ", not a must"), r.get("meets", ""), f"{r['points']:g}{r.get('unit') or ' points'}" if r.get("points") else "", "from " + ", ".join(r["from"]) if r.get("from") else "", f"{r['by']} says so" if r.get("by") else "", f"owner {r['owner']}" if r.get("owner") else "", f"need: {r['need']}" if r.get("need") else "", f"covered: {covered[r['n']][1]}" if covered[r["n"]][1] else "", f"ask the buyer: {r['ask']}" if r.get("ask") else "", f"note: {r['note']}" if r.get("note") else "") if x)
            print(f"#{r['n']} {place(r)}: {gist(r, 1200 if o.only else 160)}\n   {how}" + ("\n   also at " + "; ".join(r["also"]) if o.only and r.get("also") else ""))
        print(f"MORE: {len(L) - n} after these. Go on with --after {L[n - 1]['n']}" if len(L) > n else "That is all of them" if L else "None")
        return
    L, last, n, room = unsorted_(B), None, 0, 21000  # what can be read in one go
    for r in L[:o.n]:
        if room < 0:
            break
        n += 1
        t = candidate(b, r)
        if r["over"] != last:
            last = r["over"]
            t = f"== {r['sec'] + ' ' if r['sec'] else ''}{last or 'before the first heading'}" + (f" ({r['file']})" if len(B["files"]) > 1 else "") + "\n" + t
        room -= len(t)
        print(t)
    print(f"MORE: {len(L) - n} to sort after these" if len(L) > n else "That is all that was left to sort" if L else f"Every candidate is sorted: {len(ours(B))} ours, {sum(bool(r.get('out')) for r in B['rows'])} left out with a reason, {sum(bool(r.get('theirs')) and not r.get('kind') and not r.get('out') for r in B['rows'])} the buyer's own")


def candidate(b, r):
    """One candidate, with what the library says of it."""
    out = [f"#{r['n']} [{r['guess']}{'' if r['must'] else ', not a must'}] {place(r)}\n  {gist(r, 1800)}" + (f"\n  under: {A.short(r['under'], 160)}" if r.get("under") else "")]
    for i, e in b.find(r["t"], 2) if r["guess"] in NEEDS else []:
        if e != "loose":
            t, where, old, x = b.source(i)
            out.append(f"    {i}{' (few of the words)' if e == 'part' else ''}{' OUT OF DATE' if old else ''}: " + (f"{A.short(x['q'], 90)} -> {('[' + x['pick'] + '] ') if x.get('pick') else ''}{A.short(x['a'], 130)}" if x else A.short(t, 200)))
    return "\n".join(out)


def sort(o, b, path, J, B):
    """Takes in what Claude made of the candidates."""
    import sys
    try:
        L = json.load(sys.stdin) if o.file == "-" else A.load(o.file)
    except (ValueError, RecursionError) as e:
        raise Bad(f"the rows aren't good JSON: {e}")
    L = [L] if isinstance(L, dict) else L
    if not isinstance(L, list) or not all(isinstance(d, dict) for d in L):
        raise Bad("rows are a JSON list of objects")
    rows, bad, done, skipped = {r["n"]: r for r in B["rows"]}, [], 0, []
    for d in L:
        if set(d) - KEYS:
            bad.append(f"{d.get('n', '?')}: no field called {', '.join(sorted(set(d) - KEYS))}. There is: {', '.join(sorted(KEYS))}")
            continue
        try:
            if d.get("words") and "n" not in d:  # one the script missed
                x, name = seek(path, B, d["words"])
                same = next((r for r in B["rows"] if norm(r["t"]) == norm(d["words"])), None)
                if same:
                    raise Bad(f"those words are #{same['n']} already")
                t = tidy(d["words"])
                r = {"t": t, "sec": x["sec"], "head": x["head"], "over": x["over"], "at": x["at"], "page": x["page"], "guess": kind(t, x["over"]), "must": pull(t, x["over"])[1] or not SOFT.search(t), "n": len(B["rows"]) + 1, "file": name, "found": "read"}
                check(b, r, d)
                B["rows"].append(r)
                done += 1
                print(f"#{r['n']} added: {place(r)}")
                continue
            want = A.nums([str(i) for i in d["n"]] if isinstance(d.get("n"), list) else [str(d.get("n", ""))])
            if d.get("words"):
                raise Bad("give words only for a row that isn't here yet, without n")
            if not want:
                raise Bad("no number")
        except Bad as e:
            bad.append(f"{d.get('n', 'new row')}: {e}")
            continue
        no = {}
        for n in want:
            try:
                if n not in rows:
                    raise Bad("no such row")
                if len(want) > 1 and rows[n].get("theirs") and "ours" not in d:
                    skipped.append(n)
                    continue
                check(b, rows[n], d)
                done += 1
            except Bad as e:
                no.setdefault(str(e), []).append(n)
        bad += [f"{spans(L)}: {e}" for e, L in no.items()]
    keep(path, B)
    print(f"Saved {A.many(done, 'row')}" + (f". Left alone, as the buyer's own: {', '.join('#' + str(n) for n in skipped)}" if skipped else ""))
    bare = [r["n"] for r in B["rows"] if r.get("kind") == "score" and not r.get("points")]
    if bare:
        print(f"Scoring without points: {', '.join('#' + str(n) for n in bare)}. Give the points if the row has them and no other row does")
    if bad:
        print("NOT SAVED, fix these:")
        for x in bad:
            print("  " + x)
    left = len(unsorted_(B))
    print(f"{len(ours(B))} ours, {left} still to sort" + ("" if left else f". Now read what the finder passed over: matrix {J['name']} --show passed. Then: bid {J['name']}"))
    return 1 if bad else 0


# --- joined up with the answers ---

def cover(J, B):
    """{row: ("yes", "begun" or "", in words)}: what the response says about each row so far."""
    qs = {q["n"]: q for q in J["questions"]}
    text = {}
    for q in J["questions"]:
        text.setdefault(A.same(q["q"]), []).append(q["n"])
    sets = [(q["n"], set(A.words(q["q"]))) for q in J["questions"]]
    out = {}
    for r in B["rows"]:
        hit = [n for n in r.get("q", []) if n in qs]
        if not hit and r.get("kind") and r["kind"] != "score" and qs:
            t = A.same(r["t"])
            hit = text.get(t) or [n for s, L in text.items() if len(s.split()) > 5 and (s in t or len(t.split()) > 5 and t in s) for n in L]
            if not hit:
                w = set(A.words(r["t"]))
                hit = [n for n, s in sets if len(s) > 3 and len(s & w) / len(s | w) >= .7]
        st = [qs[n]["state"] for n in hit]
        words = f"question{'s' * (len(hit) > 1)} {', '.join(map(str, hit[:6]))} ({'approved' if all(s == 'approved' for s in st) else ', '.join(sorted({'theirs': 'filled in by them', 'open': 'to do', 'ask': 'waiting', 'check': 'drafted', 'draft': 'drafted', 'skip': 'skipped'}.get(s, s) for s in st))})" if hit else ""
        out[r["n"]] = ("yes" if r.get("where") or st and all(s == "approved" for s in st) else "begun" if st else "", "; ".join(x for x in (r.get("where", ""), words) if x))
    return out


def backing(b, r):
    """(is it backed by something in date that says so, what a person should look at)"""
    look, texts, old = [A.change(m) for m in b.moved(r)], [], bool(b.moved(r))
    for i in r.get("from", []):
        try:
            t, where, stale, x = b.source(i)
        except Bad as e:
            look.append(str(e))
            old = True
            continue
        texts.append(t)
        if stale:
            look.append(f"{i} is out of date")
            old = True
        if x and x.get("doubt"):
            look.append(f"{i} was imported with a second answer from the same day")
        if x and x.get("note"):
            look.append(f"{i} comes with a note: {A.short(x['note'], 140)}")
        if x and r.get("meets") == "yes" and A.lean(x.get("pick"), x["a"]) == "no":
            look.append(f"{i} says no")
            old = True
    if texts and r.get("meets") == "yes":
        t = re.sub(r"\b(?:sections?|sec\.|articles?|attachments?|appendix|exhibits?|table|rfp)\s+(?:no\. ?|# ?)?[\w.-]+", "", r["t"], flags=re.I)
        t = OWN.sub("", LI.sub("", re.sub(r"^[^\s|]{1,12} \| ", "", t)))  # the row's own number is no claim
        no = [x for x in A.unproven(t, texts + [b.cfg["name"]]) if re.search(r"\d", x) and not better(x, t, texts)]
        if no:
            look.append(f"they say {', '.join(no[:4])}, which {', '.join(r['from'])} do{'es' * (len(r['from']) == 1)}n't")
            old = True
    return bool(r.get("from")) and not old and r.get("meets") in ("yes", "partly"), look


def better(x, t, texts):
    """They want it within 72 hours and we do it within 48, or they want five years and we have been at it since 2014: other numbers, and no gap."""
    m = re.fullmatch(r"(\d+(?:\.\d+)?) " + A.UNIT + "s?", x)
    if not m:
        return False
    n, unit, t, src = float(m[1]), m[2], A.canon(t), A.canon("\n".join(texts))
    size = lambda k, u: k * (A.LONG[u] * 2592000 if u in ("month", "quarter", "year") else A.LONG[u])
    here = re.escape(f"{m[1]} {unit}") + r"s?\b"
    if re.search(r"\b(?:within|in under|no (?:more|later|longer) than|not (?:more|later|longer) than|less than|at most|maximum of|up to)(?: \w+){0,2} " + here, t, re.I):
        got = re.findall(r"\b(?:within|in under|no (?:more|later|longer) than|less than|at most)(?: \w+){0,2} (\d+(?:\.\d+)?) " + A.UNIT, src, re.I)
        return bool(got) and all(size(float(k), u.lower()) <= size(n, unit) for k, u in got)
    if unit == "year" and re.search(r"\b(?:at least|minimum(?: of)?|not? (?:less|fewer) than|more than) (?:\w+ )?" + here + "|" + here + r" (?:or more|(?:of )?(?:\w+ ){0,3}experience|in (?:business|operation))", t, re.I):
        since = [int(y) for y in re.findall(r"\b(?:since|founded in|established in|started in|incorporated in)\D{0,14}((?:19|20)\d\d)\b", src, re.I)]
        return bool(since) and A.today().year - max(since) > n
    return False


def facts(b, J, B):
    F = {"rows": ours(B), "left": unsorted_(B), "out": [r for r in B["rows"] if r.get("out")], "theirs": [r for r in B["rows"] if r.get("theirs") and not r.get("kind") and not r.get("out")]}
    need = [r for r in F["rows"] if r["kind"] in NEEDS]
    F["back"] = {r["n"]: backing(b, r) for r in F["rows"]}
    F["cover"] = cover(J, B)
    musts = [r for r in F["rows"] if r["must"] and r["kind"] != "score"]
    first = lambda L: sorted(L, key=lambda r: (r["kind"] != "gate", r["n"]))
    for k in ("no", "partly", "unknown"):
        F[k] = first([r for r in musts if r.get("meets") == k])
    F["need"], F["musts"] = need, musts
    F["backed"] = [r for r in need if r["meets"] == "yes" and F["back"][r["n"]][0]]
    F["word"] = [r for r in need if r["meets"] == "yes" and not r.get("from") and r.get("by")]
    F["look"] = [(r, F["back"][r["n"]][1]) for r in F["rows"] if F["back"][r["n"]][1]]
    F["score"] = [r for r in F["rows"] if r["kind"] == "score" and r.get("points")]
    F["ask"] = [(r["ask"], r["n"]) for r in F["rows"] if r.get("ask")] + [(q, None) for q in (B.get("advice") or {}).get("ask", [])]
    F["days"] = (date.fromisoformat(J["due"]) - A.today()).days if J.get("due") else None
    F["ask_days"] = (date.fromisoformat(B["ask_by"]) - A.today()).days if B.get("ask_by") else None
    F["due_at"], F["ask_at"] = says_when(B, J.get("due"), DUE), says_when(B, B.get("ask_by"), ASK)
    F["now"] = [len(F["rows"]), len(F["left"]), sorted(r["n"] for r in F["no"]), sorted(r["n"] for r in F["partly"]), sorted(r["n"] for r in F["unknown"])]
    return F


def apart(L):
    """What can put us out, one by one, and the rest."""
    return [r for r in L if r["kind"] == "gate"][:25], [r for r in L if r["kind"] != "gate"] + [r for r in L if r["kind"] == "gate"][25:]


def owed(L):
    who = {}
    for r in L:
        who.setdefault(r.get("owner", ""), []).append(r)
    return sorted(who.items(), key=lambda x: (x[0] != "", -len(x[1])))


def spans(L):
    """#3-7, #9"""
    out = []
    for n in sorted(L):
        if out and out[-1][1] == n - 1:
            out[-1][1] = n
        else:
            out.append([n, n])
    return ", ".join(f"#{a}" + (f"-{b}" if b > a else "") for a, b in out)


def pct(a, b):
    return f"{100 * a // b}%" if b else "none"


def days(n):
    return "" if n is None else f"{A.many(n, 'day')} left" if n > 0 else "today" if n == 0 else f"{A.many(-n, 'day')} ago"


def uneven(B, t, u):
    """Says so when the points don't come to what they should."""
    want = 100 if u else B.get("total")
    return f". The RFP says {want:g}{u} in all: one is missing, or one is a part of another" if want and abs(t - want) > .5 else ""


def bid(o):
    """What a person needs to decide, Claude's recommendation, and the decision."""
    b, path, J, B = book(o, o.job)
    F = facts(b, J, B)
    if o.file:
        advise(o, B, F)
        F = facts(b, J, B)
    if o.decide:
        if not o.by or A.AI.fullmatch(o.by):
            raise Bad("a person decides. Say who: --by \"Sam Ortiz\"")
        if not (o.why or "").strip():
            raise Bad("say why, in their words: --why \"...\"")
        B.setdefault("decisions", []).append({"what": o.decide, "by": o.by, "on": str(A.today()), "why": o.why.strip(), "unsorted": len(F["left"]), "no": len(F["no"]), "unknown": len(F["unknown"])})
    elif o.by or o.why:
        raise Bad("--by and --why go with --decide bid or --decide no")
    if o.file or o.decide:
        keep(path, B)
    print(f"{J['customer']}: " + (f"due {J['due']}, {days(F['days'])}" if J.get("due") else "NO DEADLINE SET. Use rfp --add with --due") + (f". Questions to them by {B['ask_by']}, {days(F['ask_days'])}" if B.get("ask_by") else ". No date set for questions to them"))
    if F["due_at"]:
        print(f"  In their words (#{F['due_at']['n']}): {gist(F['due_at'], 200)}")
    if F["left"]:
        print(f"NOT SORTED YET: {len(F['left'])} of {len(B['rows'])} candidates. What follows leaves them out. Go on with: matrix {J['name']}")
    n = len(F["need"])
    print(f"{A.many(len(F['rows']), 'thing')} they ask for, {A.many(len(F['musts']), 'must')} among them. Left out with a reason: {len(F['out'])}. The buyer's own duties: {len(F['theirs'])}")
    print(f"Backed by an answer or document in date: {len(F['backed'])} of {n} ({pct(len(F['backed']), n)}). On a person's word: {len(F['word'])}")
    for k, t in (("no", "MUSTS WE DON'T MEET"), ("partly", "MUSTS WE MEET IN PART"), ("unknown", "MUSTS WE CAN'T SHOW YET")):
        print(f"{t}: {len(F[k])}")
        near, far = (F[k][:25], F[k][25:]) if k != "unknown" or len(F[k]) < 16 else apart(F[k])
        for r in near:
            print(f"  #{r['n']} [{r['kind']}] {place(r)}: {gist(r, 150)}" + (f"\n      it takes: {r['need']}" if r.get("need") else "") + (f"\n      owner: {r['owner']}" if r.get("owner") else ""))
        if far and k == "unknown":
            for who, L in owed(far):
                print(f"  {who or 'NOBODY NAMED'}: {A.many(len(L), 'row')}, {spans(r['n'] for r in L)}")
        elif far:
            print(f"  and {len(far)} more, all on the page")
    if F["look"]:
        print(f"LOOK AT: {len(F['look'])}")
        for r, w in F["look"][:25]:
            print(f"  #{r['n']} {gist(r, 90)}\n      {'; '.join(w)}")
        if len(F["look"]) > 25:
            print(f"  and {len(F['look']) - 25} more, all on the page")
    if F["score"]:
        print("POINTS: " + "; ".join(A.short(re.split(r"\n| \| ", r["t"])[0], 60) + f": {r['points']:g}{r.get('unit', '')}" for r in F["score"]))
        for u in ("%", ""):
            t = sum(r["points"] for r in F["score"] if r.get("unit", "") == u and not re.search(r"\b(?:additional|bonus|extra) ", r["t"], re.I))
            if t:
                print(f"  together {t:g}{u or ' points'}{uneven(B, t, u)}")
    if F["ask"]:
        print("QUESTIONS FOR THE BUYER" + (" (THE DATE FOR THESE HAS PASSED)" if (F["ask_days"] or 0) < 0 else "") + ":")
        for q, i in F["ask"]:
            print(f"  {q}" + (f" (#{i})" if i else ""))
    if B.get("missing"):
        print("NAMED IN THE RFP BUT NOT GIVEN TO US: " + ", ".join(k for k, _ in B["missing"]))
    a = B.get("advice")
    if a:
        print(f"CLAUDE'S RECOMMENDATION, {a['on']}: {a['say']}" + (". THE FACTS HAVE CHANGED SINCE: write it again" if a["now"] != F["now"] else ""))
        for k in ("why", "takes"):
            for x in a.get(k, []):
                print(f"  {k}: {x}")
    D = B.get("decisions", [])
    print(f"DECIDED: {'to bid' if D[-1]['what'] == 'bid' else 'not to bid'}, {D[-1]['by']}, {D[-1]['on']}: {D[-1]['why']}" if D else f"NOT DECIDED. That is a person's to do: bid {J['name']} --decide bid --by \"their name\" --why \"...\"")
    out = o.out or os.path.join(path, "bid.html")
    A.put(out, page(b, J, B, F))
    print(f"Wrote {out}")


def advise(o, B, F):
    import sys
    try:
        d = json.load(sys.stdin) if o.file == "-" else A.load(o.file)
    except (ValueError, RecursionError) as e:
        raise Bad(f"the recommendation isn't good JSON: {e}")
    if not isinstance(d, dict) or set(d) - {"say", "why", "takes", "ask"} or d.get("say") not in ("bid", "no bid", "bid if"):
        raise Bad('a recommendation looks like {"say": "bid", "no bid" or "bid if", "why": ["..."], "takes": ["..."], "ask": ["..."]}')
    for k in ("why", "takes", "ask"):
        d[k] = [d[k]] if isinstance(d.get(k), str) else d.get(k) or []
        if not isinstance(d[k], list) or not all(isinstance(x, str) and x.strip() for x in d[k]):
            raise Bad(f"{k} is a list of sentences")
    if not d["why"]:
        raise Bad("give the reasons in why")
    said = " ".join(d["why"] + d["takes"])
    if CHANCE.search(said):
        raise Bad("nobody can know the chance of winning. Leave it out, and say what the facts show")
    have = {r["n"] for r in B["rows"]}
    cited = [int(i) for i in re.findall(r"#(\d+)\b", said)]
    lost = [i for i in cited if i not in have]
    if lost:
        raise Bad(f"there is no row #{lost[0]}")
    if not cited and F["rows"]:
        raise Bad("the reasons have to point at rows of the matrix, such as #12")
    quiet = [r["n"] for r in F["no"] if r["kind"] == "gate" and r["n"] not in cited]
    if quiet and d["say"] != "no bid":
        raise Bad(f"{', '.join('#' + str(i) for i in quiet[:8])} can put us out and we don't meet {'it' if len(quiet) == 1 else 'them'}. Say so in why or takes, by number")
    B["advice"] = {**d, "on": str(A.today()), "now": F["now"]}


# --- the matrix as an Excel file, out and back in ---

HEADS = ["No.", "Where in the RFP", "Section", "Their words", "Kind", "Must", "Do we meet it", "Backed by", "Owner", "What is missing, or what it takes", "Question in their form", "Where our response covers it", "Note"]
EDIT = {7: "meets", 8: "from", 9: "owner", 10: "need", 12: "where", 13: "note"}


def cells(r):
    return {"meets": r.get("meets", "").capitalize(), "from": ", ".join(r.get("from", [])) or (f"{r['by']} said" if r.get("by") else ""), "owner": r.get("owner", ""), "need": r.get("need", ""), "where": r.get("where", ""), "note": r.get("note", "")}


def sheet(o, b, path, J, B):
    if not o.out.lower().endswith(".xlsx"):
        raise Bad("--out has to end in .xlsx")
    L = [r for r in B["rows"] if r.get("kind") or r in unsorted_(B)]
    if not L:
        raise Bad("nothing in the matrix yet")
    covered = cover({**J}, {"rows": [{k: v for k, v in r.items() if k != "where"} for r in L]})
    rows, lists, snap = [], {}, {}
    for k, r in enumerate(L, 5):
        c = snap[str(r["n"])] = cells(r)
        if r.get("kind") != "score":
            lists[k, 7] = [m.capitalize() for m in MEETS]
        rows.append([str(r["n"]), (r["file"] + ", " if len(B["files"]) > 1 else "") + place(r), r["head"], r["t"], KINDS.get(r.get("kind"), "Not sorted yet"), "Yes" if r["must"] else "No", c["meets"], c["from"], c["owner"], c["need"], covered[r["n"]][1], c["where"], c["note"]])
    B["sheets"] = B.get("sheets", 0) + 1
    A.save(os.path.join(path, "rfp", f"sheet {B['sheets']}.json"), snap)
    keep(path, B)
    out = sum(bool(r.get("out") or r.get("theirs") and not r.get("kind")) for r in B["rows"])
    note = f"Sheet {B['sheets']}, {A.today()}. Fill in the shaded columns and leave the others. \"Backed by\" takes numbers from the answer library, such as A12, or \"Dana Reyes said\"." + (f" {out} more passages were left out as information or the buyer's own duties." if out else "")
    A.put(o.out, files.workbook("Matrix", f"{J['customer']}: what the RFP asks for", note, HEADS, rows, [6, 24, 26, 70, 20, 7, 13, 18, 18, 38, 24, 28, 30], tuple(EDIT), lists, True))
    print(f"Wrote {o.out}: {A.many(len(L), 'row')}. Take it back in with: matrix {J['name']} --back <file> --by \"who filled it in\"")


def back(o, b, path, J, B):
    if not o.by:
        raise Bad("say who filled it in: --by \"Dana Reyes\"")
    o.by = A.signed(b, o.by)
    f = files.read(o.back)
    s = next((x for x in getattr(f, "sheets", []) if x.get(4, 1) == HEADS[0] and x.get(4, 4) == HEADS[3]), None)
    m = s and re.match(r"Sheet (\d+)", s.get(2, 1))
    if not s or any(s.get(4, c) != h for c, h in enumerate(HEADS, 1)) or not m:
        raise Bad("this isn't a matrix made by: matrix --out, or its columns were moved")
    if not s.get(1, 1).startswith(J["customer"] + ":"):
        raise Bad(f"this matrix is for another RFP: {s.get(1, 1)}")
    snap = A.load(os.path.join(path, "rfp", f"sheet {m[1]}.json"))
    if snap is None:
        raise Bad(f"this matrix is for another RFP of {J['customer']}, or an older copy")
    rows, done, bad, seen = {str(r["n"]): r for r in B["rows"]}, 0, [], set()
    flat = lambda v: " ".join(str(v).split())
    for k in range(5, s.size()[0] + 1):
        num = s.get(k, 1)
        if not any(s.get(k, c) for c in range(1, len(HEADS) + 1)):
            continue
        r = rows.get(num)
        if not r or num not in snap or norm(s.get(k, 4)) != norm(r["t"]):
            bad.append(f"row {k}: " + ("a new line. If its words are in the RFP, add it with matrix and \"words\"" if not num else f"the number or the words of #{num} were changed, so it can't be matched") + (f": {A.short(s.get(k, 4), 80)}" if s.get(k, 4) else ""))
            continue
        if num in seen:
            bad.append(f"row {k}: #{num} is in the sheet twice. The first one was used")
            continue
        seen.add(num)
        was, now, d = snap[num], cells(r), {}
        for c, name in EDIT.items():
            v = s.get(k, c)
            if flat(v) == flat(was[name]) or flat(v) == flat(now[name]):
                continue
            if flat(now[name]) != flat(was[name]):
                bad.append(f"#{num} {HEADS[c - 1]}: \"{A.short(v, 60)}\" here, but it was changed to \"{A.short(now[name], 60)}\" since this sheet was made. Ask which is right")
                continue
            d[name] = v
        if not d:
            continue
        if r.get("out"):
            bad.append(f"#{num}: was left out since this sheet was made")
            continue
        try:
            if "from" in d:
                v = d.pop("from")
                ids = re.findall(r"\b[AD]\d+(?::\d+)?\b", v)
                m = re.fullmatch(r"(.+?) (?:said|says so)", v.strip())
                if m and not ids:
                    d.update({"by": m[1], "from": []})
                elif v and re.sub(r"\b[AD]\d+(?::\d+)?\b|[\s,;.&]|\band\b", "", v):
                    raise Bad(f"\"{A.short(v, 60)}\" isn't a number from the library. Add it there first, with doc or add")
                else:
                    d.update({"from": ids, "by": ""})
            if d.get("meets", "").lower() in ("yes", "partly") and not (d["from"] if "from" in d else r.get("from")) and not d.get("by"):
                d["by"] = o.by
            check(b, r, d)
            done += 1
        except Bad as e:
            bad.append(f"#{num}: {e}")
    gone = [n for n in snap if n not in seen]
    keep(path, B)
    print(f"{A.many(done, 'row')} changed by {o.by}")
    if gone:
        print(f"{A.many(len(gone), 'row')} missing from the sheet and left as they were: " + ", ".join("#" + n for n in gone[:20]))
    if bad:
        print("NOT TAKEN IN:")
        for x in bad:
            print("  " + x)
    return 1 if bad else 0


# --- the page ---

HTML = """<!DOCTYPE html>
<html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>%s</title><style>%s</style></head>
<body><header class="band"><h1>%s</h1><p class="by">%s</p></header><main>%s</main></body></html>
"""

CSS = """
.band .by{margin:10px 0 0;font-size:17px}
main{max-width:1232px;margin:0 auto;padding:38px 16px 90px}h2{margin:52px 0 4px}h3{font:600 16px/1.4 var(--text);margin:26px 0 2px}main p{margin:0}.band a{color:inherit}.dim{color:var(--dim)}.lede{color:var(--dim);max-width:70ch;margin:0 0 14px!important}
.sum{display:grid;grid-template-columns:repeat(4,minmax(0,1fr));margin:0 0 30px;border-top:1px solid var(--ink);border-bottom:1px solid var(--line)}.sum div{padding:18px 24px 20px}.sum div+div{border-left:1px solid var(--line)}.sum div:first-child{padding-left:0}
.sum dt{font:500 46px/1 var(--display);letter-spacing:-.01em;font-variant-numeric:lining-nums}.sum dd{margin:9px 0 0;color:var(--dim);line-height:1.35}.sum .hot dt{color:var(--hot)}
.bar{display:flex;height:10px;border-radius:5px;overflow:hidden;margin:4px 0 12px;gap:2px}.bar i{display:block}.b1{background:var(--good)}.b2{background:color-mix(in srgb,var(--good) 45%,var(--bg))}.b3{background:var(--s1)}.b4{background:var(--edge)}.b5{background:var(--ember)}
.key{display:flex;flex-wrap:wrap;gap:6px 22px;margin:0;padding:0;list-style:none;color:var(--dim)}.key i{display:inline-block;width:10px;height:10px;border-radius:3px;margin-right:7px}.key b{color:var(--ink);font-weight:600}
.r{display:grid;grid-template-columns:52px minmax(0,1.5fr) minmax(0,1fr);gap:4px 28px;padding:15px 0;border-bottom:1px solid var(--line);align-items:start}.r.w{grid-template-columns:52px minmax(0,1.7fr) minmax(0,1fr) minmax(0,.8fr)}.no{color:var(--dim);font-variant-numeric:tabular-nums;text-decoration:none}a.no:hover{color:var(--ink)}
.r .at{display:block;color:var(--dim);font-size:15px;margin-top:5px}.r .t{white-space:pre-line;max-width:74ch}.r .st{font-weight:600}.r span.l{display:block;margin-top:4px}
.pts{border-collapse:collapse;width:100%;max-width:860px;margin-top:8px}.pts td{padding:9px 0;border-bottom:1px solid var(--line);vertical-align:middle}.pts .v{text-align:right;width:92px;font-variant-numeric:tabular-nums;font-weight:600;padding-right:20px}.pts .g{width:38%}.pts .g i{display:block;height:8px;border-radius:2px;background:var(--s1)}.pts tr:last-child td{border-bottom:0}
.list{margin:8px 0 0;padding:0;list-style:none;max-width:80ch}.list li{padding:9px 0;border-bottom:1px solid var(--line)}
.rec{border-top:1px solid var(--ink);margin-top:56px;padding-top:4px}.rec h2{margin-top:18px}.rec h2:not(:first-child){margin-top:40px}.rec .say{font:500 30px/1.15 var(--display);margin:4px 0 8px}
.sign{display:grid;grid-template-columns:2fr 2fr 1fr;gap:34px;margin-top:44px;color:var(--dim);font-size:15px}.sign span{border-top:1px solid var(--edge);padding-top:7px}
details{margin-top:14px}summary{cursor:pointer;color:var(--dim)}
@media(max-width:860px){.sum{grid-template-columns:1fr 1fr}.sum div{padding:14px 16px 16px}.sum div:nth-child(odd){padding-left:0;border-left:0}.sum div:nth-child(n+3){border-top:1px solid var(--line)}.r,.r.w{grid-template-columns:40px minmax(0,1fr)}.r>:nth-child(n+3){grid-column:2}.pts .g{display:none}.sign{grid-template-columns:1fr}}
@media print{:root,:root:where(:not([data-theme=light])){color-scheme:light;--bg:#fff;--raise:#fff;--ink:#16121f;--dim:#565064;--line:#d8d4de;--edge:#8d84a0;--hot:#9c3209;--good:#0d7a6c;--s1:#6a4fb3}
@page{margin:16mm 14mm}body{font-size:10.5pt}main{padding:14px 0 0;max-width:none}.band{padding:0 0 10px}h1{font-size:28pt}h2{font-size:15pt;margin-top:24px;break-after:avoid}.sum dt{font-size:26pt}.r,.list li,.pts tr,.sum,.sign{break-inside:avoid}.r .at,.sign{font-size:9pt}.bar,.key i,.pts .g i,.need::before{print-color-adjust:exact;-webkit-print-color-adjust:exact}a{color:inherit}.band .by{color:#333}.all{break-before:page}}
"""


def page(b, J, B, F):
    E = lambda s: html.escape(str(s))
    long = lambda s: f"{date.fromisoformat(s):%B} {date.fromisoformat(s).day}, {date.fromisoformat(s).year}"
    row = {r["n"]: r for r in F["rows"]}
    link = lambda s: re.sub(r"#(\d+)\b", lambda m: f'<a class="no" href="#r{m[1]}">#{m[1]}</a>' if int(m[1]) in row else m[0], s)
    at = lambda r: f'<span class="at">{E(place(r))}{", " + E(r["head"]) if r["head"] else ""}</span>'
    li = lambda L: '<ul class="list">' + "".join(f"<li>{x}</li>" for x in L) + "</ul>"
    word = {"yes": "Yes", "partly": "Partly", "no": "No", "unknown": "Not known yet"}

    def behind(r):
        out = []
        for i in r.get("from", []):
            try:
                t, where, old, x = b.source(i)
                out.append(f"{i}: " + A.short(x["q"].replace("{customer}", "the customer") if x else f"{b.docs[i.partition(':')[0]]['title']}", 90))
            except Bad:
                out.append(f"{i}: retired since")
        return out + ([f"{r['by']} says so"] if r.get("by") else [])

    def brief(r):
        return f'<div class="r"><a class="no" href="#r{r["n"]}">{r["n"]}</a><div><p class="t">{E(plain(r["t"]))}</p>{at(r)}</div><div>' + (f"<p>{E(r['need'])}</p>" if r.get("need") else '<p class="dim">Nobody has said what it would take</p>' if r.get("meets") != "unknown" else "") + (f'<span class="l dim">{E(r["owner"])} to say</span>' if r.get("owner") and r.get("meets") == "unknown" else f'<span class="l dim">Owner: {E(r["owner"])}</span>' if r.get("owner") else '<span class="l dim">No owner yet</span>') + "</div></div>"

    H = []
    n, back_ = len(F["need"]), len(F["backed"])
    due = F["due_at"]
    if F["left"]:
        H.append(f'<p class="need" style="margin-bottom:26px">{A.many(len(F["left"]), "passage")} of the RFP still to be sorted, and not counted here</p>')
    d, out = F["days"], [r for r in F["no"] if r["kind"] == "gate"]
    H.append('<dl class="sum">' + "".join(f'<div{" class=hot" if hot else ""}><dt>{a}</dt><dd>{t}</dd></div>' for a, t, hot in (
        (max(d, 0) if d is not None else "?", ("day" if d == 1 else "days") + f" to the deadline, {long(J['due'])}" if d is not None and d >= 0 else "days left, the deadline has passed" if d is not None else "no deadline set", d is not None and d < 7),
        (len(F["no"]), ("must we don't meet" if len(F["no"]) == 1 else "musts we don't meet") + (f", {'and it puts' if len(F['no']) == 1 else f'and {len(out)} of them ' + ('puts' if len(out) == 1 else 'put')} the bid out" if out else ", none of which puts the bid out" if F["no"] else ""), F["no"]),
        (len(F["unknown"]) + len(F["partly"]), "musts we can't fully show yet" if F["partly"] else "musts we can't show yet", False),
        (pct(back_, n) if n else "?", f"of what they ask for is backed by an answer or document in date, {back_} of {n}", False))) + "</dl>")
    C = [("b1", "backed and in date", back_), ("b2", "a yes on someone's word, or to look at again", sum(r["meets"] == "yes" for r in F["need"]) - back_), ("b3", "met in part", sum(r["meets"] == "partly" for r in F["need"])), ("b4", "not known yet", sum(r["meets"] == "unknown" for r in F["need"])), ("b5", "not met", sum(r["meets"] == "no" for r in F["need"]))]
    if n:
        H.append('<div class="bar" aria-hidden="true">' + "".join(f'<i class="{c}" style="flex:{k}"></i>' for c, _, k in C if k) + '</div><ul class="key">' + "".join(f'<li><i class="{c}"></i><b>{k}</b> {t}</li>' for c, t, k in C if k) + "</ul>")
    if due:
        H.append(f'<h2>How the deadline is written</h2><p class="lede">{E(gist(due))}<span class="at"> ({E(place(due))})</span></p>')
    for k, t, lede in (("no", "Musts we don't meet", "Those that would put the bid out come first."), ("partly", "Musts we meet in part", ""), ("unknown", "Musts we can't show yet", "Nothing in the library and nobody asked yet, or waiting for the person named.")):
        near, far = apart(F[k]) if k == "unknown" and len(F[k]) > 15 else (F[k], [])
        if F[k]:
            H.append(f"<h2>{t}</h2>" + (f'<p class="lede">{lede}</p>' if lede else "") + "".join(brief(r) for r in near) + "".join(f'<div class="r"><span></span><div><p class="t">{len(L)} more {("waits" if len(L) == 1 else "wait") + " for " + E(who) if who else "with nobody named yet"}</p></div><p class="dim">{link(spans(r["n"] for r in L))}</p></div>' for who, L in owed(far)))
    if F["look"]:
        H.append('<h2>Look at these again</h2>' + li(f'<a class="no" href="#r{r["n"]}">#{r["n"]}</a> {E(gist(r, 120))}<br><span class="need">{E("; ".join(w))}</span>' for r, w in F["look"]))
    if F["score"]:
        top = max(r["points"] for r in F["score"]) or 1
        name = lambda r: re.sub(r"^\W*(?:sec\w*\.?\s*)?[\d.]+\s+|\W*\(?\b[\d.]+\s*(?:%|points?|pts|percent)\)?.*$|\s*\|.*$", "", r["t"].split("\n")[0], flags=re.I).strip(" -–:|") or r["head"]
        H.append('<h2>Where the points are</h2><table class="pts">' + "".join(f'<tr><td>{E(A.short(name(r), 110))}{f"""<br><span class="dim">{E(r["note"])}</span>""" if r.get("note") else ""}</td><td class="v">{r["points"]:g}{r.get("unit", "")}</td><td class="g"><i style="width:{100 * r["points"] / top:.0f}%"></i></td></tr>' for r in F["score"]) + "</table>")
    if F["ask"]:
        past = F["ask_days"] is not None and F["ask_days"] < 0
        H.append("<h2>Ask the buyer</h2>" + (f'<p class="{"need" if past else "lede"}">{"The last day for questions was" if past else "Questions are taken until"} {long(B["ask_by"])}{"" if past else ", " + days(F["ask_days"])}</p>' if B.get("ask_by") else '<p class="need">No date set for questions</p>') + li(E(q) + (f' <a class="no" href="#r{i}">#{i}</a>' if i else "") for q, i in F["ask"]))
    if B.get("missing"):
        H.append('<h2>Named in the RFP, but not given to us</h2>' + li(f"{E(k)} <span class=\"dim\">({E(w)})</span>" for k, w in B["missing"]))
    a, D = B.get("advice"), B.get("decisions", [])
    H.append('<section class="rec" id="rec">')
    if a:
        H.append(f'<h2>What Claude recommends</h2><p class="say">{dict([("bid", "Bid"), ("no bid", "Don’t bid"), ("bid if", "Bid, if")])[a["say"]]}</p>' + (f'<p class="need">The facts have changed since this was written on {long(a["on"])}</p>' if a["now"] != F["now"] else "") + li(link(E(x)) for x in a["why"]) + ("<h3>What it would take</h3>" + li(link(E(x)) for x in a["takes"]) if a.get("takes") else ""))
    if D:
        x = D[-1]
        late = f". {A.many(x['unsorted'], 'passage')} not sorted at the time" if x["unsorted"] else ""
        H.append(f'<h2>Decided</h2><p class="say">{"We bid" if x["what"] == "bid" else "We don’t bid"}</p><p>{link(E(x["why"]))}</p><p class="dim" style="margin-top:6px">{E(x["by"])}, {long(x["on"])}{late}</p>' + ("<h3>Before that</h3>" + li(f'{"To bid" if y["what"] == "bid" else "Not to bid"}: {E(y["why"])} <span class="dim">{E(y["by"])}, {long(y["on"])}</span>' for y in reversed(D[:-1])) if D[1:] else ""))
    else:
        H.append('<h2>The decision</h2><p class="dim">Nobody has decided yet.</p><div class="sign"><span>Bid or not, and why</span><span>Decided by</span><span>Date</span></div>')
    H.append("</section>")
    for i, (k, t, L) in enumerate([(k, t, L) for k, t in KINDS.items() for L in [[r for r in F["rows"] if r["kind"] == k]] if L]):
        if L:
            H.append(f"<h2{' class=all' if not i else ''}>{t}</h2>" + "".join(f'<div class="r w" id="r{r["n"]}"><span class="no">{r["n"]}</span><div><p class="t">{E(plain(r["t"]))}</p>{at(r)}</div><div>' + (f'<p class="st{" need" if r.get("meets") == "no" else ""}">{word[r["meets"]]}</p>' if r.get("meets") else f'<p class="st">{r["points"]:g}{r.get("unit") or " points"}</p>' if r.get("points") else "") + "".join(f'<span class="l dim">{E(x)}</span>' for x in behind(r)) + (f'<span class="l">{E(r["need"])}</span>' if r.get("need") else "") + (f'<span class="l dim">{E(r["note"])}</span>' if r.get("note") else "") + ("" if r["must"] else '<span class="l dim">Wanted, not a must</span>') + "</div><div>" + (f'<p>{E(r["owner"])}</p>' if r.get("owner") else "") + (f'<span class="l dim">{E(F["cover"][r["n"]][1])}</span>' if F["cover"][r["n"]][1] else "") + "</div></div>" for r in L))
    for L, t in ((F["out"], "left out, with the reason"), (F["theirs"], "read as the buyer’s own duty")):
        if L:
            H.append(f'<details><summary>{A.many(len(L), "passage")} {t}</summary>' + "".join(f'<div class="r"><span class="no">{r["n"]}</span><div><p class="t">{E(gist(r, 300))}</p>{at(r)}</div><p class="dim">{E(r.get("out", ""))}</p></div>' for r in L) + "</details>")
    with open(os.path.join(os.path.dirname(os.path.abspath(__file__)), "look.css"), encoding="utf-8") as f:
        css = f.read()
    title = f"{J['customer']}: " + ("bid or not" if not D else "we bid" if D[-1]["what"] == "bid" else "we don’t bid")
    says = {"bid": "to bid", "no bid": "not to bid", "bid if": "to bid, on conditions"}
    state = f'Decided by {D[-1]["by"]} on {long(D[-1]["on"])}. ' if D else "Nobody has decided yet. " + (f'<a href="#rec">Claude recommends {says[a["say"]]}</a>{", but the facts have changed since" if a["now"] != F["now"] else ""}. ' if a else "")
    sub = f"{A.many(len(F['musts']), 'must')} among {A.many(len(F['rows']), 'thing')} the RFP asks for, as of {long(str(A.today()))}"
    return HTML % (E(title), css + CSS, E(title), (state if not D else E(state)) + E(sub), "\n".join(H))


# --- hooks for the other commands ---

def waiting(b, customer):
    """The one job of this customer that has an RFP and no questions yet, for open to join."""
    j, hit = b.p("jobs"), []
    for x in sorted(os.listdir(j)) if os.path.isdir(j) else []:
        if os.path.exists(os.path.join(j, x, "bid.json")):
            J = A.load(os.path.join(j, x, "job.json")) or {}
            if J.get("customer") == customer and not J.get("questions"):
                hit.append(x)
    if len(hit) > 1:
        raise Bad(f"{len(hit)} RFPs of {customer} have no questions yet: {', '.join(hit)}. Say which one this belongs to with --name, or give it a new name")
    return hit[0] if hit else None


def line(path, J, short=False):
    """What status and export say about the matrix."""
    B = A.load(os.path.join(path, "bid.json"))
    if not B:
        return
    D, L, c = B.get("decisions", []), [r for r in ours(B) if r["kind"] != "score" and r["must"]], cover(J, B)
    open_ = [r for r in L if c[r["n"]][0] != "yes"]
    print("RFP: " + ("decided to bid" if D and D[-1]["what"] == "bid" else "DECIDED NOT TO BID" if D else "nobody has decided to bid yet") + (f" ({D[-1]['by']}, {D[-1]['on']})" if D else "") + f". {len(L) - len(open_)} of {A.many(len(L), 'must')} covered in the response" + (f". Not yet: {', '.join('#' + str(r['n']) for r in open_[:15])}{f' and {len(open_) - 15} more' if len(open_) > 15 else ''} (matrix {J['name']} --show uncovered)" if open_ else "") + (f". {len(unsorted_(B))} not sorted" if unsorted_(B) else ""))


def commands(cmd, answers):
    global A
    A = answers
    N = lambda t: ("--n", dict(type=int, default=None, help=t))
    cmd("rfp", rfp, ("file", dict(nargs="*")), ("--customer", {}), ("--name", dict(help="what to call this job")), ("--add", dict(metavar="JOB", help="put files or dates with a job that is there already, such as an addendum")), ("--due", dict(help="the day proposals are due")), ("--ask-by", dict(help="the last day for questions to the buyer")), ("--alias", dict(action="append", help="another name of this customer")), ("--look", dict(action="store_true", help="show what would be found, save nothing")), ("--n", dict(type=int, default=60)))
    cmd("matrix", matrix, ("job", {}), ("file", dict(nargs="?", help="sorted rows as JSON, or - to read them from the input")), N("how many to show"), ("--only", dict(nargs="+", help="these rows, whole")), ("--show", dict(choices=("ours", "uncovered", "theirs", "out", "all", "passed"), help="passed is what the RFP says that no row holds")), ("--after", dict(type=int, default=0, help="go on after this row")), ("--out", dict(help="write the matrix to this .xlsx")), ("--back", dict(help="take in a matrix someone worked in")), ("--by", dict(help="who filled it in")))
    cmd("bid", bid, ("job", {}), ("file", dict(nargs="?", help="Claude's recommendation as JSON, or -")), ("--decide", dict(choices=("bid", "no"))), ("--by", dict(help="who decided")), ("--why", dict(help="their reason")), ("--out", dict(help="where to write the page")))
