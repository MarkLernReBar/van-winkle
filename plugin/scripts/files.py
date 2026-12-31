"""Reads questionnaires out of Excel, Word and CSV files, and writes answers back into the same file.

Every file becomes sheets of cells. A Word table is a sheet; the running text of a Word file is one more
sheet, with each paragraph in column A and whatever follows a question in column B.
Writing changes only the cells it is given: the rest of the file is copied byte for byte."""
import csv, io, itertools, re, zipfile, zlib
from datetime import datetime, timedelta
from xml.parsers import expat
from xml.sax.saxutils import escape

import rich

LIMIT = 120 * 1024 * 1024
csv.field_size_limit(LIMIT)


class Bad(Exception):
    pass


def col(s):
    n = 0
    for c in s:
        n = n * 26 + ord(c) - 64
    return n


def letter(n):
    s = ""
    while n:
        n, r = divmod(n - 1, 26)
        s = chr(65 + r) + s
    return s


def ref(s):
    m = re.fullmatch(r"\$?([A-Z]{1,3})\$?(\d+)", s.strip().upper())
    if not m:
        raise Bad(f"'{s}' is not a cell")
    return int(m[2]), col(m[1])


def area(s):
    a, _, b = s.replace("$", "").partition(":")
    if re.fullmatch(r"[A-Za-z]+", a):
        return 1, col(a.upper()), 1048576, col((b or a).upper())
    r1, c1 = ref(a)
    r2, c2 = ref(b or a)
    return r1, c1, r2, c2


# --- XML, with the place of every element in the file ---

class Node:
    __slots__ = ("tag", "pre", "at", "a", "inner", "close", "b", "kids", "text", "up")

    @classmethod
    def none(cls):
        n = cls()
        n.at, n.kids = {}, []
        return n

    def all(self, *tags):
        for k in self.kids:
            if k.tag in tags:
                yield k
            yield from k.all(*tags)

    def kid(self, tag):
        return next((k for k in self.kids if k.tag == tag), None)


def tree(data):
    """a..b is the whole element, inner..close what is inside it, all in bytes."""
    p = expat.ParserCreate()
    p.buffer_text = True
    top = Node()
    top.tag, top.kids, top.text, top.pre, top.at, top.up = "", [], "", "", {}, None
    stack = [top]

    def start(name, at):
        n = Node()
        n.pre, _, n.tag = name.rpartition(":")
        n.pre += ":" if n.pre else ""
        n.at, n.kids, n.text, n.up = at, [], "", stack[-1]
        i = n.a = p.CurrentByteIndex
        quote = 0
        while True:
            c = data[i]
            if quote:
                quote = 0 if c == quote else quote
            elif c in (34, 39):
                quote = c
            elif c == 62:
                break
            i += 1
        n.inner = i + 1
        n.close = n.b = n.inner if data[i - 1] == 47 else -1
        stack[-1].kids.append(n)
        stack.append(n)

    def end(name):
        n = stack.pop()
        if n.b < 0:
            n.close = p.CurrentByteIndex
            n.b = data.index(b">", n.close) + 1

    def chars(s):
        stack[-1].text += s

    def doctype(*a):
        raise Bad("this file declares its own document type, which Office files never do. Not opened")

    p.StartElementHandler, p.EndElementHandler, p.CharacterDataHandler, p.StartDoctypeDeclHandler = start, end, chars, doctype
    try:
        p.Parse(data, True)
    except expat.ExpatError as e:
        raise Bad(f"part of the file is damaged: {e}")
    return top


def splice(data, edits):
    out, last = [], 0
    for a, b, new in sorted(edits, key=lambda e: (e[0], e[1])):
        if a < last:
            raise Bad("two answers landed on the same place")
        out += [data[last:a], new.encode("utf-8")]
        last = b
    return b"".join(out + [data[last:]])


def _grow(data, n, new):
    """The file with something added at the end of this element, which may have been empty."""
    if n.b == n.inner:
        return splice(data, [(n.a, n.b, data[n.a:n.inner].decode().rstrip("/> ") + f">{new}</{n.pre}{n.tag}>")])
    return splice(data, [(n.close, n.close, new)])


def clean(s):
    return re.sub(r"[\x00-\x08\x0b\x0c\x0e-\x1f\ufffe\uffff]", "", str(s).replace("\r\n", "\n").replace("\r", "\n"))


class Sheet:
    def __init__(self, name, hidden=False):
        self.name, self.hidden = name, hidden
        self.cells, self.lists, self.merged, self.formulas = {}, [], [], set()
        self.unworked = {}  # formulas saved without their result
        self._size = 0, 0, 0
        self.marks = []
        self.wing = set()  # cells in the Wingdings font, where an X would show as something else
        self.inner = {}  # cells that end in "Response:", and what stands after it. That place is column c + IN

    def get(self, r, c):
        return self.cells.get((r, c), "")

    def options(self, r, c):
        for (r1, c1, r2, c2), o in self.lists:
            if r1 <= r <= r2 and c1 <= c <= c2:
                return o
        return None

    def home(self, r, c):
        for r1, c1, r2, c2 in self.merged:
            if r1 <= r <= r2 and c1 <= c <= c2:
                return r1, c1
        return r, c

    def size(self):
        if self._size[0] != len(self.cells):
            self._size = len(self.cells), max((r for r, c in self.cells), default=0), max((c for r, c in self.cells), default=0)
        return self._size[1:]

    def becomes(self, puts):
        """The text of each cell once the answers are in: {(row, column): text}"""
        out = {}
        for (r, c), v in sorted(puts.items()):
            k = r, c - IN if c > IN else c
            old = out.get(k, self.get(*k))
            out[k] = into(old, v) if c > IN else tick(old, v) if v in choices(old) else v
        return out


IN = 1000
MARK = re.compile(r"[xX✓✔√☒☑■●•*1]|yes|y|true", re.I)
_MEET = r"(compl(y|ies|iant)|meets?|met|support(ed)?|available|accept(ed)?|included|applicable|implemented)"
CHOICE = re.compile(rf"yes|no|y|n|n\.?/?a\.?|in[- ]?part|partial(ly)?|partly|full(y)?|none|not at all|don.?t know|unknown|planned( ?\(.*\))?|in progress|roadmap|(fully?|partial(ly)?|partly|non[- ]?|not|does not|do not|cannot) ?{_MEET}|{_MEET}|complete|exceeds?|reject(ed)?|agree|disagree|unsupported|unavailable|standard|custom(i[sz](ed|ation))?|configur(ed|able|ation)|out[- ]of[- ]the[- ]box|third[- ]party|compensating control|[fpc]c?|nc|oui|non|partiel(lement)?|ja|nein|teilweise|s[ií]|sim|não", re.I)
AGAINST = re.compile(r"no\b|n$|n\.?/?a|non|not\b|none|nc$|does not|cannot|reject|un(avail|supp)|disagree|nein|não|0$", re.I)
TALK = re.compile(r"comment|remark|note|detail|evidence|date|weight|score|\bid\b|name|owner|answer|response|question", re.I)


def marks(s):
    """Some forms have a column for Yes, one for No and one for N/A, to put an X in. Those become one choice,
    kept in the first of the columns. s.marks: (first row, last row, first column, {choice: column}, the mark)."""
    s.marks = []
    R, W = s.size()
    rows = {}
    for (r, c), v in s.cells.items():
        rows.setdefault(r, {})[c] = v
    heads = []
    for r, row in sorted(rows.items()):
        name = {c: " ".join(v.split()).strip(" :?.") for c, v in row.items()}
        hit = {c for c in row if len(row[c]) < 28 and CHOICE.fullmatch(name[c]) and row[c].strip().lower() != "no."}
        for c in sorted(row):  # ratings: 0 1 2 3 4 5
            n = 0
            while re.fullmatch(r"\d", name.get(c + n, "")) and int(name[c + n]) == int(name[c]) + n:
                n += 1
            if n > 2 and not name.get(c - 1, "").isdigit():
                hit |= set(range(c, c + n))
        if len(hit) < 2:
            continue
        runs_ = [[]]
        for c in sorted(row):
            if c < min(hit) or c > max(hit):
                continue
            if c in hit or len(row[c]) < 24 and not TALK.search(row[c]) and not runs_[-1] == []:
                runs_[-1].append(c)
            else:
                runs_.append([])
        for cs in runs_:
            while cs and cs[-1] not in hit:
                cs.pop()
            low = [name[c].lower() for c in cs]
            if not 2 <= len(cs) <= 8 or len(set(low)) < len(low) or cs[-1] - cs[0] > 2 * len(cs) or not any(map(AGAINST.match, low)) and not low[0].isdigit():
                continue
            if any(asks(v) or len(v) > 90 or v.endswith(".") and len(v) > 9 for c, v in row.items() if c < cs[0]):
                continue
            heads.append((r, cs, [name[c] for c in cs]))
    for k, (r, cs, names) in enumerate(heads):
        end = next((h[0] - 1 for h in heads[k + 1:] if h[0] > r), R)
        fine = lambda v: not v or len(v) < 6 and (MARK.fullmatch(v) or v in BOX)
        odd = next((i for i in range(r + 1, end + 1) if not all(fine(s.get(i, c)) for c in cs)), None)
        if odd and end < R and odd >= end - 1:  # the headings of the next block, above its row of choices
            end = odd - 1
        elif odd:
            continue
        body = [s.get(i, c) for i in range(r + 1, end + 1) for c in cs]
        if end - r < 1:
            continue
        used = [v for v in body if v and v not in BOX and v not in "☒☑"]
        s.marks.append((r + 1, end, cs[0], dict(zip(names, cs)), max(set(used), key=used.count) if used else "X"))
        for i in range(r + 1, end + 1):
            on = [n for n, c in zip(names, cs) if s.get(i, c) and s.get(i, c) not in BOX]
            for c in cs:
                s.cells.pop((i, c), None)
            if on:
                s.cells[i, cs[0]] = on[0] if len(on) == 1 else " and ".join(on)
        for c in cs[1:]:
            s.cells.pop((r, c), None)
        s.cells[r, cs[0]] = " / ".join(names)
        s.lists.insert(0, ((r + 1, cs[0], end, cs[0]), names))


