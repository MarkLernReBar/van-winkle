"""Reads questionnaires out of Excel, Word and CSV files, and writes answers back into the same file.

Every file becomes sheets of cells. A Word table is a sheet; the running text of a Word file is one more
sheet, with each paragraph in column A and whatever follows a question in column B.
Writing changes only the cells it is given: the rest of the file is copied byte for byte."""
import csv, io, itertools, re, zipfile, zlib
from datetime import datetime, timedelta
from xml.parsers import expat
from xml.sax.saxutils import escape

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


def clean(s):
    return re.sub(r"[\x00-\x08\x0b\x0c\x0e-\x1f\ufffe\uffff]", "", str(s).replace("\r\n", "\n").replace("\r", "\n"))


class Sheet:
    def __init__(self, name, hidden=False):
        self.name, self.hidden = name, hidden
        self.cells, self.lists, self.merged, self.formulas = {}, [], [], set()
        self.unworked = {}  # formulas saved without their result
        self._size = 0, 0, 0
        self.marks = []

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


MARK = re.compile(r"[xX✓✔√☒☑■●•*1]|yes|y|true", re.I)
LABEL = re.compile(r"yes|no|n/?a|not applicable|partial(ly)?|partly|don.?t know|unknown|planned|(fully |partially |non[- ]?|not )?compl(y|ies|iant)|does not comply|(fully |partially |not )?met|exceeds?", re.I)


def marks(s):
    """Some forms have a column for Yes, one for No and one for N/A, to put an X in. Those become one choice,
    kept in the first of the columns. s.marks: (first row, last row, first column, {choice: column}, the mark)."""
    s.marks = []
    R, W = s.size()
    rows = {}
    for (r, c), v in s.cells.items():
        if len(v) < 24 and LABEL.fullmatch(v.strip(" :?.")):
            rows.setdefault(r, []).append(c)
    heads = []
    runs_ = []  # the labels that stand next to each other: "No." over the numbers is not one of them
    for r, cs in sorted(rows.items()):
        run = []
        for c in sorted(cs):
            if run and any(s.get(r, k) for k in range(run[-1] + 1, c)):
                runs_.append((r, run))
                run = []
            run.append(c)
        runs_.append((r, run))
    for r, cs in runs_:
        names = [s.get(r, c).strip(" :?.") for c in cs]
        low = [n.lower() for n in names]
        if len(cs) < 2 or len(set(low)) < len(low) or cs[-1] - cs[0] > 2 * len(cs):
            continue
        if not (low[0][0] in "yfcme" and any(re.match("no|does not", n) for n in low)) or any(asks(s.get(r, c)) for c in range(1, cs[0])):
            continue
        heads.append((r, cs, names))
    for k, (r, cs, names) in enumerate(heads):
        end = heads[k + 1][0] - 1 if k + 1 < len(heads) else R
        body = [s.get(i, c) for i in range(r + 1, end + 1) for c in cs]
        if end - r < 1 or not all(not v or len(v) < 6 and (MARK.fullmatch(v) or v in BOX) for v in body):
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
        self.trees = {}

    @staticmethod
    def _text(n):
        s = "".join(t.text for t in n.all("t") if t.up.tag != "rPh")
        return re.sub("_x([0-9A-Fa-f]{4})_", lambda m: clean(chr(int(m[1], 16))) if not 0xd800 <= int(m[1], 16) < 0xe000 else "", s) if "_x" in s else s

    def _formats(self, path):
        self.fmt = []
        if path not in self.names:
            return
        t = tree(self.part(path))
        own = {n.at.get("numFmtId"): n.at.get("formatCode", "") for n in t.all("numFmt")}
        for g in t.all("cellXfs"):
            for x in g.kids:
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
            return [x.strip() for x in f.strip('"').split(",") if x.strip()]
        f = names.get(f.lower(), f)
        m = re.fullmatch(r"(?:'((?:[^']|'')+)'|([^'!()]+))?!?(\$?[A-Z]{1,3}\$?\d+(?::\$?[A-Z]{1,3}\$?\d+)?)", f)
        if not m:
            return []
        n = (m[1] or m[2] or "").replace("''", "'")
        s = next((x for x in self.sheets if x.name == n), None) if n else sh
        if not s:
            return []
        r1, c1, r2, c2 = area(m[3])
        return [v for (r, c), v in sorted(s.cells.items()) if r1 <= r <= r2 and c1 <= c <= c2]

    def write(self, answers):
        """answers: {(sheet, row, column): text}. Returns the new file."""
        changed = {}
        by = {}
        for (s, r, c), v in answers.items():
            sh, v = next(x for x in self.sheets if x.name == s), clean(v)[:32767]
            for k, w in (marked(sh, r, c, v) or {c: v}).items():
                if w or (r, k) in sh.raw:
                    by.setdefault(s, {}).setdefault(r, {})[k] = w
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


