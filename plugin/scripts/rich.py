"""The look of an answer, kept as a few plain marks in its text: "- " and "1. " for lists, two spaces in front for a list
within a list, **bold**, and [words](https://address). Everything that reads an answer for its meaning reads bare(answer)."""
import html, re

LINK = re.compile(r"\[([^\[\]\n]+)\]\(((?:https?://|mailto:)[^\s()<>\"]+)\)", re.I)
_BOLD = re.compile(r"(?<![\w*])\*\*(?=[^\s*])(.+?)(?<=[^\s*])\*\*(?![\w*])")
_ITEM = re.compile(r"([ \t]*)(?:(-)|(\d{1,3}|[a-zA-Z])([.)]))[ \t]+(\S.*)")
DOTS = "•▪◦‣●■\uf0b7\uf0a7"


def bare(s):
    """The words alone."""
    if "**" not in s and "](" not in s:
        return s
    return "\n".join("".join(t for t, _, _ in spans(l)) for l in s.split("\n"))


def links(s):
    return [m[2] for m in LINK.finditer(s)] if "](" in s else []


def unlink(s, bad):
    """Without the links that bad says yes to. Their words stay."""
    return LINK.sub(lambda m: m[1] if bad(m[2]) else m[0], s) if "](" in s else s


def spans(line):
    """One line as [(text, is it bold, the address it leads to)]."""
    if "**" not in line and "](" not in line:
        return [(line, False, "")]
    held = []

    def hold(m):
        inner = _BOLD.sub(r"\1", m[1])
        held.append((inner, inner != m[1], m[2]))
        return f"\0{len(held) - 1}\0"
    line, out, at = LINK.sub(hold, line.replace("\0", "")), [], 0

    def take(s, bold):
        for k, x in enumerate(s.split("\0")):
            if k % 2:
                t, b, u = held[int(x)]
                out.append((t, bold or b, u))
            elif x:
                out.append((x, bold, ""))
    pieces = []  # a link stands for a letter, so that the stars around it count
    for m in _BOLD.finditer(line):
        pieces += [(line[at:m.start()], False), (m[1], True)]
        at = m.end()
    for s, b in pieces + [(line[at:], False)]:
        take(s, b)
    return out


def mark(sp):
    """The other way: [(text, bold, address)] of one line as text with marks. Where the marks would not be read back, as in the middle of a word, they stay out."""
    L = []
    for t, b, u in sp:
        if t and L and (u and u == L[-1][2] or not u and not L[-1][2] and (b == L[-1][1] or not t.strip())):
            L[-1] = [L[-1][0] + t, L[-1][1] and b if u and t.strip() else L[-1][1], u]
        elif t:
            L.append([t, b, u])
    text, parts, at = "".join(t for t, _, _ in L), [], 0
    for t, b, u in L:
        core, left = t.strip(), t[:len(t) - len(t.lstrip())]
        w = f"{left}[{core}]({u}){t[len(left) + len(core):]}" if u and core and not re.search(r"[\[\]\n]", core) else t
        if parts and parts[-1][0] == b:
            parts[-1][1:] = parts[-1][1] + w, parts[-1][2] + t
        else:
            parts.append([b, w, t])
    out = ""
    for b, w, t in parts:
        core = t.strip()
        i = at + len(t) - len(t.lstrip())
        j, at = i + len(core), at + len(t)
        if b and core and not re.search(r"[\w*]$", text[:i]) and not re.match(r"[\w*]", text[j:]) and core[0] != "*" != core[-1]:
            w = re.sub(r"^(\s*)(.*?)(\s*)$", r"\1**\2**\3", w, flags=re.S)
        out += w
    return out if bare(out) == text else text