def settle(s):
    """Boxes to tick inside one cell, and cells with room after "Response:"."""
    for (r, c), v in s.cells.items():
        o = choices(v)
        if o and s.options(r, c) is None:
            s.lists.append(((r, c, r, c), o))
        m = SLOT.fullmatch(v)
        if m:
            s.inner[r, c] = m[2].strip(" \t\n_")


def marked(s, r, c, v):
    """Where the X for this choice goes, or None when the cell just takes the words. {column: mark, or "" to clear}"""
    for a, b, first, cols, mark in s.marks:
        if a <= r <= b and c == first and v in cols:
            return {k: mark if n == v else "" for n, k in cols.items()}
    return None


class Office:
    def __init__(self, data):
        if data[:4] == b"\xd0\xcf\x11\xe0":
            raise Bad("this is an old .xls or .doc file, or one locked with a password. Save it as .xlsx or .docx without a password")
        try:
            self.zip = zipfile.ZipFile(io.BytesIO(data))
            self.names = set(self.zip.namelist())
        except zipfile.BadZipFile:
            raise Bad("not an Excel or Word file, or it is damaged")
        if sum(i.file_size for i in self.zip.infolist()) > LIMIT:
            raise Bad("too big to open safely")
        try:  # all of it now, so that a damaged picture shows up here and not on the day the answers are due
            self.raw = {i.filename: self.zip.read(i) for i in self.zip.infolist()}
        except (zipfile.BadZipFile, zlib.error, EOFError, RuntimeError, NotImplementedError, ValueError) as e:
            raise Bad(f"part of the file can't be read, so it is damaged or locked: {e}")

    def part(self, name):
        d = self.raw[name]
        m = re.match(rb"""(?:\xef\xbb\xbf)?<\?xml[^>]*encoding=["']([\w.-]+)""", d[:200])
        enc = "utf-16" if d[:2] in (b"\xff\xfe", b"\xfe\xff") else m[1].decode().lower() if m else "utf-8"
        if enc not in ("utf-8", "utf8", "us-ascii"):
            try:
                d = re.sub(r"""encoding=["'][^"']*["']""", 'encoding="UTF-8"', d.decode(enc), count=1).encode()
            except (UnicodeError, LookupError) as e:
                raise Bad(f"part of the file can't be read: {e}")
        return d

    def rels(self, name):
        folder, _, f = name.rpartition("/")
        p = f"{folder}/_rels/{f}.rels"
        if p not in self.names:
            return {}
        out = {}
        for r in tree(self.part(p)).all("Relationship"):
            t = r.at.get("Target", "")
            path = t[1:] if t.startswith("/") else f"{folder}/{t}"
            while "/../" in path:
                path = re.sub(r"[^/]+/\.\./", "", path, count=1)
            out[r.at["Id"]] = path
        return out

    def save(self, changed):
        o = io.BytesIO()
        with zipfile.ZipFile(o, "w", zipfile.ZIP_DEFLATED) as z:
            for i in self.zip.infolist():
                z.writestr(i, changed.get(i.filename) or self.raw[i.filename], compress_type=i.compress_type)
            for n in changed:
                if n not in self.names:
                    z.writestr(n, changed[n])
        return o.getvalue()


class Excel(Office):
    kind = "excel"

    def __init__(self, data):
        super().__init__(data)
        if "xl/workbook.xml" not in self.names:
            raise Bad("not an Excel workbook")
        book = tree(self.part("xl/workbook.xml"))
        rel = self.rels("xl/workbook.xml")
        self.epoch = datetime(1904, 1, 1) if any(p.at.get("date1904") in ("1", "true") for p in book.all("workbookPr")) else datetime(1899, 12, 30)
        self.strings = []
        s = next((v for v in rel.values() if v.endswith("sharedStrings.xml")), None)
        if s in self.names:
            self.strings = [self._text(x) for x in tree(self.part(s)).all("si")]
        self._formats(next((v for v in rel.values() if v.endswith("styles.xml")), None))
        self.sheets, self.paths, self.trees, self.found = [], {}, {}, {}
        for x in book.all("sheet"):
            path = rel.get(next((v for k, v in x.at.items() if k.endswith(":id") or k == "id"), None))
            if path not in self.names or "worksheet" not in path:
                continue
            sh = Sheet(x.at["name"], x.at.get("state", "visible") != "visible")
            self.paths[sh.name] = path
            self._cells(sh, self.part(path))
            self.sheets.append(sh)
        for sh in self.sheets:
            for at in list(sh.unworked):
                self._work_out(sh, at, 0)
        names = {d.at.get("name", "").lower(): d.text for d in book.all("definedName")}
        for sh in self.sheets:
            self._lists(sh, names)
            marks(sh)
            settle(sh)
        self.trees = {}

    @staticmethod
    def _text(n):
        s = "".join(t.text for t in n.all("t") if t.up.tag != "rPh")
        return re.sub("_x([0-9A-Fa-f]{4})_", lambda m: clean(chr(int(m[1], 16))) if not 0xd800 <= int(m[1], 16) < 0xe000 else "", s) if "_x" in s else s

    def _formats(self, path):
        self.fmt, self.wing = [], set()
        if path not in self.names:
            return
        t = tree(self.part(path))
        own = {n.at.get("numFmtId"): n.at.get("formatCode", "") for n in t.all("numFmt")}
        fonts = [next((k.at.get("val", "") for k in x.all("name", "rFont")), "") for g in t.all("fonts") for x in g.kids]
        for g in t.all("cellXfs"):
            for x in g.kids:
                n = x.at.get("fontId", "0")
                if n.isdigit() and int(n) < len(fonts) and "ingdings" in fonts[int(n)]:
                    self.wing.add(len(self.fmt))
                i = x.at.get("numFmtId", "0")
                code = re.sub(r'"[^"]*"|\[[^\]]*\]|\\.', "", own.get(i, ""))
                self.fmt.append("date" if i.isdigit() and 14 <= int(i) <= 17 or i == "22" or re.search(r"[yd]", code, re.I) else "percent" if i in ("9", "10") or "%" in code else "")

    def _value(self, c):
        t, v = c.at.get("t", "n"), c.kid("v")
        if t == "inlineStr":
            return self._text(c)
        if v is None or not v.text:
            return ""
        if t == "s":
            i = int(v.text)
            return self.strings[i] if i < len(self.strings) else ""
        if t == "b":
            return "TRUE" if v.text == "1" else "FALSE"
        if t != "n":
            return v.text
        try:
            f = float(v.text)
            s = int(c.at.get("s", 0))
            how = self.fmt[s] if s < len(self.fmt) else ""
            if how == "date" and 0 < f < 2958466:
                return (self.epoch + timedelta(f)).strftime("%Y-%m-%d")
            if how == "percent":
                return f"{round(f * 100, 6):g}%"
            return str(int(f)) if f.is_integer() and abs(f) < 1e15 else f"{f:.12g}"
        except (ValueError, OverflowError):
            return v.text

    def _cells(self, sh, data):
        t = self.trees[sh.name] = tree(data)
        r = 0
        for row in t.all("row"):
            r, c = int(row.at.get("r", r + 1)), 0
            for x in row.kids:
                if x.tag != "c":
                    continue
                c = ref(x.at["r"])[1] if "r" in x.at else c + 1
                v = self._value(x).strip()
                if x.at.get("s", "0").isdigit() and int(x.at.get("s", 0)) in self.wing:
                    sh.wing.add((r, c))
                    v = "☐" if v and v in "o¨qr£" else "☒" if v and v in "þýxüûTRSV" else v
                elif v == "¨":  # an empty box in a font that was lost
                    v = "☐"
                if v:
                    sh.cells[r, c] = v
                if x.kid("f") is not None:
                    sh.formulas.add((r, c))
                    if not v and x.kid("f").text:
                        sh.unworked[r, c] = x.kid("f").text
        sh.merged = [area(m.at["ref"]) for m in t.all("mergeCell") if "ref" in m.at]
        sh.raw = set(sh.cells)

    def _work_out(self, sh, at, depth):
        """Some programs save a form without the results of its formulas. Forms use lookups to show their questions, so do those."""
        f = sh.unworked.pop(at, None)
        if f is None or depth > 20:
            return sh.get(*at)
        cell = r"(?:(?:'([^']+)'|(\w+))!)?(\$?[A-Z]{1,3}\$?\d+)"

        def value(s):
            m = re.fullmatch(r"LEFT\((.+?),\s*(\d+)\)", s)
            if m:
                return value(m[1])[:int(m[2])]
            m = re.fullmatch(cell, s)
            t = m and (next((x for x in self.sheets if x.name == (m[1] or m[2])), None) if m[1] or m[2] else sh)
            return self._work_out(t, ref(m[3]), depth + 1) if t else ""

        f = re.sub(r'\s*&\s*""$', "", f.strip())
        m = re.fullmatch(r"VLOOKUP\(\s*(LEFT\([^()]+\)|[^,()]+)\s*,\s*(?:'([^']+)'|(\w+))!([$A-Z0-9:]+)\s*,\s*(\d+)\s*,\s*(?:0|FALSE)\s*\)", f, re.I)
        if m:
            key, t = value(m[1].strip()).lower(), next((x for x in self.sheets if x.name == (m[2] or m[3])), None)
            v = ""
            if key and t:
                r1, c1, r2, c2 = area(m[4])
                k = (id(t), r1, r2, c1)
                if k not in self.found:
                    self.found[k] = {}
                    for (r, c), x in sorted(t.cells.items()):
                        if c == c1 and r1 <= r <= r2:
                            self.found[k].setdefault(x.lower(), r)
                r = self.found[k].get(key)
                v = self._work_out(t, (r, c1 + int(m[5]) - 1), depth + 1) if r else ""
        else:
            v = value(f)
        if v:
            sh.cells[at] = v
        return v

    def _lists(self, sh, names):
        for v in self.trees[sh.name].all("dataValidation"):
            if v.at.get("type") != "list":
                continue
            f = next(v.all("formula1"), None)
            f = "" if f is None else (f.text.strip() or "".join(k.text for k in f.all("f")).strip())
            where = v.at.get("sqref") or " ".join(k.text for k in v.all("sqref"))
            o = self._options(f, names, sh)
            for a in where.split():
                try:
                    sh.lists.append((area(a), o))
                except Bad:
                    pass

    def _options(self, f, names, sh):
        """The choices in a dropdown, or [] when they can't be worked out."""
        if f.startswith('"'):
            return real([x.strip() for x in f.strip('"').split(",") if x.strip()])
        f = names.get(f.lower(), f).strip()
        sheet = r"((?:'(?:[^']|'')+'|[^'!(),]+)!)?"
        m = re.fullmatch(rf"OFFSET\(\s*{sheet}(\$?[A-Z]{{1,3}})(\$?\d+)\s*,\s*0?\s*,\s*0?\s*,\s*COUNTA\([^()]*\)\s*(?:-\s*\d+\s*)?(?:,\s*1?\s*)?\)", f, re.I)
        if m:  # as many as are filled in, from here down
            f = f"{m[1] or ''}{m[2]}{m[3]}:{m[2]}1048576"
        m = re.fullmatch(rf"{sheet}\$?([A-Z]{{1,3}}):\$?([A-Z]{{1,3}})", f, re.I)
        if m:
            f = f"{m[1] or ''}{m[2]}1:{m[3]}1048576"
        m = re.fullmatch(r"(?:'((?:[^']|'')+)'|([^'!()]+))?!?(\$?[A-Z]{1,3}\$?\d+(?::\$?[A-Z]{1,3}\$?\d+)?)", f)
        if not m:
            return []
        n = (m[1] or m[2] or "").replace("''", "'")
        s = next((x for x in self.sheets if x.name == n), None) if n else sh
        if not s:
            return []
        r1, c1, r2, c2 = area(m[3])
        return real([v for (r, c), v in sorted(s.cells.items()) if r1 <= r <= r2 and c1 <= c <= c2])

    def write(self, answers):
        """answers: {(sheet, row, column): text}. Returns the new file."""
        changed = {}
        by = {}
        for s in {k[0] for k in answers}:
            sh, plain_ = next(x for x in self.sheets if x.name == s), {}
            for (_, r, c), v in ((k, clean(v)) for k, v in answers.items() if k[0] == s):
                m = marked(sh, r, c, v)
                if not m:
                    plain_[r, c] = v
                for k, w in (m or {}).items():
                    if w or (r, k) in sh.raw:
                        by.setdefault(s, {}).setdefault(r, {})[k] = "þ" if w and (r, k) in sh.wing else w
            for (r, c), v in sh.becomes(plain_).items():
                by.setdefault(s, {}).setdefault(r, {})[c] = v[:32767]
        for s, rows in by.items():
            sh = next(x for x in self.sheets if x.name == s)
            data = self.part(self.paths[s])
            t = tree(data)
            body = next(t.all("sheetData"))
            p, edits, have, r = body.pre, [], {}, 0
            for row in body.kids:
                if row.tag == "row":
                    r = int(row.at.get("r", r + 1))
                    have[r] = row

            def cell(r, c, v, style=None):
                st = f' s="{style}"' if style else ""
                if not v:
                    return f'<{p}c r="{letter(c)}{r}"{st}/>'
                v = re.sub("_(?=x[0-9A-Fa-f]{4}_)", "_x005F_", v)
                o = sh.options(r, c)
                if o and v in o and re.fullmatch(r"-?(0|[1-9]\d{0,14})(\.\d+)?", v):
                    return f'<{p}c r="{letter(c)}{r}"{st}><{p}v>{v}</{p}v></{p}c>'
                return f'<{p}c r="{letter(c)}{r}"{st} t="inlineStr"><{p}is><{p}t xml:space="preserve">{escape(v)}</{p}t></{p}is></{p}c>'

            fresh = []
            for r, vals in sorted(rows.items()):
                for c in vals:
                    if (r, c) in sh.formulas:
                        raise Bad(f"{s} {letter(c)}{r} holds a formula, so no answer was written over it")
                row = have.get(r)
                if row is None:
                    fresh.append((r, f'<{p}row r="{r}">' + "".join(cell(r, c, v) for c, v in sorted(vals.items())) + f"</{p}row>"))
                    continue
                left, c = dict(vals), 0
                tag = data[row.a:row.inner].decode()
                tag = re.sub(r'\sspans="[^"]*"', "", tag)
                if row.at.get("customHeight") not in ("1", "true"):
                    tag = re.sub(r'\sht="[^"]*"', "", tag)  # let the row grow to fit the answer
                add = []
                for x in row.kids:
                    if x.tag != "c":
                        continue
                    c = ref(x.at["r"])[1] if "r" in x.at else c + 1
                    for k in sorted(k for k in left if k < c):
                        add.append((x.a, x.a, cell(r, k, left.pop(k))))
                    if c in left:
                        add.append((x.a, x.b, cell(r, c, left.pop(c), x.at.get("s"))))
                rest = "".join(cell(r, k, v) for k, v in sorted(left.items()))
                if row.b == row.inner:
                    edits.append((row.a, row.b, tag.rstrip("/> ") + ">" + rest + f"</{p}row>"))
                else:
                    edits += [(row.a, row.inner, tag)] + merge(add) + ([(row.close, row.close, rest)] if rest else [])
            if fresh and body.b == body.inner:
                edits.append((body.a, body.b, f"<{p}sheetData>" + "".join(x for _, x in fresh) + f"</{p}sheetData>"))
            else:
                spots = {}
                for r, x in fresh:
                    n = min((k for k in have if k > r), default=None)
                    a = have[n].a if n else body.close
                    spots[a] = spots.get(a, "") + x
                for a, x in spots.items():
                    edits.append((a, a, x))
            changed[self.paths[s]] = splice(data, edits)
        if any(s.formulas for s in self.sheets):  # have Excel work out scores and lookups again when it opens the file
            data = self.part("xl/workbook.xml")
            book = next(tree(data).all("workbook"))
            c = book.kid("calcPr")
            if c is None:
                at = max(k.b for k in book.kids if k.tag in ("sheets", "functionGroups", "externalReferences", "definedNames"))
                changed["xl/workbook.xml"] = splice(data, [(at, at, f'<{book.pre}calcPr fullCalcOnLoad="1"/>')])
            elif c.at.get("fullCalcOnLoad") not in ("1", "true"):
                old = re.sub(r'\sfullCalcOnLoad="[^"]*"', "", data[c.a:c.inner].decode())
                changed["xl/workbook.xml"] = splice(data, [(c.a, c.inner, old.replace("calcPr", 'calcPr fullCalcOnLoad="1"', 1))])
        return self.save(changed)