PLACEHOLDER = re.compile(r"\W*(choose an item|select( one| an option)?|(click|tap)( or tap)?( here)? to (enter|add)( text| response)?.*|(enter|insert|add|type|your|vendor|supplier|bidder|proposer|respondent)('s)?( your)?( text| response| answer)?( here| goes here)?|response|answer|tbd|text here)?\W*", re.I)
ASKS = re.compile(r"^\W*(\(?[0-9A-Za-z]{1,4}([.)]\w{0,3})*[.)]?\s+)?(if (yes|no|so|not|applicable|any)\b[^,.]{0,60}, ?)?(please|describe|explain|provide|list|detail|confirm|state|outline|identify|indicate|specify|attach|demonstrate|summari[sz]e|give|tell us)\b", re.I)


BOX = "☐□"


def labels(text):
    """What stands next to each box to tick: "☐ Yes ☐ No" gives Yes, No."""
    if not any(b in text for b in BOX):
        return []
    return [" ".join(x.split("\n")[0].split()).rstrip(" ,;/|") for x in re.split(f"[{BOX}]", text)[1:]]


def tick(text, label):
    """The text with the box next to this label ticked."""
    n = labels(text).index(label)
    at = [m.start() for m in re.finditer(f"[{BOX}]", text)][n]
    return text[:at] + "☒" + text[at + 1:]


TELLS = re.compile(r"\W*(please |kindly )?(complete|fill (in|out)|return|submit|respond to|answer) (and return |to )?(all|each|every|the|this|these|your)\b[^?]*", re.I)


def asks(s):
    return not TELLS.fullmatch(s) and len(s.split()) >= 3 and (s.rstrip(" .)*:").endswith("?") or bool(re.search(r"\?(\s|$)", s)) or bool(ASKS.match(s)))