def lines(s):
    """An answer as [(kind, level, list, spans)]: p for a paragraph, b for a bullet, n for a number or a letter. list is
    [the first number, "." or ")", how it counts], the same one for every item of a list. A line set in under an item is part of it."""
    out, deep, open_ = [], [], {}
    for l in s.split("\n"):
        m = _ITEM.fullmatch(l.rstrip())
        if not m:
            if l.strip() and l[:1].isspace() and out and out[-1][0] != "p":
                out[-1][3] += "\n" + l.strip()
                continue
            if l.strip():
                deep = []
            out.append(["p", 0, None, l.strip()])
            continue
        i = len(m[1].expandtabs(4))
        while deep and deep[-1] > i:
            deep.pop()
        if not deep or deep[-1] < i:
            deep.append(i)
        at = min(len(deep) - 1, 8)
        open_ = {k: v for k, v in open_.items() if k <= at}
        if m[2]:
            out.append(["b", at, None, m[5], l.strip()])
            continue
        how = "decimal" if m[3].isdigit() else "lowerLetter" if m[3].islower() else "upperLetter"
        n, was = int(m[3]) if m[3].isdigit() else ord(m[3].lower()) - 96, open_.get(at)
        if not was or was["next"] != n or was["of"][1:] != [m[4], how]:
            was = open_[at] = {"of": [n, m[4], how], "count": 0}
        was["next"] = n + 1
        was["count"] += 1
        out.append(["n", at, was, m[5], l.strip()])
    dots = sum(x[0] == "b" for x in out)
    for x in out:
        if x[0] == "n" and x[2]["count"] < 2 and (not x[1] or x[2]["of"][2] != "decimal") or x[0] == "b" and dots < 2 and re.match(r"[\d.,]", x[3]):  # "1. Yes" on its own is no list, and "- 20 °C" is a number
            x[:] = ["p", 0, None, x[4] + x[3][len(x[3].split("\n")[0]):]]
        elif x[0] == "n":
            x[2] = x[2]["of"]
    return [(k, at, of, [y for i, l in enumerate(t.split("\n")) for y in ([("\n", False, "")] if i else []) + spans(l)]) for k, at, of, t, *_ in out]


def flat(s):
    """For a cell or a text box, where a list or a link can't be made: how it reads best there."""
    s = LINK.sub(_plain, s) if "](" in s else s
    if len(re.findall(r"(?m)^[ \t]*- +\S", s)) > 1 or re.search(r"(?m)^[ \t]*- +[^\s\d.,]", s):
        s = re.sub(r"(?m)^([ \t]*)- +(?=\S)", r"\1• ", s)
    return bare(s)


def _plain(m):
    t, u = m[1].strip(), re.sub("(?i)^mailto:", "", m[2])
    return m[1] if t in (m[2], u) else f"{m[1]} ({u})"


def tidy(s):
    """An answer as someone typed or pasted it: bullets the way we keep them, and no links that lead anywhere but to a page or a mailbox."""
    s = re.sub(rf"(?m)^([ \t]*)(?:[{DOTS}]|·(?=\s))[ \t\xa0]*(?=\S)", r"\1- ", s)
    for c in "*–—":  # two of them make a list, one may be a footnote
        how = rf"(?m)^([ \t]*){re.escape(c)}[ \t]+(?=\S)"
        if len(re.findall(how, s)) > 1:
            s = re.sub(how, r"\1- ", s)
    return re.sub(r"\[([^\[\]\n]+)\]\((?:javascript|data|file|vbscript):[^\n]*?\)+", r"\1", s, flags=re.I)


def seen(s):
    """The words of an answer without the marks and without what stands in front of an item of a list, to compare what was written with what was meant."""
    return " ".join(" ".join(re.sub(rf"^\s*(?:[-{DOTS}]|(?:\d{{1,3}}|[a-zA-Z])[.)])\s+", "", l) for l in bare(s).split("\n")).split())


def regain(new, old):
    """What someone made of flat(old), with the links and the bold of the lines they left alone, and the links they left in."""
    was = {" ".join(flat(l).split()): l for l in old.split("\n") if l.strip()}
    for m in LINK.finditer(old):
        t = _plain(m)
        if t != m[1]:
            new = new.replace(t, m[0])
    out = []
    for l in tidy(new).split("\n"):
        k = " ".join(flat(l).split())
        if k in was:
            l = l[:len(l) - len(l.lstrip())] + was[k].strip()
        elif "**" not in l:
            for m in _BOLD.finditer(old):
                if len(m[1]) > 3 and "](" not in m[1] and l.count(m[1]) == 1 and old.count(m[1]) == 1:
                    x = l.replace(m[1], f"**{m[1]}**")
                    l = x if bare(x) == l else l
        out.append(l)
    return "\n".join(out)