def merge(edits):
    """Insertions at the same spot become one, ahead of a replacement there."""
    out = {}
    for a, b, x in edits:
        out.setdefault((a, b), []).append(x)
    return [(a, b, "".join(x)) for (a, b), x in out.items()]


WHO = r"(?:vendor|supplier|bidder|proposer|respondent|offeror|contractor|tenderer|applicant|company)"
_ROOM = r"(?:max\w*|up to|no more than|not more than|not to exceed|limit(?:ed)?|within)\W{0,3}(?:to |of )?\d[\d,.]*\W{0,3}(?:words?|char\w*|pages?)(?:\W{0,3}(?:max\w*|or (?:less|fewer)))?|\d[\d,]*\W{0,3}(?:words?|char\w*)\W{0,3}(?:max\w*|limit|or (?:less|fewer))"
PLACEHOLDER = re.compile(rf"[\W_]*((please )?(choose|select|pick)([\s-]+(one|an?|your|the|from|appropriate|option|answer|response|item|value|list|drop|down|dropdown|below|here|of|following))*|(click|tap)( or tap)?( here)? to (enter|add|select|choose)( text| response)?.{{0,60}}|(please )?(enter|insert|add|type|your|{WHO})('s|’s)?( (your|the|an?))?( text| response| answer| comments?| details)?( here| goes here)?|{WHO}s? (to|must|should|please) (complete|respond|fill|answer|provide|enter|insert)\b.{{0,40}}|to be (completed|filled in) by .{{0,40}}|response|answer|tbd|text here|complete here|yes ?/ ?no( ?/ ?(n/?a|not applicable|partial(ly)?))*|y ?/ ?n( ?/ ?n/?a)?|((answer|response|length)\W{{1,3}})?({_ROOM}))?[\W_]*", re.I)
ASKS = re.compile(r"^\W*(\(?[0-9A-Za-z]{1,4}([.)]\w{0,3})*[.)]?\s+)?(if (yes|no|so|not|applicable|any)\b[^,.]{0,60}, ?)?(please|describe|explain|provide|list|detail|confirm|state|outline|identify|indicate|specify|attach|demonstrate|summari[sz]e|give|tell us|name (the|your|any|each|all|one|two|three)|discuss|elaborate|define|how (many|much|often|long|quickly|do|does|are|is|will|would|can)|what (is|are|do|does|was|were|will|would)|who (is|are|will)|where (is|are|do|does|will)|when (is|was|will|did))\b", re.I)
_LEAD = rf"(?:{WHO}(?:'s|’s)?\s+)?(?:response|answer|reply|comments?|explanation|details)(?: ?\([^()\n]{{0,60}}\))?[ \t]*:"
LEAD = re.compile(rf"\s*{_LEAD}[ \t_]*", re.I)  # "Response:", with the room to answer after it
SLOT = re.compile(rf"((?:.*\n)?\s*{_LEAD})(?!.*\n\s*{_LEAD})(.*)", re.I | re.S)
SIGN = re.compile(r"\W*((authori[sz]ed |bidder.?s? |vendor.?s? )?(signature|signatory|signed|sign here)|notary|witness|subscribed and sworn|printed name|print name)\b", re.I)

BOX = "☐□❏❑❒\uf0a8\uf06f\uf071\uf072"
BOXED = re.compile(rf"[{BOX}]|\[[ _]{{0,3}}\]|\( {{1,3}}\)")
TICKED = re.compile(r"[☒☑\uf0fe\uf0fd\uf078\uf0fc]|\[[xX✓✔]\]|\([xX]\)")