class Word(Office):
    kind = "word"

    def __init__(self, data):
        super().__init__(data)
        if "word/document.xml" not in self.names:
            raise Bad("not a Word document")
        self.data = self.part("word/document.xml")
        body = next(tree(self.data).all("body"))
        styles = {}
        if "word/styles.xml" in self.names:
            for s in tree(self.part("word/styles.xml")).all("style"):
                n = s.kid("name")
                styles[s.at.get("w:styleId")] = (n.at.get("w:val", "") if n else "").lower()
        self.sheets, self.spots, self.paras = [], {}, []
        self._walk(body, styles)
        t = Sheet("Text")
        t.under = ""
        t.boxes = {}  # question paragraph: the paragraph with its boxes or dropdown
        t.headings = set()
        for i, (n, text, head) in enumerate(self.paras, 1):
            if not text:
                continue
            t.cells[i, 1] = text
            if head:
                t.headings.add(i)
                continue
            i2 = i
            while i2 < len(self.paras) and not self.paras[i2][1]:
                i2 += 1
            nxt = self.paras[i2] if i2 < len(self.paras) else None
            here = labels(text)
            if here and asks(re.split(f"[{BOX}]", text)[0]) and len(here) > 1:
                t.boxes[i], text = i, re.split(f"[{BOX}]", text)[0].strip()
                t.cells[i, 1] = text
                t.lists.append(((i, 3, i, 3), here))
            elif asks(text) and nxt and not nxt[2]:
                o = labels(nxt[1])
                o = o if len(o) > 1 and nxt[1][:1] in BOX else self._menu(nxt[0])
                if o:
                    t.boxes[i] = i2 + 1
                    t.lists.append(((i, 3, i, 3), o))
            if asks(text):
                after = []
                for _, x, h in self.paras[i:]:
                    if h or asks(x):
                        break
                    if x and not PLACEHOLDER.fullmatch(x) and not labels(x):
                        after.append(x)
                if after:
                    t.cells[i, 2] = "\n".join(after)
        if t.cells:
            self.sheets.append(t)

    @staticmethod
    def _text(n):
        out = []

        def go(x):
            for k in x.kids:
                if k.tag == "t":
                    out.append(k.text)
                elif k.tag == "checkBox":  # the older kind, in forms made before 2010
                    on = k.kid("checked") or k.kid("default")
                    out.append("☒" if on is not None and not any(v in ("0", "false") for v in on.at.values()) else "☐")
                elif k.tag == "sym" or k.tag == "tab":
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
                self.paras.append((k, self._text(k), name.startswith(("heading", "title", "subtitle"))))
            elif k.tag == "tbl":
                sh = Sheet(f"Table {len(self.spots) + 1}")
                sh.under = next((t for _, t, h in reversed(self.paras) if h and t), "")
                self.spots[sh.name] = {}
                rows = [x for y in k.kids for x in ([y] if y.tag == "tr" else y.all("tr") if y.tag in ("sdt", "ins") else [])]
                for r, row in enumerate(rows, 1):
                    c = 1
                    for x in row.kids:
                        for tc in [x] if x.tag == "tc" else x.all("tc") if x.tag == "sdt" else []:
                            sh.cells[r, c] = self._text(tc)
                            self.spots[sh.name][r, c] = tc
                            o = labels(sh.cells[r, c])
                            o = o if len(o) > 1 else self._menu(tc)
                            if o:
                                sh.lists.append(((r, c, r, c), o))
                            w = next((g.at.get("w:val", "1") for g in tc.all("gridSpan")), "1")
                            c += int(w) if w.isdigit() else 1
                    sh.cells = {q: v for q, v in sh.cells.items() if v}
                sh.own = set(self.spots[sh.name])
                marks(sh)
                self.sheets.append(sh)
            elif k.tag in ("sdt", "sdtContent", "ins", "customXml", "smartTag"):
                self._walk(k, styles)

    @staticmethod
    def _menu(n):
        """The choices of a dropdown built into the form."""
        m = next(n.all("dropDownList", "comboBox"), None)
        if m is None:
            return []
        at = lambda k, a: next((v for x, v in k.at.items() if x.endswith(":" + a)), "")
        return [v for k in m.kids for v in [(at(k, "displayText") or at(k, "value")).strip()] if v and not PLACEHOLDER.fullmatch(v)]

    def _choose(self, n, v):
        """Tick a box or set a dropdown, leaving the form control as it is."""
        o, d, edits = labels(self._text(n)), self.data, []
        if v in o:
            left = o.index(v)
            for t in n.all("t", "checkBox"):
                if t.tag == "checkBox":
                    if left == 0:
                        c = t.kid("checked")
                        return [(c.a, c.b, f"<{t.pre}checked/>")] if c else [(t.close, t.close, f"<{t.pre}checked/>")]
                    left -= 1
                    continue
                k = [m.start() for m in re.finditer(f"[{BOX}]", t.text)]
                if left < len(k):
                    edits.append((t.inner, t.close, escape(t.text[:k[left]] + "☒" + t.text[k[left] + 1:])))
                    while t.up is not None and t.tag != "sdt" and t is not n:
                        t = t.up
                    c = next(t.all("checked"), None) if t.tag == "sdt" else None
                    if c is not None:
                        edits.append((c.a, c.b, re.sub(r'="[^"]*"', '="1"', d[c.a:c.b].decode(), count=1)))
                    return edits
                left -= len(k)
        m = next(n.all("dropDownList", "comboBox"), None)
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

    def _cell(self, tc, v, raw):
        p, first = tc.pre, next(tc.all("p"), None)
        ppr = raw(first.kid("pPr")) if first is not None else ""
        run = next(first.all("r"), None) if first is not None else None
        rpr = raw(run.kid("rPr")) if run else ""
        if not rpr and first is not None and first.kid("pPr") is not None:
            rpr = raw(first.kid("pPr").kid("rPr"))
        a = tc.kid("tcPr").b if tc.kid("tcPr") is not None else tc.inner
        return a, tc.close, f"<{p}p>{ppr}" + runs(v, p, plain(rpr)) + f"</{p}p>"

    def write(self, answers):
        edits, d = [], self.data
        raw = lambda n: d[n.a:n.b].decode() if n is not None else ""

        for (s, r, c), v in answers.items():
            v = clean(v)
            sh = next(x for x in self.sheets if x.name == s)
            m = marked(sh, r, c, v)
            if m:
                for k, w in m.items():
                    if (r, k) in self.spots[s]:
                        self._mark(self.spots[s][r, k], w, edits, raw)
                continue
            if v in (sh.options(r, c) or []):
                edits += self._choose(self.paras[sh.boxes[r] - 1][0] if s == "Text" else self.spots[s][r, c], v)
                continue
            if s == "Text":
                q = self.paras[r - 1][0]
                p = q.pre
                r = sh.boxes.get(r, r)  # the words go under the boxes
                q = self.paras[r - 1][0]
                nxt = self.paras[r] if r < len(self.paras) else None
                if nxt and not nxt[2] and PLACEHOLDER.fullmatch(nxt[1]) and nxt[0].up is q.up and not any(nxt[0].all("sectPr", "drawing", "pict", "br")):
                    n = nxt[0]
                    ppr = raw(n.kid("pPr"))
                    run = next(n.all("r"), None)
                    edits.append((n.a, n.b, f"<{p}p>{ppr}" + runs(v, p, plain(raw(run.kid("rPr"))) if run else self._look(q, raw)) + f"</{p}p>"))
                    continue
                edits.append((q.b, q.b, f"<{p}p>" + runs(v, p, self._look(q, raw)) + f"</{p}p>"))
                continue
            edits.append(self._cell(self.spots[s][r, c], v, raw))
        return self.save({"word/document.xml": splice(d, edits)})

    def place(self, s, r, c):
        return self.paras[r - 1][0].a if s == "Text" else self.spots[s][r, c].a

    @staticmethod
    def _look(q, raw):
        r = next(q.all("r"), None)
        return plain(re.sub(r"<\w+:(b|bCs|i|iCs|u|color|caps)(\s[^>]*)?/>", "", raw(r.kid("rPr")) if r else ""))


def runs(v, p, rpr):
    return f"<{p}r>{rpr}" + f"<{p}br/>".join(f'<{p}t xml:space="preserve">{escape(x)}</{p}t>' for x in v.split("\n")) + f"</{p}r>"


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
        self.sheets = [s]

    @staticmethod
    def fits(text, d):
        """How many of the first rows agree on their number of columns. csv.Sniffer guesses differently from one Python to the next."""
        n = [len(r) for r in itertools.islice(csv.reader(io.StringIO(text, newline=""), delimiter=d), 200) if r]
        wide = [x for x in n if x > 1]
        return (max(map(wide.count, wide)), max(wide)) if wide else (0, 0)

    def write(self, answers):
        rows = [list(r) for r in self.rows]
        for (_, r, first), x in answers.items():
            for c, v in (marked(self.sheets[0], r, first, x) or {first: x}).items():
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

    def p(k, s):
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
    return o.getvalue()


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