def typed(s):
    """Addresses written out in the words themselves."""
    return [x.rstrip(".,;:!?)'\"") for x in re.findall(r"(?:\bhttps?://|\bwww\.)[^\s()<>\"\]]+", s, re.I)]


def astray(s):
    """Links whose words are themselves an address, and another one than they lead to."""
    host = lambda u: re.sub(r"^www\.", "", re.sub(r"^(?:https?://|mailto:)", "", u.strip().lower()).split("/")[0].split("?")[0])
    return [m[0] for m in LINK.finditer(s) if "](" in s and re.fullmatch(r"(?:https?://)?(?:[\w@-]+\.)+[a-z]{2,}(?:[/?]\S*)?", m[1].strip("* "), re.I) and host(m[1].strip("* ")) != host(m[2])]


TAGS = "p div br span ul ol li dl dt dd strong em b i u a table thead tbody tfoot tr td th caption h1 h2 h3 h4 h5 h6 s strike del ins font sup sub small big blockquote pre code hr img section article header footer nav main figure figcaption label center mark q cite abbr col colgroup body html head title meta link style script".split()
TAG = re.compile(r"</?(?:" + "|".join(sorted(TAGS, key=len, reverse=True)) + r"|[a-z]\w{0,8}:\w+)(?=[\s/>])(?:\"[^\"]*\"|'[^']*'|[^<>\"'])*>", re.I)
_UP = dict(zip("0123456789+-n", "⁰¹²³⁴⁵⁶⁷⁸⁹⁺⁻ⁿ"))
_DOWN = dict(zip("0123456789+-", "₀₁₂₃₄₅₆₇₈₉₊₋"))