def labels(text):
    """What stands next to each box to tick: "☐ Yes ☐ No" and "Yes ☐ No ☐" both give Yes, No."""
    L = BOXED.split(text)
    if len(L) < 2:
        return []
    tail = "" if re.search(r"[?:.]\s*$", L[0]) else re.split(r"\n|[?:]\s|(?<=\w{3})\.\s|\s{2,}|\t", L[0].strip())[-1]
    one = lambda x: " ".join(x.split()).strip(" ,;/|_")
    if tail and (not one(L[-1]).strip(".") or CHOICE.fullmatch(one(tail)) and not CHOICE.fullmatch(one(L[-1].split("\n")[0]))):
        return [one(tail)] + [one(x.strip().split("\n")[-1]) for x in L[1:-1]]
    return [re.sub(rf"^({CHOICE.pattern})\W+(if|please|describe|explain|comments?|details?|provide|specify|attach)\b.*", r"\1", one(x.split("\n")[0]), flags=re.I) for x in L[1:]]


def choices(text):
    """The labels, when they can be told apart."""
    L = [x for x in labels(text) if x]
    return L if len(L) > 1 and len({x.lower() for x in L}) == len(L) else []


def ticked(text):
    """What was ticked: "☒ Yes ☐ No" gives Yes."""
    on = [bool(TICKED.fullmatch(m[0])) for m in re.finditer(f"{BOXED.pattern}|{TICKED.pattern}", text)]
    return ", ".join(x for x, y in zip(labels(TICKED.sub("☐", text)), on) if x and y) if any(on) else ""


def tick(text, label):
    """The text with the box next to this label ticked."""
    m = list(BOXED.finditer(text))[labels(text).index(label)]
    return text[:m.start()] + crossed(m[0]) + text[m.end():]


def crossed(box):
    return "[X]" if box[0] == "[" else "(X)" if box[0] == "(" else "\uf0fe" if box >= "\ue000" else "☒"


def into(text, v):
    """The text with the answer after its "Response:"."""
    m = SLOT.fullmatch(text)
    return m[1] + (" " if rich.lines(v)[0][0] == "p" else "\n") + v + re.sub(r"^[ \t_]+", "", m[2])


def real(L):
    """The choices of a dropdown without "Please select"."""
    return [x for x in L if not (PLACEHOLDER.fullmatch(x) and "/" not in x)]


TELLS = re.compile(r"\W*(please |kindly )?(complete|fill (in|out)|return|submit|respond to|answer) (and return |to )?(all|each|every|the|this|these|your)\b[^?]*", re.I)


def asks(s):
    s = s.replace("؟", "?")
    if re.fullmatch(r"\W*(what|who|where|when|how)( [\w'’-]+){1,5}: [^?_:]*\w\.", s, re.I):  # "What is covered: all of it.", in an answer
        return False
    return not TELLS.fullmatch(s) and len(s.split()) >= 3 and (s.rstrip(" .)*:_").endswith("?") or bool(re.search(r"\?(\s|$)", s)) or any(map(ASKS.match, s.split("\n"))))


RULE = re.compile(rf"\b({WHO}s?|proposals?|bids?|tenders?|responses?|answers?|this (form|questionnaire|document|section))\b.{{0,40}}\b(must|shall|should|are (reminded|required|asked|requested|advised)|may not|is required)\b|\b{_ROOM}", re.I)