def from_html(s):
    """Answers in other tools are often kept as web page text."""
    s = re.sub(r"<!\[if[^>]*>.*?<!\[endif\]>(?!-)|<!--.*?-->|<\?xml[^>]*>|<!\[[^>]*>|<!doctype[^>]*>", lambda m: "- " if re.match(r"<!\[if !supportLists", m[0], re.I) else "", re.sub("[\0-\x08]", "", s), flags=re.I | re.S)
    s = re.sub(r"\s+", " ", re.sub(r"<(style|script|s|strike|del)\b[^<>]*>.*?</\1>", "", s, flags=re.I | re.S))
    s = re.sub(r"</t[dh]>\s*(?=<t[dh]\b)", " | ", s, flags=re.I)
    out, lists, marks, link, high = [[]], [], [], "", ""  # lines of spans, open lists, open tags and whether they make bold, open link, sup or sub

    def line(front=""):
        if any(t.strip() for t, _, _ in out[-1] if not t.startswith("\0")):
            out.append([])
        else:
            out[-1] = []
        front = front or "  " * len(lists) if any(n == "li" for n, _ in marks) else front  # a second paragraph of an item
        if front:
            out[-1].append(("\0" + front, False, ""))
    at = 0
    for m in [*TAG.finditer(s), None]:
        words = s[at:m.start() if m else len(s)]
        if words:
            t = html.unescape(words).replace("\xa0", " ")
            if high:
                how = _UP if high == "sup" else _DOWN
                t = "".join(how[c] for c in t.strip()) if all(c in how for c in t.strip()) else t
            out[-1].append((t, any(b for _, b in marks), link))
        if not m:
            break
        tag, at = m[0], m.end()
        name, shut = re.match(r"</?([\w:]+)", tag)[1].lower(), tag[1] == "/"
        if name in ("strong", "b", "span", "font", "p", "div", "li") or re.fullmatch(r"h\d", name):
            if shut:
                k = next((k for k in reversed(range(len(marks))) if marks[k][0] == name), None)
                if k is not None:  # and what was left open inside it
                    marks = marks[:k] + ([x for x in marks[k + 1:]] if name in ("strong", "b", "span", "font") else [])
            elif not tag.endswith("/>"):
                marks = marks + [(name, name in ("strong", "b") or name[0] == "h" or bool(re.search(r"font-weight\s*:\s*(?:bold|[6-9]00)", tag, re.I)))]
        if name in ("sup", "sub"):
            high = "" if shut else name
        elif name == "a":
            h = re.search(r"href\s*=\s*(?:\"([^\"]*)\"|'([^']*)'|([^\s>]+))", tag, re.I)
            u = html.unescape(next((x for x in h.groups() if x), "")).strip() if h and not shut else ""
            link = re.sub(r"[()\s<>\"]", lambda m: f"%{ord(m[0]):02X}", u) if re.match(r"(https?://|mailto:)\S", u, re.I) else ""
        elif name in ("ul", "ol"):
            if shut:
                lists = lists[:-1]
            else:
                n, how = re.search(r"start\s*=\s*[\"']?(\d{1,3})\b", tag, re.I), re.search(r"type\s*=\s*[\"']?([aA])\b|list-style(?:-type)?\s*:\s*(lower-(?:alpha|latin)|upper-(?:alpha|latin))", tag)
                how = "" if not how else "A" if (how[1] or how[2])[0] in "Au" else "a"
                lists = lists + [[int(n[1]) - 1 if n else 0, how]] if name == "ol" else lists + [None]
            line()
        elif name == "li":
            if shut:
                line()
                continue
            front = "- "
            if lists and lists[-1] is not None:
                lists[-1][0] += 1
                n, how = lists[-1]
                front = f"{chr(ord(how) + n - 1) if how and n < 27 else n}. "
            line("  " * (max(len(lists), 1) - 1) + front)
        elif name in ("br", "p", "div", "table", "tr", "dl", "dt", "dd", "hr", "blockquote", "pre", "section", "article", "ul", "ol") or re.fullmatch(r"h\d", name):
            if out[-1] and all(t.startswith("\0") or not t.strip() for t, _, _ in out[-1]) and out[-1][0][0].startswith("\0"):
                continue  # <li><p>
            line()
    done = []
    for l in out:
        front = l[0][0][1:] if l and l[0][0].startswith("\0") else ""
        sp = [(re.sub(r"\s+", " ", t), b, u) for t, b, u in (l[1:] if front else l)]
        odd = [(t, u) for t, _, u in sp if u and re.search(r"[\[\]]", t)]
        sp = [(f"{t} ({u})" if (t, u) in odd else t, b, "" if (t, u) in odd else u) for t, b, u in sp]
        t = " ".join(mark(sp).split())
        if t and t != "-":
            done.append(front + t)
    if done and all(b or not t.strip() for l in out for t, b, _ in l if not t.startswith("\0")):  # all of it is bold, so none of it is
        done = [_BOLD.sub(r"\1", l) for l in done]
    return tidy("\n".join(done))


# --- writing it into a Word file ---

W = "http://schemas.openxmlformats.org/wordprocessingml/2006/main"
W_R = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"
PPR = "pStyle keepNext keepLines pageBreakBefore framePr widowControl numPr".split()
RPR = "rStyle rFonts b bCs i iCs caps smallCaps strike dstrike outline shadow emboss imprint noProof snapToGrid vanish webHidden color spacing w kern position sz szCs highlight u".split()


def esc(s):
    return s.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")


def without(xml, *tags):
    for t in tags:
        xml = re.sub(rf"<(\w+:)?{t}(\s[^<>]*)?/>|<(\w+:)?{t}(\s[^<>]*)?>.*?</(\w+:)?{t}>", "", xml, flags=re.S)
    return xml


def put_in(xml, outer, new, order, p):
    """Adds one element to a <w:pPr> or <w:rPr>, in the place Word wants it."""
    xml = xml if xml and not re.fullmatch(rf"<{p}{outer}\s*/>", xml) else f"<{p}{outer}></{p}{outer}>"
    tag = re.match(rf"<{p}(\w+)", new)[1]
    at = xml.index(">") + 1
    for t in order[:order.index(tag)]:
        for m in re.finditer(rf"<{p}{t}(?:\s[^<>]*)?(?:/>|>.*?</{p}{t}>)", xml, re.S):
            if xml.rfind(f"<{p}rPr>", 0, m.start()) <= xml.rfind(f"</{p}rPr>", 0, m.start()) or outer == "rPr":
                at = max(at, m.end())
    return xml[:at] + new + xml[at:]