class Word(Office):
    kind, kinds, leads = "word", None, None

    def __init__(self, data):
        super().__init__(data)
        if "word/document.xml" not in self.names:
            raise Bad("not a Word document")
        self.data = self.part("word/document.xml")
        body = next(tree(self.data).all("body"))
        styles, self.styled = {}, {}  # styled: the numbers and bullets that come with a style
        if "word/styles.xml" in self.names:
            for s in tree(self.part("word/styles.xml")).all("style"):
                n = s.kid("name")
                styles[s.at.get("w:styleId")] = (n.at.get("w:val", "") if n else "").lower()
                num, up = next(s.all("numPr"), None), s.kid("basedOn")
                self.styled[s.at.get("w:styleId")] = num, up.at.get("w:val") if up is not None else None
        self.sheets, self.spots, self.paras = [], {}, []
        self._walk(body, styles)
        t = self._running(Sheet("Text"))
        if t.cells:
            self.sheets.append(t)

    def _running(self, t):
        """The running text: which paragraphs are questions, what stands under each, and where its answer goes."""
        P, t.under = self.paras, ""
        t.headings, t.asked, t.loose = set(), set(), []
        t.boxes = {}  # question paragraph: {choice: the paragraph with its box or dropdown}
        t.slots = {}  # question paragraph: (how the answer goes in, paragraph)
        t.stood = {}  # question paragraph: the paragraphs with what is answered already
        t.take = lambda r: self._question(t, r - 1)
        text = lambda i: P[i][1]
        after = lambda i: next((k for k in range(i + 1, len(P)) if text(k)), None)
        label = lambda i: re.match(rf"\s*(?:{WHO}(?:'s|’s)?\s+)?(?:response|answer|reply)[^:\n]{{0,60}}:", text(i), re.I) and LEAD.match(text(i))
        first = after(-1)
        ours = first is not None and P[first][2] and ": response to " in text(first)  # a file this plugin wrote
        for i, (n, x, head) in enumerate(P):
            if not x:
                continue
            t.cells[i + 1, 1] = x
            k = after(i)
            if head:
                t.headings.add(i + 1)
            if ours:
                hit = head == "heading 2"
            else:
                before = re.sub(r"[\s_]+$", "", re.split(f"{BOXED.pattern}|{TICKED.pattern}", x)[0])
                line = re.search(r"\w.*[^_]_{3,}\s*$", x) and x.count("___") and not re.search(r"___\s*[^_\s]", x)
                hit = asks(before) or not head and not LEAD.match(x) and not PLACEHOLDER.fullmatch(x) and not SIGN.match(x) and (k is not None and label(k) or line and len(before.split()) < 9 and not (t.cells.get((i, 1)) and SIGN.match(t.cells[i, 1])))
            if hit:
                t.asked.add(i + 1)
            elif not head and self._title(x) and (k is None or asks(text(k)) or re.match(r"\W*(section|part|attachment|appendix|annex|schedule|exhibit)\b", x, re.I) or re.match(r"\d+\.\d", x)):
                t.headings.add(i + 1)
        marked_ = [r for r in t.asked if after(r - 1) is not None and label(after(r - 1))]
        if len(marked_) > 2 and not ours:  # this form marks where it wants answers, so its other sentences aren't asking us
            for r in sorted(t.asked - set(marked_)):
                j = after(r - 1)
                if not (labels(text(r - 1)) or re.search(r"__\s*$", text(r - 1)) or P[r - 1][2] or j is not None and (labels(text(j)) or text(j) and PLACEHOLDER.fullmatch(text(j)))):
                    t.asked.discard(r)
                    t.loose.append(r)
        for r in sorted(t.asked):
            if r in t.asked:
                self._question(t, r - 1)
        bare = [r for r in t.asked if not t.get(r, 2)]
        if len(t.asked) > 3 and len(bare) >= .6 * len(t.asked):  # hardly anything is answered yet, so a short line on its own is a title
            for r in sorted(t.asked - set(bare)):
                L = [k for k in range(r, len(P)) if text(k) and k > t.slots[r][1]]
                if L and not text(L[0] - 1) and not text(L[0] - 2) and text(L[0]) == t.get(r, 2) and len(text(L[0]).split()) < 9 and text(L[0])[-1] not in ".;!" and L[0] + 1 not in t.asked:
                    t.headings.add(L[0] + 1)
                    t.cells.pop((r, 2))
        return t

    @staticmethod
    def _title(x):
        """A line that names a section, in a file without heading styles."""
        x = re.sub(r"[\s.…]*\d*$", "", x) if "…" in x or "...." in x else x
        w = x.split()
        return len(w) < 13 and x[-1:] not in ".?!;,:" and bool(re.match(r"\W*(section|part|attachment|appendix|annex|schedule|exhibit)\s+([\dA-Z]{1,4})\b", x, re.I) or len(w) > 1 and x.isupper() and not re.search(r"\d", x) or re.match(r"\d+\.\d+(\.\d+)*\.?\s+[A-Z]", x) and len(w) < 9)

    def _question(self, t, i):
        """Finds the bullets, boxes and answer that belong to the question in paragraph i."""
        P = self.paras
        n, text, head = P[i]
        t.asked.add(i + 1)
        end = i
        num = lambda n: next((tuple(v for k in g.kids for v in k.at.values()) for g in n.all("numPr")), None)
        if text.rstrip().endswith(":"):  # "including:" and the list under it are one question
            while end + 1 < len(P) and P[end + 1][1] and not P[end + 1][2] and (re.match("[•▪◦·‣*–-]\\s", P[end + 1][1]) or num(P[end + 1][0]) and num(P[end + 1][0]) != num(n)):
                end += 1
                t.asked.discard(end + 1)
            text = "\n- ".join([text] + [re.sub("^[•▪◦·‣*–-]\\s*", "", P[k][1]) for k in range(i + 1, end + 1)])
        o = {}
        here = choices(text) if len(self._boxes(n)) == len(labels(text)) else []
        if here or ticked(text):
            text = self._stem(text)
        if here:
            o = {v: i + 1 for v in here}
        else:
            k = next((k for k in range(end + 1, len(P)) if P[k][1]), None)
            while k is not None and k < len(P) and P[k][1] and not P[k][2] and k + 1 not in t.asked:
                x, L = P[k][1], labels(P[k][1])
                m = self._menu(P[k][0]) if not o else []
                if m:
                    o, end = {v: k + 1 for v in m}, k
                    break
                if not L or len(x) > 200 or not all(L) or len(self._boxes(P[k][0])) != len(L) or self._stem(x) or set(L) & set(o):
                    break
                o.update({v: k + 1 for v in L})
                end, k = k, k + 1
            if len(o) < 2:
                o, end = {}, min(end, i) if end == i else end
        t.cells[i + 1, 1] = re.sub(r"[\s_]+$", "", text) or text
        t.lists = [x for x in t.lists if x[0][0] != i + 1]
        if o:
            t.boxes[i + 1] = o
            t.lists.append(((i + 1, 3, i + 1, 3), list(o)))
        nxt = next((k for k in range(end + 1, len(P)) if P[k][1]), None)
        mine = lambda k: k is not None and not P[k][2] and k + 1 not in t.asked and k + 1 not in t.headings
        clear = lambda k: k < len(P) and not any(P[k][0].all("sectPr", "drawing", "pict", "br"))
        if re.search(r"_{3,}\s*$", P[i][1]) and end == i:
            t.slots[i + 1] = "in", i
        elif mine(nxt) and LEAD.match(P[nxt][1]):
            t.slots[i + 1] = "in", nxt
        elif mine(nxt) and PLACEHOLDER.fullmatch(P[nxt][1]) and clear(nxt):
            t.slots[i + 1] = "over", nxt
        elif end + 1 < len(P) and not P[end + 1][1] and clear(end + 1) and P[end + 1][0].up is P[end][0].up:
            t.slots[i + 1] = "over", end + 1
        else:
            t.slots[i + 1] = "after", end
        got, on, t.stood[i + 1] = [], ticked(P[i][1]), []
        for k in range(end + 1, len(P)):
            x = P[k][1]
            if P[k][2] or k + 1 in t.asked or k + 1 in t.headings or SIGN.match(x) and re.search(r"_{3,}|^\W*[\w ’'/()]{1,40}:", x):
                break
            if LEAD.match(x):
                x = LEAD.sub("", x, count=1)
            on = on or ticked(x)
            if x and not PLACEHOLDER.fullmatch(x) and not (labels(x) or ticked(x)):
                got.append(x)
                t.stood[i + 1].append(k)
        t.cells.pop((i + 1, 2), None)
        t.cells.pop((i + 1, 3), None)
        if got and not all(RULE.search(x) for x in got):
            t.cells[i + 1, 2] = "\n".join(got)
        if on:
            t.cells[i + 1, 3] = on

    @staticmethod
    def _stem(x):
        """The question in front of its boxes."""
        a = re.split(f"{BOXED.pattern}|{TICKED.pattern}", x)[0]
        L = labels(TICKED.sub("☐", x))
        return (a[:a.rindex(L[0])] if L and L[0] and a.strip().endswith(L[0]) else a).strip()

    @staticmethod
    def _boxes(n):
        """Every empty box in this part of the file, in order: (element, from, to)."""
        out = []
        for t in n.all("t", "checkBox", "sym"):
            if t.tag == "t":
                out += [(t, m.start(), m.end()) for m in BOXED.finditer(t.text)]
            elif (sym(t) if t.tag == "sym" else checkbox(t)) == "☐":
                out.append((t, 0, 0))
        return out

    @staticmethod
    def _text(n):
        out = []

        def go(x):
            for k in x.kids:
                if k.tag == "t":
                    out.append(k.text)
                elif k.tag == "checkBox":  # the older kind, in forms made before 2010
                    out.append(checkbox(k))
                elif k.tag == "ddList":  # and the older kind of dropdown
                    v, L = k.kid("result"), [e.at.get("w:val", "") for e in k.kids if e.tag == "listEntry"]
                    v = v.at.get("w:val", "") if v is not None else ""
                    out.append(L[int(v)] if v.isdigit() and int(v) < len(L) else "")
                elif k.tag == "sym":
                    out.append(sym(k))
                elif k.tag == "tab":
                    out.append(" ")
                elif k.tag in ("br", "cr"):
                    out.append("\n")
                elif k.tag in ("del", "Fallback", "txbxContent"):
                    continue
                else:
                    go(k)
                if k.tag == "p":
                    out.append("\n")
        go(n)
        return "".join(out).strip()

    def _walk(self, n, styles):
        for k in n.kids:
            if k.tag == "p":
                st = next((x.at.get("w:val") for x in k.all("pStyle")), "")
                name = styles.get(st, str(st).lower())
                self.paras.append((k, self._text(k), name if name.startswith(("heading", "title", "subtitle")) else ""))
            elif k.tag == "tbl":
                sh = Sheet(f"Table {len(self.spots) + 1}")
                last = next((t for _, t, h in reversed(self.paras) if t), "")
                sh.near = last if len(last.split()) < 9 and last[-1:] not in ".?" and not PLACEHOLDER.fullmatch(last) and "__" not in last else ""
                sh.under = next((t for _, t, h in reversed(self.paras) if h and t), "")
                self.spots[sh.name] = {}
                rows = [x for y in k.kids for x in ([y] if y.tag == "tr" else y.all("tr") if y.tag in ("sdt", "ins") else [])]
                tall = {}  # cells merged downwards
                for r, row in enumerate(rows, 1):
                    c = 1
                    for x in row.kids:
                        for tc in [x] if x.tag == "tc" else x.all("tc") if x.tag == "sdt" else []:
                            sh.cells[r, c] = self._text(tc)
                            self.spots[sh.name][r, c] = tc
                            o = choices(sh.cells[r, c])
                            o = o if o and len(self._boxes(tc)) == len(labels(sh.cells[r, c])) else self._menu(tc)
                            if o:
                                sh.lists.append(((r, c, r, c), o))
                            w = next((g.at.get("w:val", "1") for g in tc.all("gridSpan")), "1")
                            w = int(w) if w.isdigit() else 1
                            if w > 1:
                                sh.merged.append((r, c, r, c + w - 1))
                            down = next(tc.all("vMerge"), None) if tc.kid("tcPr") is not None else None
                            if down is not None and down.up is tc.kid("tcPr"):
                                if down.at.get("w:val") != "restart" and c in tall and r > 1:
                                    tall[c][2] = r
                                else:
                                    tall[c] = [r, c, r, c + w - 1]
                            else:
                                got = tall.pop(c, None)
                                if got and got[2] > got[0]:
                                    sh.merged.append(tuple(got))
                            c += w
                    sh.merged += [tuple(x) for x in tall.values() if x[2] > x[0]]
                    sh.cells = {q: v for q, v in sh.cells.items() if v}
                sh.own = set(self.spots[sh.name])
                marks(sh)
                for (r, c), v in sh.cells.items():
                    m = SLOT.fullmatch(v)
                    if m and ("\n" in m[1].strip() or self._room(self.spots[sh.name][r, c]) is not None):
                        sh.inner[r, c] = m[2].strip(" \t\n_")
                self.sheets.append(sh)
            elif k.tag in ("sdt", "sdtContent", "ins", "customXml", "smartTag"):
                self._walk(k, styles)

    @staticmethod
    def _menu(n):
        """The choices of a dropdown built into the form."""
        m = next(n.all("dropDownList", "comboBox", "ddList"), None)
        if m is None:
            return []
        if m.tag == "ddList":
            return real([k.at.get("w:val", "") for k in m.kids if k.tag == "listEntry"])
        at = lambda k, a: next((v for x, v in k.at.items() if x.endswith(":" + a)), "")
        return [v for k in m.kids for v in [(at(k, "displayText") or at(k, "value")).strip()] if v and not PLACEHOLDER.fullmatch(v)]

    def _choose(self, n, v):
        """Tick a box or set a dropdown, leaving the form control as it is."""
        o, d, edits = labels(self._text(n)), self.data, []
        all_ = self._boxes(n)
        if v in o and len(all_) == len(o):
            t, a, b = all_[o.index(v)]
            if t.tag == "checkBox":
                c = t.kid("checked")
                return [(c.a, c.b, f"<{t.pre}checked/>")] if c else [(t.close, t.close, f"<{t.pre}checked/>")]
            if t.tag == "sym":
                on = "0052" if "2" in t.at.get("w:font", "") else "F0FE"
                return [(t.a, t.b, re.sub(r'(char=")[^"]*', rf"\g<1>{on}", d[t.a:t.b].decode()))]
            edits.append((t.inner, t.close, escape(t.text[:a] + crossed(t.text[a:b]) + t.text[b:])))
            while t.up is not None and t.tag != "sdt" and t is not n:
                t = t.up
            c = next(t.all("checked"), None) if t.tag == "sdt" else None
            if c is not None:
                edits.append((c.a, c.b, re.sub(r'="[^"]*"', '="1"', d[c.a:c.b].decode(), count=1)))
            return edits
        m = next(n.all("dropDownList", "comboBox", "ddList"), None)
        if m is not None and m.tag == "ddList":
            at = [k.at.get("w:val", "") for k in m.kids if k.tag == "listEntry"].index(v)
            old = m.kid("result")
            a, b = (old.a, old.b) if old is not None else (m.inner, m.inner)
            return [(a, b, f'<{m.pre}result {m.pre}val="{at}"/>')]
        while m is not None and m.tag != "sdt":
            m = m.up
        ts = list(m.kid("sdtContent").all("t")) if m is not None and m.kid("sdtContent") is not None else []
        if not ts:
            raise Bad("a dropdown in this form can't be set")
        edits += [(t.inner, t.close, escape(v) if k == 0 else "") for k, t in enumerate(ts)]
        edits += [(x.a, x.b, "") for x in m.all("showingPlcHdr")]
        edits += [(x.a, x.b, "") for x in m.kid("sdtContent").all("rStyle") if any("laceholder" in y for y in x.at.values())]
        return edits

    def _mark(self, tc, v, edits, raw):
        """An X in this cell, or its own box ticked or cleared."""
        t = self._text(tc)
        if any(b in t for b in BOX) and v:
            edits += self._choose(tc, labels(t)[0])
        elif v or t and t not in BOX:
            edits.append(self._cell(tc, v, raw))

    def _room(self, tc):
        """The paragraph in this cell that ends in "Response:"."""
        return next((p for p in reversed([k for k in tc.kids if k.tag == "p"]) if re.fullmatch(rf"(.*\n)?{LEAD.pattern}", self._text(p), re.I | re.S)), None)

    def replaced(self, sh, r):
        """Paragraphs of running text that an answer to this question takes the place of."""
        return [k for k in sh.stood.get(r, []) if k != sh.slots[r][1] and not RULE.search(self.paras[k][1])] if sh.get(r, 2) else []

    def _after(self, p):
        """Takes out what stands after "Response:" in a paragraph."""
        m, at, edits = LEAD.match("".join(t.text if t.tag == "t" else " " if t.tag == "tab" else "\n" for t in self._bits(p))), 0, []
        if not m:
            return []
        for t in self._bits(p):
            size = len(t.text) if t.tag == "t" else 1
            if at + size > m.end():
                keep = t.text[:max(m.end() - at, 0)] if t.tag == "t" else ""
                edits.append((t.inner, t.close, escape(keep.rstrip())) if t.tag == "t" else (t.a, t.b, ""))
            at += size
        return edits

    @staticmethod
    def _bits(p):
        return [t for t in p.all("t", "tab", "br", "cr") if t.up.tag == "r"]

    def _append(self, p, v, raw, left=()):
        """Puts the answer at the end of a paragraph, in place of a line drawn there."""
        edits = []
        done = {a for a, _, _ in left}
        for t in reversed(list(p.all("t"))):
            if t.inner in done:
                continue
            x = re.sub(r"[\s_]+$", "", t.text)
            if x != t.text:
                edits.append((t.inner, t.close, escape(x)))
            if x:
                break
        L, look = rich.lines(v), self._look(p, raw)
        if L[0][0] == "p":
            edits.append((p.close, p.close, self.ink.runs([(" ", False, "")] + L.pop(0)[3], look)))
        if L:
            ppr = p.kid("pPr")
            edits.append((p.b, p.b, self.ink.paragraphs(L, raw(ppr), look, self._numbered(ppr), first=False)))
        return edits

    def _cell(self, tc, v, raw):
        p, first = tc.pre, next(tc.all("p"), None)
        ppr = raw(first.kid("pPr")) if first is not None else ""
        run = next(first.all("r"), None) if first is not None else None
        rpr = plain(raw(run.kid("rPr"))) if run else ""
        if not rpr and first is not None and first.kid("pPr") is not None:
            rpr = raw(first.kid("pPr").kid("rPr"))
        if any(b and t.strip() for l in (self._spans(first) if first is not None else []) for t, b, _ in l) and any(not b and t.strip() for q in tc.all("p") for l in self._spans(q) for t, b, _ in l):  # what stands there starts with a bold word
            rpr = rich.without(rpr, "b", "bCs")
        a = tc.kid("tcPr").b if tc.kid("tcPr") is not None else tc.inner
        return a, tc.close, self.ink.paragraphs(rich.lines(v), ppr, rpr, first is not None and self._numbered(first.kid("pPr")))

    def write(self, answers):
        edits, d = [], self.data
        root = next(tree(d).all("document"))
        self.ink = rich.Ink(root.pre, b"purl.oclc.org/ooxml/wordprocessingml" in d[:root.inner])
        taken = {n: self.part(n).decode("utf-8", "replace") for n in self.names if n.startswith("word/_rels/document") or re.fullmatch(r"word/numbering\d*\.xml", n)}
        self.ink.rid = next(x for k in itertools.count() for x in [f"vanwinkle{k or ''}x"] if not any(f'"{x}' in v for v in taken.values()))  # it may be a form that was filled in here before
        self.ink.num = max([8999] + [int(x) for v in taken.values() for x in re.findall(r':(?:abstractNumId|numId)="(\d{1,8})"', v)]) + 1
        raw = lambda n: d[n.a:n.b].decode() if n is not None else ""

        for (s, r, c), v in answers.items():
            v = clean(v)
            sh = next(x for x in self.sheets if x.name == s)
            if c > IN:
                p = self._room(self.spots[s][r, c - IN])
                if p is None:
                    raise Bad(f"there is already something after the last \"Response:\" in {s}, row {r}")
                edits += self._append(p, v, raw)
                continue
            m = marked(sh, r, c, v)
            if m:
                for k, w in m.items():
                    if (r, k) in self.spots[s]:
                        self._mark(self.spots[s][r, k], w, edits, raw)
                continue
            if v in (sh.options(r, c) or []):
                edits += self._choose(self.paras[sh.boxes[r][v] - 1][0] if s == "Text" else self.spots[s][r, c], v)
                continue
            if s == "Text":
                q = self.paras[r - 1][0]
                p = q.pre
                how, at = sh.slots[r]
                n = self.paras[at][0]
                for k in self.replaced(sh, r):  # the answer comes in place of what stood there
                    x = self.paras[k][0]
                    if any(x.all("sectPr", "drawing", "pict")):
                        edits += [(y.inner, y.close, "") for y in x.all("t")]
                    else:
                        edits.append((x.a, x.b, ""))
                if how == "in":
                    left = self._after(n)
                    edits += left + self._append(n, v, raw, left)
                elif how == "over":
                    ppr = raw(n.kid("pPr"))
                    run = next(n.all("r"), None)
                    edits.append((n.a, n.b, self.ink.paragraphs(rich.lines(v), ppr, plain(raw(run.kid("rPr"))) if run and self.paras[at][1] else self._look(q, raw), self._numbered(n.kid("pPr")))))
                    up = n.up
                    while up is not None and up.tag in ("sdtContent", "sdt"):
                        edits += [(x.a, x.b, "") for k in up.kids if k.tag == "sdtPr" for x in k.all("showingPlcHdr")]
                        up = up.up
                else:
                    edits.append((n.b, n.b, self.ink.paragraphs(rich.lines(v), "", self._look(q, raw))))
                continue
            edits.append(self._cell(self.spots[s][r, c], v, raw))
        return self.save({**self._around(), "word/document.xml": splice(d, edits)})

    def _around(self):
        """The lists and links of the answers, added to the parts of the file that hold those."""
        out, ink = {}, self.ink
        if not (ink.links or ink.dots or ink.lists):
            return out
        rels, base = "word/_rels/document.xml.rels", ink.ns()
        have = self.part(rels) if rels in self.names else b'<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships"></Relationships>'
        top = next(tree(have).all("Relationships"))
        new = [(i, "hyperlink", escape(u).replace('"', "&quot;"), ' TargetMode="External"') for u, i in ink.links.items()]
        if ink.dots or ink.lists:
            defs, nums = ink.numbering()
            part = next((r.at["Target"] for r in top.all("Relationship") if r.at.get("Type", "").endswith("/numbering")), None)
            part = part and (part[1:] if part.startswith("/") else "word/" + part)
            if part in self.names:
                data = self.part(part)
                root = next(tree(data).all("numbering"))
                A, N = ([k for k in root.kids if k.tag == t] for t in ("abstractNum", "num"))
                a = A[-1].b if A else N[0].a if N else max([k.b for k in root.kids if k.tag == "numPicBullet"] or [root.inner])
                n = N[-1].b if N else a
                if root.b == root.inner:  # <w:numbering/>
                    head = data[root.a:root.inner].decode().rstrip("/> ")
                    edits = [(root.a, root.b, f"{head}>{defs}{nums}</{root.pre}numbering>")]
                else:
                    edits = [(a, a, defs + nums)] if a == n else [(a, a, defs), (n, n, nums)]
                if root.pre != ink.p:
                    edits = [(x, y, z.replace("<" + ink.p, "<" + root.pre).replace("</" + ink.p, "</" + root.pre)) for x, y, z in edits]
                out[part] = splice(data, edits)
            else:
                part = next(f"word/numbering{k}.xml" for k in ("", *range(2, 99)) if f"word/numbering{k}.xml" not in self.names)
                space = re.search(r'xmlns(?::\w+)?="([^"]*wordprocessingml/(?:2006/)?main)"', self.data[:5000].decode("utf-8", "replace"))
                name = "xmlns:" + ink.p[:-1] if ink.p else "xmlns"
                out[part] = f'<?xml version="1.0" encoding="UTF-8" standalone="yes"?><{ink.p}numbering {name}="{space[1] if space else rich.W}">{defs}{nums}</{ink.p}numbering>'.encode()
                new.append((ink.rid + "List", "numbering", part[5:], ""))
                kinds = self.part("[Content_Types].xml")
                t = next(tree(kinds).all("Types"))
                out["[Content_Types].xml"] = _grow(kinds, t, f'<{t.pre}Override PartName="/{part}" ContentType="application/vnd.openxmlformats-officedocument.wordprocessingml.numbering+xml"/>')
        if new:
            x = "".join(f'<{top.pre}Relationship Id="{i}" Type="{base}/{kind}" Target="{to}"{more}/>' for i, kind, to, more in new)
            out[rels] = _grow(have, top, x)
        return out

    def _numbers(self, ppr):
        """(how deep it stands, list, level of that list) when a paragraph has a number or a bullet from Word."""
        if ppr is None:
            return None
        n, st = ppr.kid("numPr"), ppr.kid("pStyle")
        val = lambda x, t: next((v for v in [x.kid(t)] if v is not None), Node.none()).at.get("w:val")
        at, of, seen_ = n and val(n, "ilvl"), n and val(n, "numId"), set()
        st = st.at.get("w:val") if st is not None else None
        while of is None and st in self.styled and st not in seen_:
            seen_.add(st)
            n, st = self.styled[st]
            if n is not None:
                at, of = at or val(n, "ilvl"), val(n, "numId")
        deep = re.fullmatch(r"List(?:Bullet|Number)([2-5])", (ppr.kid("pStyle").at.get("w:val") or "") if ppr.kid("pStyle") is not None else "")
        at = int(at) if at and at.isdigit() else 0
        return (at or (int(deep[1]) - 1 if deep else 0), of, at) if of not in (None, "0") else None

    def _numbered(self, ppr):
        return self._numbers(ppr) is not None

    def _list(self, at, of):
        """What kind of list this is: bullet, none, or a way of counting, with a ) at the end if that is how it is written."""
        if self.kinds is None:
            self.kinds, self.starts, part = {}, {}, next((n for n in self.names if re.fullmatch(r"word/numbering\d*\.xml", n)), None)
            t = tree(self.part(part)) if part else Node.none()
            val = lambda x, k: x.kid(k).at.get("w:val", "") if x.kid(k) is not None else ""
            fmt = {(a.at.get("w:abstractNumId"), l.at.get("w:ilvl")): val(l, "numFmt") + ")" * val(l, "lvlText").endswith(")") for a in t.all("abstractNum") for l in a.kids if l.tag == "lvl"}
            begin = {(a.at.get("w:abstractNumId"), l.at.get("w:ilvl")): val(l, "start") for a in t.all("abstractNum") for l in a.kids if l.tag == "lvl"}
            for n in t.all("num"):
                for l in range(9):
                    k = begin.get((val(n, "abstractNumId"), str(l)), "")
                    self.starts["first", l, n.at.get("w:numId")] = int(k) if k.isdigit() else 1
                for l in range(9):
                    self.kinds[l, n.at.get("w:numId")] = fmt.get((val(n, "abstractNumId"), str(l)), "")
                self.kinds["of", n.at.get("w:numId")] = val(n, "abstractNumId")
                for o in n.all("lvlOverride"):
                    if val(o, "startOverride").isdigit():
                        self.starts[int(o.at.get("w:ilvl", 0)), n.at.get("w:numId")] = int(val(o, "startOverride"))
                    for l in o.all("lvl"):
                        self.kinds[int(o.at.get("w:ilvl", 0)), n.at.get("w:numId")] = val(l, "numFmt")
        return self.kinds.get((at, of)) or self.kinds.get((0, of)) or "bullet"

    def looks(self, s, at, a):
        """What stands there already, with its lists, bold and links as marks. a is the same without them, and stays as it is when the two don't match."""
        r, c = at
        if s.name == "Text":
            nodes = [self.paras[k][0] for k in s.stood.get(r, [])]
        else:
            tc = self.spots.get(s.name, {}).get((r, c - IN if c > IN else c))
            nodes = list(tc.all("p")) if tc is not None else []
        have = []
        for p in nodes:
            n = self._numbers(p.kid("pPr"))
            have += [(n and (("more", n[0]) if k else n), sp) for k, sp in enumerate(self._spans(p))]
        out, k = [], 0  # out: (list, spans)
        for l in a.split("\n"):
            l = l.strip()
            if not l:
                out.append((None, []))
                continue
            while k < len(have):
                t = "".join(x for x, _, _ in have[k][1])
                if t.strip() == l or not any(x for _, x in out) and t.rstrip().endswith(l):
                    break
                k += 1
            else:
                return a
            cut, sp = t.rindex(l), []
            for x, b, u in have[k][1]:
                sp.append((x[max(cut, 0):], b, u))
                cut -= len(x)
            out.append((have[k][0], sp))
            k += 1
        full = [(n, sp) for n, sp in out if sp]
        if all(b or not x.strip() for _, sp in full for x, b, _ in sp):  # their form is bold there
            out = [(n, [(x, False, u) for x, _, u in sp]) for n, sp in out]
        if len(full) < 2:
            out = [(None, sp) for _, sp in out]
        low, count, done, fresh = min((n[0] for n, _ in out if n and n[0] != "more"), default=0), {}, [], set()
        for n, sp in out:
            t = rich.mark(sp).strip()
            if n and t:
                if n[0] == "more":  # a new line within an item
                    done.append("  " * (min(n[1] - low, 8) + 1) + t)
                    continue
                at, kind, k = min(n[0] - low, 8), self._list(n[2], n[1]), (n[2], n[1])
                of = at, self.kinds.get(("of", n[1]), n[1])
                count = {k: v for k, v in count.items() if k[0] <= at}
                if k in fresh or k not in self.starts:
                    count[of] = count[of] + 1 if of in count else self.starts.get(("first", *k), 1)
                else:
                    count[of] = self.starts[k]
                fresh.add(k)
                k = count[of]
                k = chr((96 if "lower" in kind else 64) + k) if "Letter" in kind and 0 < k < 27 else k
                t = "  " * at + ("- " if kind == "bullet" else "" if kind == "none" else f"{k}{')' if kind.endswith(')') else '.'} ") + t
            done.append(t)
        done = rich.tidy("\n".join(done))
        return done if rich.seen(done) == rich.seen(rich.tidy(a)) else a

    @staticmethod
    def _to(field):
        m = re.match(r'\s*HYPERLINK\s+"([^"]+)"(?:.*?\\l\s+"([^"]+)")?', field)
        return m[1] + (f"#{m[2]}" if m[2] and "#" not in m[1] else "") if m else ""

    def _spans(self, p):
        """The lines of a paragraph, as [(text, bold, address)]."""
        out, field = [[]], []
        if self.leads is None:
            rels = "word/_rels/document.xml.rels"
            self.leads = {r.at.get("Id"): r.at.get("Target", "") for r in tree(self.part(rels)).all("Relationship") if r.at.get("TargetMode") == "External"} if rels in self.names else {}
        web = lambda u: re.sub(r"[()\s<>\"]", lambda m: f"%{ord(m[0]):02X}", u.strip()) if re.match(r"(https?://|mailto:)[^\s]", u.strip(), re.I) else ""

        def go(x, bold, link):
            for k in x.kids:
                if k.tag == "r":
                    q = k.kid("rPr")
                    b, st = (q.kid("b"), q.kid("rStyle")) if q is not None else (None, None)
                    go(k, b.at.get("w:val", "1") not in ("0", "false", "off") if b is not None else st is not None and st.at.get("w:val") == "Strong", link)
                elif k.tag == "fldChar":
                    how = k.at.get("w:fldCharType")
                    if how == "begin":
                        field.append("")
                    elif how == "end" and field:
                        field.pop()
                elif k.tag == "instrText" and field:
                    field[-1] += k.text
                elif k.tag == "hyperlink":
                    u = next((self.leads.get(v, "") for a, v in k.at.items() if a.endswith(":id")), "")
                    go(k, bold, web(u + ("#" + k.at["w:anchor"] if u and k.at.get("w:anchor") and "#" not in u else "")))
                elif k.tag == "fldSimple":
                    go(k, bold, web(self._to(k.at.get("w:instr", ""))) or link)
                elif k.tag in ("br", "cr"):
                    out.append([])
                elif k.tag in ("del", "Fallback", "txbxContent", "p", "pPr", "rPr"):
                    continue
                elif k.tag in ("t", "tab", "sym", "checkBox"):
                    out[-1].append((k.text if k.tag == "t" else " " if k.tag == "tab" else sym(k) if k.tag == "sym" else checkbox(k), bold, (web(self._to(field[-1])) if field else "") or link))
                else:
                    go(k, bold, link)
        go(p, False, "")
        return out

    def place(self, s, r, c):
        """Where in the file this is, to put the questions in the order they are read."""
        return self.paras[r - 1][0].a if s == "Text" else self.spots[s][r, c - IN if c > IN else c].a

    @staticmethod
    def _look(q, raw):
        r = next(q.all("r"), None)
        return plain(re.sub(r"<\w+:(b|bCs|i|iCs|u|color|caps)(\s[^>]*)?/>", "", raw(r.kid("rPr")) if r else ""))


def sym(k):
    """A letter from a picture font. In Wingdings some of them are boxes."""
    font, x = k.at.get("w:font", ""), k.at.get("w:char", "")[-2:].upper()
    if "ingdings" not in font:
        return " "
    two = font.strip().endswith("2")
    return "☐" if x in (("A3", "2A") if two else ("A8", "6F", "71", "72")) else "☒" if x in (("52", "53", "54", "50") if two else ("FE", "FD", "FC", "FB", "78")) else " "


def checkbox(k):
    on = k.kid("checked") or k.kid("default")
    return "☒" if on is not None and not any(v in ("0", "false") for v in on.at.values()) else "☐"


def plain(rpr):
    """The look of the text, without the grey style Word gives a placeholder."""
    return re.sub(r'<\w+:rStyle\s[^>]*(Placeholder)[^>]*/>|<\w+:(color|i|iCs)(\s[^>]*)?/>', "", rpr)


class Csv:
    kind = "csv"

    def __init__(self, data):
        for self.enc in ("utf-8-sig", "utf-16" if data[:2] in (b"\xff\xfe", b"\xfe\xff") else "cp1252", "latin-1"):
            try:
                text = data.decode(self.enc)
                break
            except UnicodeDecodeError:
                pass
        self.enc = "utf-8" if self.enc == "utf-8-sig" and data[:3] != b"\xef\xbb\xbf" else self.enc
        self.d = {"delimiter": max(",;\t|", key=lambda d: self.fits(text, d))}
        self.rows = list(csv.reader(io.StringIO(text, newline=""), **self.d))
        s = Sheet("Sheet")
        s.cells = {(r, c): v.strip() for r, row in enumerate(self.rows, 1) for c, v in enumerate(row, 1) if v.strip()}
        marks(s)
        settle(s)
        self.sheets = [s]

    @staticmethod
    def fits(text, d):
        """How many of the first rows agree on their number of columns. csv.Sniffer guesses differently from one Python to the next."""
        n = [len(r) for r in itertools.islice(csv.reader(io.StringIO(text, newline=""), delimiter=d), 200) if r]
        wide = [x for x in n if x > 1]
        return (max(map(wide.count, wide)), max(wide)) if wide else (0, 0)

    def write(self, answers):
        rows = [list(r) for r in self.rows]
        s, puts = self.sheets[0], {}
        for (_, r, c), x in answers.items():
            m = marked(s, r, c, x)
            puts.update({(r, k): v for k, v in m.items()} if m else {})
        puts.update(s.becomes({(r, c): x for (_, r, c), x in answers.items() if not marked(s, r, c, x)}))
        for (r, first), x in puts.items():
            for c, v in ((first, x),):
                rows[r - 1] += [""] * (c - len(rows[r - 1]))
                rows[r - 1][c - 1] = ("'" + v) if re.match(r"[=+@]|-\D", v) else v
        o = io.StringIO(newline="")
        csv.writer(o, **self.d).writerows(rows)
        return o.getvalue().encode(self.enc if self.enc != "cp1252" else "utf-8-sig")