class Ink:
    """Answers as Word paragraphs in the look they are given. Afterwards, parts() has the lists and links they need."""

    def __init__(self, p, strict=False):
        self.p, self.strict, self.lists, self.links, self.dots = p, strict, [], {}, False
        self.num, self.rid = 9000, "vanwinkle"

    def runs(self, sp, rpr):
        p, out = self.p, []
        for t, b, u in sp:
            r = put_in(without(rpr, "b", "bCs"), "rPr", f"<{p}b/>", RPR, p) if b else rpr
            if u:
                r = put_in(put_in(without(r, "color", "u"), "rPr", f'<{p}color {p}val="0563C1"/>', RPR, p), "rPr", f'<{p}u {p}val="single"/>', RPR, p)
            x = f"<{p}r>{r}<{p}br/></{p}r>" if t == "\n" else f'<{p}r>{r}<{p}t xml:space="preserve">{esc(t)}</{p}t></{p}r>'
            if u:
                i = self.links.setdefault(u, f"{self.rid}{len(self.links) + 1}")
                x = f'<{p}hyperlink xmlns:vwr="{self.ns()}" vwr:id="{i}">{x}</{p}hyperlink>'
            out.append(x)
        return "".join(out)

    def ns(self):
        return "http://purl.oclc.org/ooxml/officeDocument/relationships" if self.strict else W_R

    def paragraphs(self, L, ppr, rpr, numbered=False, first=True):
        """L: what lines() gives. ppr, rpr: the look of the place they go to. numbered: the customer's own style puts a number or bullet there, which only the first may have."""
        p, out = self.p, []
        later = without(ppr, "pageBreakBefore", "sectPr", "numPr", "pPrChange")
        for k, (kind, at, of, sp) in enumerate(L):
            pp = ppr if first and not k else put_in(later, "pPr", f'<{p}numPr><{p}ilvl {p}val="0"/><{p}numId {p}val="0"/></{p}numPr>', PPR, p) if numbered else later
            if kind != "p":
                pp = without(ppr if first and not k else later, "numPr", "ind")
                pp = put_in(pp, "pPr", f'<{p}numPr><{p}ilvl {p}val="{at}"/><{p}numId {p}val="{self.list(kind, at, of)}"/></{p}numPr>', PPR, p)
            out.append(f"<{p}p>{pp}{self.runs(sp, rpr) if any(t for t, _, _ in sp) else ''}</{p}p>")
        return "".join(out)

    def list(self, kind, at, of):
        if kind == "b":
            self.dots = True
            return self.num
        for i, (x, _) in enumerate(self.lists):
            if x is of:
                return self.num + 1 + i
        self.lists.append((of, at))
        return self.num + len(self.lists)

    def numbering(self):
        """(definitions, instances) for word/numbering.xml."""
        p = self.p
        lvl = lambda i, fmt, text, start=1: f'<{p}lvl {p}ilvl="{i}"><{p}start {p}val="{start}"/><{p}numFmt {p}val="{fmt}"/><{p}lvlText {p}val="{text}"/><{p}lvlJc {p}val="left"/><{p}pPr><{p}ind {p}left="{360 * (i + 1)}" {p}hanging="360"/></{p}pPr></{p}lvl>'
        one = lambda n, levels: f'<{p}abstractNum {p}abstractNumId="{n}"><{p}multiLevelType {p}val="hybridMultilevel"/>{levels}</{p}abstractNum>'
        A = [one(self.num, "".join(lvl(i, "bullet", x) for i, x in enumerate("•–•–•–•–•")))] if self.dots else []
        for i, (of, at) in enumerate(self.lists, 1):
            A.append(one(self.num + i, "".join(lvl(k, of[2], f"%{k + 1}{of[1]}", of[0] if k == at else 1) for k in range(9))))
        N = [self.num] * self.dots + [self.num + i for i in range(1, len(self.lists) + 1)]
        return "".join(A), "".join(f'<{p}num {p}numId="{n}"><{p}abstractNumId {p}val="{n}"/></{p}num>' for n in N)