KINDS = {"csv": Csv, "tsv": Csv, "xlsx": Excel, "xlsm": Excel, "xltx": Excel, "docx": Word, "docm": Word, "dotx": Word}


def read(path):
    ext = path.lower().rpartition(".")[2]
    with open(path, "rb") as f:
        data = f.read(LIMIT + 1)
    if len(data) > LIMIT:
        raise Bad("too big to open safely")
    if ext in ("xls", "doc", "xlsb", "ods", "odt", "rtf", "numbers", "pages"):
        raise Bad(f"this is a .{ext} file. Open it and save it as {'.xlsx' if ext in ('xls', 'xlsb', 'ods', 'numbers') else '.docx'} first")
    if ext not in KINDS:
        return None
    if not data.strip():
        raise Bad("the file is empty")
    try:
        return KINDS[ext](data)
    except Bad:
        raise
    except (ValueError, LookupError, TypeError, AttributeError, StopIteration, OverflowError, RecursionError, MemoryError, csv.Error, zipfile.BadZipFile, zlib.error, NotImplementedError) as e:
        raise Bad(f"this file is put together in a way that can't be read ({type(e).__name__}). Open it in {'Word' if KINDS[ext] is Word else 'Excel'}, save it again under a new name, and use that")


def document(title, parts):
    """A plain Word file from nothing. parts: (kind, text), kind is h, q or p."""
    W = 'xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main"'
    head = '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'

    ink = rich.Ink("w:")

    def p(k, s):
        if k == "p":
            return ink.paragraphs(rich.lines(clean(s)), "", "")
        t = "<w:br/>".join(f'<w:t xml:space="preserve">{escape(x)}</w:t>' for x in clean(s).split("\n"))
        st = {"t": "Title", "h": "Heading1", "q": "Heading2"}.get(k)
        return "<w:p>" + (f'<w:pPr><w:pStyle w:val="{st}"/></w:pPr>' if st else "") + f"<w:r>{t}</w:r></w:p>"

    def style(i, n, size, more="", gap=120):
        return f'<w:style w:type="paragraph" w:styleId="{i}"><w:name w:val="{n}"/><w:basedOn w:val="Normal"/><w:next w:val="Normal"/><w:pPr><w:keepNext/><w:spacing w:before="{gap * 2}" w:after="{gap}"/>{more}</w:pPr><w:rPr><w:b/><w:sz w:val="{size}"/></w:rPr></w:style>'

    files = {
        "[Content_Types].xml": f'{head}<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types"><Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/><Default Extension="xml" ContentType="application/xml"/><Override PartName="/word/document.xml" ContentType="application/vnd.openxmlformats-officedocument.wordprocessingml.document.main+xml"/><Override PartName="/word/styles.xml" ContentType="application/vnd.openxmlformats-officedocument.wordprocessingml.styles+xml"/></Types>',
        "_rels/.rels": f'{head}<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships"><Relationship Id="r1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument" Target="word/document.xml"/></Relationships>',
        "word/_rels/document.xml.rels": f'{head}<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships"><Relationship Id="r1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/styles" Target="styles.xml"/></Relationships>',
        "word/styles.xml": f'{head}<w:styles {W}><w:docDefaults><w:rPrDefault><w:rPr><w:rFonts w:ascii="Calibri" w:hAnsi="Calibri"/><w:sz w:val="22"/></w:rPr></w:rPrDefault><w:pPrDefault><w:pPr><w:spacing w:after="120" w:line="276" w:lineRule="auto"/></w:pPr></w:pPrDefault></w:docDefaults><w:style w:type="paragraph" w:default="1" w:styleId="Normal"><w:name w:val="Normal"/></w:style>' + style("Title", "Title", 44) + style("Heading1", "heading 1", 30, '<w:outlineLvl w:val="0"/>') + style("Heading2", "heading 2", 23, '<w:outlineLvl w:val="1"/>', 80) + "</w:styles>",
        "word/document.xml": f"{head}<w:document {W}><w:body>" + p("t", title) + "".join(p(k, s) for k, s in parts) + '<w:sectPr><w:pgSz w:w="12240" w:h="15840"/><w:pgMar w:top="1440" w:right="1440" w:bottom="1440" w:left="1440" w:header="720" w:footer="720" w:gutter="0"/></w:sectPr></w:body></w:document>',
    }
    o = io.BytesIO()
    with zipfile.ZipFile(o, "w", zipfile.ZIP_DEFLATED) as z:
        for n, x in files.items():
            z.writestr(n, x)
    w = Word(o.getvalue())
    w.ink = ink
    return w.save(w._around())


def workbook(sheet, title, note, heads, rows, widths, inputs, lists, sift=False):
    """A small Excel file from nothing. inputs: columns to fill in. lists: {(row number, column): choices}. sift: arrows in the heading to filter by."""
    head = '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
    M = 'xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main"'

    def c(r, k, v, s):
        return f'<c r="{letter(k)}{r}" s="{s}" t="inlineStr"><is><t xml:space="preserve">{escape(clean(v)[:32000])}</t></is></c>' if v else f'<c r="{letter(k)}{r}" s="{s}"/>'

    out = [f'<row r="1">{c(1, 1, title, 1)}</row>', f'<row r="2" ht="{15 * (1 + note.count(chr(10)))}" customHeight="1">{c(2, 1, note, 5)}</row>', f'<row r="4">{"".join(c(4, k, h, 2) for k, h in enumerate(heads, 1))}</row>']
    for r, row in enumerate(rows, 5):
        out.append(f'<row r="{r}">' + "".join(c(r, k, v, 4 if k in inputs else 3) for k, v in enumerate(row, 1)) + "</row>")
    dv, far = [], []
    for (r, k), o in lists.items():
        t = ",".join(o)
        if len(t) <= 250 and not any("," in x or '"' in x for x in o):
            dv.append(f'<dataValidation type="list" allowBlank="1" sqref="{letter(k)}{r}"><formula1>{escape(chr(34) + t + chr(34))}</formula1></dataValidation>')
        else:
            far.append((r, k, o))
    second = "".join(f'<row r="{n}">' + "".join(c(n, k, v, 3) for k, v in enumerate(o, 1)) + "</row>" for n, (_, _, o) in enumerate(far, 1))
    dv += [f'<dataValidation type="list" allowBlank="1" sqref="{letter(k)}{r}"><formula1>Choices!$A${n}:${letter(len(o))}${n}</formula1></dataValidation>' for n, (r, k, o) in enumerate(far, 1)]
    T = "application/vnd.openxmlformats-officedocument.spreadsheetml."
    R = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"
    font = lambda x: f'<font>{x}<name val="Calibri"/></font>'
    edge = "<border>" + "".join(f'<{e} style="thin"><color rgb="FFD0CAD9"/></{e}>' for e in ("left", "right", "top", "bottom")) + "<diagonal/></border>"
    xf = lambda f, b, l, w: f'<xf numFmtId="0" fontId="{f}" fillId="{l}" borderId="{b}" applyFont="1" applyFill="1" applyBorder="1" applyAlignment="1"><alignment vertical="top"{w}/></xf>'
    W = ' wrapText="1"'
    fs = {
        "[Content_Types].xml": f'{head}<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types"><Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/><Default Extension="xml" ContentType="application/xml"/><Override PartName="/xl/workbook.xml" ContentType="{T}sheet.main+xml"/><Override PartName="/xl/worksheets/sheet1.xml" ContentType="{T}worksheet+xml"/><Override PartName="/xl/worksheets/sheet2.xml" ContentType="{T}worksheet+xml"/><Override PartName="/xl/styles.xml" ContentType="{T}styles+xml"/></Types>',
        "_rels/.rels": f'{head}<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships"><Relationship Id="r1" Type="{R}/officeDocument" Target="xl/workbook.xml"/></Relationships>',
        "xl/workbook.xml": f'{head}<workbook {M} xmlns:r="{R}"><sheets><sheet name="{escape(sheet)}" sheetId="1" r:id="r1"/><sheet name="Choices" sheetId="2" state="hidden" r:id="r2"/></sheets></workbook>',
        "xl/_rels/workbook.xml.rels": f'{head}<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships"><Relationship Id="r1" Type="{R}/worksheet" Target="worksheets/sheet1.xml"/><Relationship Id="r2" Type="{R}/worksheet" Target="worksheets/sheet2.xml"/><Relationship Id="r3" Type="{R}/styles" Target="styles.xml"/></Relationships>',
        "xl/styles.xml": f'{head}<styleSheet {M}><fonts count="4">{font("""<sz val="11"/>""")}{font("""<b/><sz val="18"/>""")}{font("""<b/><sz val="11"/><color rgb="FFF1EDF7"/>""")}{font("""<sz val="11"/><color rgb="FF665E78"/>""")}</fonts><fills count="4"><fill><patternFill patternType="none"/></fill><fill><patternFill patternType="gray125"/></fill><fill><patternFill patternType="solid"><fgColor rgb="FF1F1830"/></patternFill></fill><fill><patternFill patternType="solid"><fgColor rgb="FFFFF3EC"/></patternFill></fill></fills><borders count="2"><border><left/><right/><top/><bottom/><diagonal/></border>{edge}</borders><cellStyleXfs count="1"><xf numFmtId="0" fontId="0" fillId="0" borderId="0"/></cellStyleXfs><cellXfs count="6">{xf(0, 0, 0, "")}{xf(1, 0, 0, "")}{xf(2, 1, 2, W)}{xf(0, 1, 0, W)}{xf(0, 1, 3, W)}{xf(3, 0, 0, "")}</cellXfs><cellStyles count="1"><cellStyle name="Normal" xfId="0" builtinId="0"/></cellStyles></styleSheet>',
        "xl/worksheets/sheet1.xml": f'{head}<worksheet {M}><sheetPr><pageSetUpPr fitToPage="1"/></sheetPr><sheetViews><sheetView showGridLines="0" workbookViewId="0"><pane ySplit="4" topLeftCell="A5" activePane="bottomLeft" state="frozen"/></sheetView></sheetViews><cols>' + "".join(f'<col min="{k}" max="{k}" width="{w}" customWidth="1"/>' for k, w in enumerate(widths, 1)) + f'</cols><sheetData>{"".join(out)}</sheetData>' + (f'<autoFilter ref="A4:{letter(len(heads))}{4 + len(rows)}"/>' if sift else "") + (f'<dataValidations count="{len(dv)}">{"".join(dv)}</dataValidations>' if dv else "") + '<pageSetup orientation="landscape" fitToHeight="0"/></worksheet>',
        "xl/worksheets/sheet2.xml": f'{head}<worksheet {M}><sheetData>{second}</sheetData></worksheet>',
    }
    o = io.BytesIO()
    with zipfile.ZipFile(o, "w", zipfile.ZIP_DEFLATED) as z:
        for n, x in fs.items():
            z.writestr(n, x)
    return o.getvalue()
