#!/usr/bin/env python3
"""Van Winkle: your past answers, awake. Fills in RFPs and security questionnaires from what you have already said.

A folder of text files: vanwinkle.json (who you are, who knows what), library.jsonl (every answer, change by change),
sources/ (policies and documents, as text) and jobs/ (one folder per questionnaire, with the customer's own file).
Python 3.8+, standard library only. It opens no network connection."""
import argparse, collections, csv, hashlib, io, json, math, os, re, shutil, sys, unicodedata
from datetime import date, timedelta

sys.dont_write_bytecode = True  # leave nothing behind in the plugin's folder
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import files
from files import Bad, letter

VERSION = "0.4.1"
MILD = {"yes", "no", "partial", "partially", "partly", "n/a", "na", "not applicable", "y", "n"}
VERB = r"(?:do|does|did|is|are|was|were|has|have|had|can|could|will|would|may|should|must|shall)\b"
NOBODY = "nobody yet"


def today():
    s = os.environ.get("ANSWERS_TODAY")
    return date.fromisoformat(s) if s else date.today()


def day(s):
    s = str(s or "").strip().lower()
    if not s:
        return None
    if s == "today":
        return str(today())
    m = re.fullmatch(r"\+(\d+)([dwm])", s)
    if m:
        return str(today() + timedelta(int(m[1]) * {"d": 1, "w": 7, "m": 30}[m[2]]))
    try:
        return str(date.fromisoformat(s + "-01" if re.fullmatch(r"\d{4}-\d\d", s) else s[:10]))
    except ValueError:
        raise Bad(f"'{s}' is not a date. Use 2026-01-31, 2026-01 (counts from the 1st), today or +2w")


def load(p, d=None):
    try:
        with open(p, encoding="utf-8") as f:
            return json.load(f)
    except FileNotFoundError:
        return d
    except ValueError as e:
        raise Bad(f"{os.path.basename(p)} is damaged: {e}")


def put(p, s):
    os.makedirs(os.path.dirname(p) or ".", exist_ok=True)
    b = s if isinstance(s, bytes) else s.encode("utf-8")
    with open(p + ".tmp", "wb") as f:
        f.write(b)
    os.replace(p + ".tmp", p)


def save(p, x):
    put(p, json.dumps(x, ensure_ascii=False, indent=1) + "\n")


def slug(s):
    a = unicodedata.normalize("NFKD", str(s)).encode("ascii", "ignore").decode().lower()
    return re.sub(r"[^a-z0-9]+", "-", a).strip("-")[:48] or hashlib.sha1(str(s).encode()).hexdigest()[:8]


def no_pick(q):
    """True for "What is your headcount?" beside a Yes/No dropdown: words answer it, a pick would only confuse."""
    if not q.get("text") or not q.get("choice") or not {v.strip().lower() for v in q.get("options") or []} <= MILD:
        return False
    s = q["q"].strip().lower()
    if re.search(r"(?:^|[.?!:;,]\s+(?:and |or |if so,? )?)" + VERB, s) or re.search(r"\bwhether\b", s):
        return False
    return bool(re.match(r"(?:please )?(?:describe|list|explain|state|name|give|provide|specify|outline|summari[sz]e)\b", s) or re.search(r"(?:^|[.?!:;,]\s+|^(?:in|at|for|to|from|by|on|with|under|within) )(?:what|which|where|when|who|how|why)\b", s) and s.endswith("?"))


def heading_picks(s):
    """The choices, when a column with no dropdown names them in its heading: Yes / No / Partial."""
    m = re.search(r"\byes\b(?:\s*(?:/|,|\||\bor\b)\s*(?:no|partial(?:ly)?|partly|n/a|na|not applicable)\b)+", s, re.I)
    return re.findall(r"yes|not applicable|n/a|\bna\b|\bno\b|partially|partial|partly", m[0], re.I) if m else []


def many(n, w):
    return f"{n} {w}{'s' * (n != 1)}"


def short(s, n=110):
    s = " ".join(str(s).split())
    return s if len(s) <= n else s[:n - 1].rstrip() + "…"


# --- words ---

STOP = set("a an and any are as at be been by can could did do does for from has have how if in into is it its of on or our out please that the their them there these they this those to us was we were what when where which who will with would you your yours describe explain provide list detail confirm state indicate whether etc also all company organization organisation vendor supplier solution service services product system".split())
OPPOSITE = set("no not never without outside except unless non only external internal before after least most minimum maximum neither nor cannot dont doesnt isnt arent".split())
SAME = {}
for _g in ("mfa 2fa multifactor twofactor", "sso saml oidc okta", "pentest penetration", "dr disaster bcp continuity", "subprocessor subcontractor thirdparty", "encrypt encryption cryptographic cipher",
           "backup restore", "uptime availability sla", "breach incident", "soc2 soc", "delete deletion erase erasure destroy dispose disposal", "staff employee personnel workforce", "train training awareness",
           "price pricing cost fee", "implement implementation onboarding rollout", "vulnerability patch patching cve remediate remediation", "log logging audit", "region residency location", "rbac role permission privilege authorization granular", "reference customer client", "insurance insured coverage",
           "gdpr european ccpa", "privacy dpo", "ai ml llm machine generative", "mobile ios android app iphone", "api rest webhook integration endpoint", "accessibility accessible wcag vpat 508 disability",
           "support helpdesk desk ticket", "hire background screening screened prescreen", "terminate termination offboard offboarding leaver leave", "export extract portability", "segregate segregation isolation isolate multitenant tenant separate separation",
           "firewall perimeter ids ips intrusion", "facility premises physical badge visitor", "laptop workstation endpoint device byod", "malware antivirus edr virus ransomware", "retention retain",
           "own owner ownership ip", "change release deploy deployment", "code sdlc sast dast", "sue lawsuit litigation legal", "revenue financial finance profitable", "size headcount fte", "escalate escalation"):
    for _w in _g.split():
        SAME[_w] = _g.split()[0]


def plainly(s):
    s = unicodedata.normalize("NFKC", str(s)).lower().replace("’", "").replace("'", "")
    for a, b in ((r"multi[- ]factor", "multifactor"), (r"two[- ]factor", "twofactor"), (r"single sign[- ]on", "sso"), (r"\bpen[- ]?test\w*", "pentest"), (r"sub[- ]processor", "subprocessor"), (r"third[- ]part(y|ies)", "thirdparty"), (r"\bsoc ?(\d)", r"soc \1"), (r"\bback(ed|ing)? up\b", "backup"), (r"\bmulti[- ]tenan", "multitenan"), (r"\bhelp ?desk", "helpdesk"), (r"\boff[- ]board", "offboard"), (r"\bmachine learning", "ml"), (r"\bdata protection officer", "dpo"), (r"back[- ]ups?\b", "backup"), (r"role[- ]based", "rbac")):
        s = re.sub(a, b, s)
    return s


def same(s):
    """Two questions are the same only when every word is, apart from numbering and punctuation."""
    s = re.sub(r"^\W*(q(uestion)?\s*)?(\d+[.):]?)+\s+", "", plainly(s))
    return " ".join(re.findall(r"\w+", s))


def stem(w):
    if w in SAME:
        return SAME[w]
    b = w
    for e in ("ations", "ation", "ingly", "ings", "ing", "ies", "ed", "es", "s", "ly"):
        if b.endswith(e) and len(b) - len(e) >= 4:
            b = b[:-len(e)] + ("y" if e == "ies" else "")
            break
    b = b[:-1] if b.endswith("e") and len(b) > 4 else b
    return SAME.get(b, b)


def words(s):
    return [stem(w) for w in re.findall(r"\w+", plainly(s)) if w not in STOP]


COUNT = {w: str(i) for i, w in enumerate("zero one two three four five six seven eight nine ten eleven twelve".split()) if i > 1}
COUNT.update(fifteen="15", twenty="20", thirty="30", sixty="60", ninety="90")
UNIT = r"(second|minute|hour|day|week|month|quarter|year)"
MONTHS = "January February March April June July August September October November December".split()
COMMON = set("IT HR OK FAQ CEO CTO CFO CISO COO CIO VP PDF RFP RFI NA N/A US USA UK EU ID URL TBC AM PM II III IV AND OR NOT NO YES THE ALL".split())


def facts(s):
    """The things in a text that are either right or wrong: numbers, spans of time, dates, standards and named technology."""
    s = unicodedata.normalize("NFKC", str(s))
    out = {}
    t = re.sub(r"(?m)^\s*(\(?\d{1,2}[.)]|[-•*])\s+", "", s)
    t = re.sub(r"(?<=\d),(?=\d{3}\b)", "", t)
    t = re.sub(r"\b(" + "|".join(COUNT) + r")\b", lambda m: COUNT[m[0].lower()], t, flags=re.I)
    for m in re.finditer(r"(?<![\w.])[$€£]?(\d+(?:\.\d+)*)(?=(\s*%|[-\s]+(?:business |working |calendar |consecutive )?" + UNIT + r")?)", t, re.I):
        n = re.sub(r"^(\d+\.\d*?)0+$", r"\1", m[1]).rstrip(".")
        u = (m[2] or "").strip(" -").lower().split(" ")[-1].split("-")[-1]
        out[n + (" " + u if u else "")] = m[0].strip() + (m[2] or "")
    for m in re.finditer(r"\b[A-Za-z]*\d+(?:[.x]\d+)*[A-Za-z]*\b|\b[A-Z][A-Z&/]+[A-Z]\b|\b[A-Z]{2,}s?\b|\b[a-z]*[A-Z][a-z]+[A-Z]\w*\b", t):
        w = m[0]
        if w.upper() in COMMON or re.fullmatch(r"\d+(\.\d+)*", w):
            continue
        for x in re.findall(r"\d+|[A-Za-z]+", w) if re.fullmatch(r"\d+x\d+", w) else [w]:
            out[re.sub(r"(?<=[a-z]{2})s$", "", x.lower()) if not x.isdigit() else x] = w
    for m in re.finditer(r"\b(?:(?:every|each|per|once an?) (?:single )?" + UNIT + r"(?!s)|(dai|week|month|quarter|year|annual)(?:ly)?\b(?! \d))", t, re.I):
        w = (m[1] or m[2]).lower()
        if m[1] or re.fullmatch(r"(daily|weekly|monthly|quarterly|yearly|annual|annually)", m[0], re.I):
            out["every " + {"dai": "day", "annual": "year"}.get(w, w)] = m[0]
    for m in re.finditer(r"\b(" + "|".join(MONTHS) + r"|May(?= \d))\b", t):
        out[m[0].lower()] = m[0]
    return out


def unproven(answer, sources):
    have = {}
    for s in sources:
        have.update(facts(s))
    spans = set(have)
    nums = {k.split(" ")[0] for k in have}
    out = []
    for k, shown in facts(answer).items():
        n, _, u = k.partition(" ")
        if n == "every" and k not in spans:
            out.append(shown)
            continue
        if k in spans or (u and n in nums and not any(x.startswith(n + " ") for x in spans)) or (not u and n in nums):
            continue
        out.append(" ".join(shown.split()))
    return out


def lean(pick, text=""):
    s = (pick or "").strip().lower() or re.split(r"[\s,.;:]", (text or "").strip().lower(), maxsplit=1)[0]
    if re.match(r"(not applicable|n/?a\b)", s):
        return "na"
    if re.match(r"(no\b|not\b|non|false|does not|doesn|cannot|unable)", s):
        return "no"
    if re.match(r"(yes|y$|true|compl|fully|full\b|meets|in place|supported|standard)", s):
        return "yes"
    return ""


def limit(q):
    m = re.search(r"(?:max(?:imum)?(?: of)?|up to|no more than|limit(?:ed)?(?: to)?|not (?:to )?exceed|within|under)[\s:]*(\d[\d,]*)\s*(word|char)", q, re.I) or re.search(r"(\d[\d,]*)\s*[- ]?(word|char)\w*\s*(?:max|limit|or (?:less|fewer))", q, re.I)
    return [int(m[1].replace(",", "")), m[2].lower()] if m else None


# --- the book ---

class Book:
    def __init__(self, root):
        self.root = root
        self.cfg = load(self.p("vanwinkle.json"))
        if self.cfg is None:
            raise Bad("no answers folder here. Start one with: init")
        self.months = self.cfg.get("review_months", 12)
        self.items, self.log = {}, []
        if os.path.exists(self.p("library.jsonl")):
            with open(self.p("library.jsonl"), encoding="utf-8") as f:
                for i, l in enumerate(f, 1):
                    if not l.strip():
                        continue
                    try:
                        e = json.loads(l)
                    except ValueError:
                        raise Bad(f"library.jsonl line {i} is damaged. Nothing was changed")
                    self._apply(e)
        self.docs = load(self.p("sources", "index.json"), {})
        self._index = None
        self.asked = {}
        for x in self.items.values():
            self._ask(x)

    def _ask(self, x):
        for q in [x["q"]] + x.get("also", []):
            self.asked.setdefault(same(q), set()).add(x["id"])

    def twins(self, q):
        """Live answers to this very question."""
        return [self.items[i] for i in sorted(self.asked.get(same(q), ())) if not self.items[i].get("gone")]

    def p(self, *a):
        return os.path.join(self.root, *a)

    def _apply(self, e):
        self.log.append(e)
        x = self.items.setdefault(e["id"], {"id": e["id"]})
        x.update(e["set"])

    def write(self, i, **kv):
        old = self.items.get(i, {})
        kv = {k: v for k, v in kv.items() if old.get(k) != v}
        if not kv:
            return
        e = {"id": i, "at": str(today()), "set": kv}
        with open(self.p("library.jsonl"), "a", encoding="utf-8", newline="\n") as f:
            f.write(json.dumps(e, ensure_ascii=False) + "\n")
        self._apply(e)
        self._ask(self.items[i])
        self._index = None

    def live(self):
        return [x for x in self.items.values() if not x.get("gone")]

    def new_id(self):
        return f"A{len(self.items) + 1}"  # nothing is ever taken out of the log

    def due(self, x):
        """The day an answer has to be looked at again."""
        if x.get("until"):
            return x["until"]
        d = date.fromisoformat(x["on"])
        return str(d + timedelta(round(self.months * 30.44)))

    def stale(self, x):
        return self.due(x) < str(today())

    def names(self):
        return {n: [n] + a for n, a in self.cfg.get("customers", {}).items()}

    def mask(self, text, customer):
        if not customer:
            return text
        for a in sorted(self.names().get(customer, [customer]), key=len, reverse=True):
            if a[-1:] in "sS":
                text = re.sub(r"(?<!\w)" + re.escape(a) + r"['’](?!\w)", "{customer}'s", text)
            text = re.sub(r"(?<!\w)" + re.escape(a) + r"(?!\w)", "{customer}", text)
        return text

    def mask_all(self, text, but=None):
        for n in self.names():
            if n == but:
                continue
            text = self.mask(text, n).replace("{customer}", "another customer")
        return text

    def leaks(self, text, customer):
        ok = {n.lower() for n in self.cfg.get("may_name", [])} | {x.lower() for x in self.names().get(customer, [customer])}
        return sorted({n for n, a in self.names().items() if n.lower() not in ok for x in a if x.lower() not in ok and re.search(r"(?<!\w)" + re.escape(x) + r"(?!\w)", text, re.I if len(x) > 5 else 0)})

    def customer(self, name, also=()):
        c = self.cfg.setdefault("customers", {})
        if name:
            c[name] = sorted(set(c.get(name, [])) | {a for a in also if a and a != name})
            save(self.p("vanwinkle.json"), self.cfg)

    # passages of documents, as D1:12 where 12 is the paragraph
    def passages(self, d):
        with open(self.p("sources", d + ".txt"), encoding="utf-8") as f:
            return [s for s in re.split(r"\n\s*\n", f.read()) if s.strip()]

    def source(self, i):
        """(text to check against, how it reads, is it out of date, entry)"""
        if i in self.items:
            x = self.items[i]
            if x.get("gone"):
                raise Bad(f"{i} was retired: {x['gone']}")
            return f"{x['q']}\n{x.get('pick', '')}\n{x['a']}", f"{x['source']}, {x['on']}", self.stale(x), x
        d, _, n = i.partition(":")
        if d in self.docs and n.isdigit():
            ps = self.passages(d)
            if 1 <= int(n) <= len(ps):
                m = self.docs[d]
                return ps[int(n) - 1], f"{m['title']}, {m['on']}", self.stale(m), None
        raise Bad(f"there is no source {i}")

    def index(self):
        if self._index is None:
            rows = []
            for x in self.live():
                q = words(x["q"])
                rows.append((x["id"], collections.Counter(q * 3 + words(x["a"])), set(q)))
            for d in self.docs:
                for n, s in enumerate(self.passages(d), 1):
                    if len(s.split()) > 3:
                        rows.append((f"{d}:{n}", collections.Counter(words(s)), set()))
            df = collections.Counter(w for r in rows for w in r[1])
            avg = sum(sum(r[1].values()) for r in rows) / len(rows) if rows else 1
            where = collections.defaultdict(list)
            for k, x in enumerate(rows):
                for w in x[1]:
                    where[w].append(k)
            self._index = rows, df, avg, where
        return self._index

    def find(self, q, top=5):
        rows, df, avg, where = self.index()
        want, N = set(words(re.sub(r"\([^)]*\d[^)]*(word|char)[^)]*\)", "", q))), len(rows)
        me = {x["id"] for x in self.twins(q)}
        rare = lambda w: math.log(1 + (N - df[w] + .5) / (df[w] + .5))
        whole = sum(rare(w) for w in want)
        out = []
        for i, c, qs in (rows[k] for k in sorted({k for w in want for k in where.get(w, ())} | {k for k, x in enumerate(rows) if x[0] in me})):
            s, size = 0, sum(c.values())
            for w in want & c.keys():
                s += rare(w) * c[w] * 2.2 / (c[w] + 1.2 * (.25 + .75 * size / avg))
            hit = want & (qs | c.keys())
            if not s and i not in me:
                continue
            weak = sum(rare(w) for w in hit) < .3 * whole
            j = len(want & qs) / len(want | qs) if qs else 0
            exact = i in me
            out.append((exact, s * (1 + j) * (.3 if weak else 1), i, weak and not exact))
        out.sort(key=lambda r: (-r[0], -r[1], r[2]))
        out = [r for r in out if not r[3]][:top] or out[:2]
        return [(i, "loose" if w else e) for e, s, i, w in out if e or s > .25 * out[0][1]]

    def clashes(self):
        """Pairs of live answers to nearly the same question that don't agree."""
        L = [(x, set(words(x["q"])), set(re.findall(r"\w+", plainly(x["q"])))) for x in self.live()]
        by = collections.defaultdict(list)
        for k, (x, w, _) in enumerate(L):
            for t in w:
                by[t].append(k)
        out = []
        for k, (x, w, r) in enumerate(L):
            seen = collections.Counter(j for t in w for j in by[t] if j > k)
            for j, n in seen.items():
                y, v, s = L[j]
                if n / len(w | v) < .75 or (r ^ s) & OPPOSITE:
                    continue
                why = disagree(x, y)
                if why:
                    out.append((x, y, why))
        return out


def named(text, customer):
    """An answer kept for any customer, with this one's name in it."""
    if customer[-1:] in "sS":
        text = re.sub(r"\{customer\}['’]s", lambda m: customer + "'", text)
    return text.replace("{customer}", customer)


def disagree(x, y):
    a, b = lean(x.get("pick"), x.get("a")), lean(y.get("pick"), y.get("a"))
    if {a, b} == {"yes", "no"}:  # "not applicable" is usually about a different part of the form
        return f"one says {a}, the other {b}"
    f, g = facts(x["a"]), facts(y["a"])
    f, g = [{k for k in s if k[0].isdigit() or k.startswith("every ")} for s in (f, g)]
    units = lambda s: {k.split(" ")[1]: k for k in s if " " in k}
    if f and g and not f & g and set(units(f)) & set(units(g)):
        return f"{', '.join(sorted(f))} against {', '.join(sorted(g))}"
    return ""


# --- finding the questions in a file ---

Q = re.compile(r"\b(question|requirement|control|inquiry|criteria|criterion|query|description|specification|ask)s?\b", re.I)
A = re.compile(r"\b(response|answer|comment|explanation|detail|narrative|reply|remark|note|justification|additional information|supplier|bidder|vendor)s?\b", re.I)
C = re.compile(r"(yes\s*/\s*no|y\s*/\s*n\b|\bcompl(y|ies|iant|iance)\b|\bmeets?\b|\bin place\b|\bstatus\b|\bsupported\b|\bcode\b)", re.I)
I = re.compile(r"^\W*((question|ques|q|req(uirement)?|control|item|section|criteri(a|on)|s)?[\s./]*(#|no|num|number|id|ref|reference|n)|item)\W*$", re.I)
MORE = re.compile(r"\b(comment|explanation|detail|additional information|narrative|justification|remark|note|description)s?\b", re.I)
THEIRS = re.compile(r"\b(internal|scor\w+|weight\w*|points?|reviewer|analyst|guidance|instructions?|category|priority|control|specification|title|domain|csc|for .{1,20} use)\b", re.I)
OTHER = re.compile(r"\b(evidence|attachment|link|url|weight|score|points|internal|for .{1,20} use|reviewer|guidance|instructions?)\b", re.I)


def layout(s, forced=None):
    """Which column is which: {"q","text","choice","id","rows":[a,b]} or None. "sure" when the sheet has headings that say so."""
    if forced:
        return dict({"id": None, "text": None, "choice": None}, **forced)
    R, W = s.size()
    if s.name == "Text":
        return {"q": 1, "text": 2, "choice": 3 if s.lists else None, "id": None, "rows": [1, R]} if any(files.asks(v) for (r, c), v in s.cells.items() if c == 1 and r not in getattr(s, "headings", ())) else None
    best = None
    for r in range(1, min(R, 40) + 1):
        cs = {c: s.get(r, c) for c in range(1, W + 1) if s.get(r, c) and len(s.get(r, c)) < 90}
        ids = [c for c, v in cs.items() if I.match(v)]
        qs = [c for c, v in cs.items() if Q.search(v) and c not in ids and not files.asks(v)]
        body = {c: [s.get(k, c) for k in range(r + 1, R + 1) if s.get(k, c)] for c in range(1, W + 1)}
        if not qs and sum(bool(A.search(v)) for v in cs.values()) > 1:  # the heading over the questions is a topic, or missing
            left = [c for c in range(1, min(c for c, v in cs.items() if A.search(v))) if sum(map(files.asks, body[c])) > 1]
            qs = left[-1:]
        if not qs or len(cs) < 2:
            continue
        qs.sort(key=lambda c: (not re.search("question", s.get(r, c), re.I), -sum(map(files.asks, body[c])), -sum(map(len, body[c]))))
        q = qs[0]
        rest = [c for c in cs if c != q and c not in ids and (c not in qs[1:] or c > q and MORE.search(cs[c]) and (re.search(r"\b(implementation|optional|recommended|your|vendor|csp|supplier)\b", cs[c], re.I) or len(body[c]) < len(body[q]) / 3)) and not OTHER.search(cs[c])]
        lists = [c for c in rest if any(s.options(k, c) for k in range(r + 1, R + 1))]
        ch = lists or [c for c in rest if C.search(cs[c])]
        tx = [c for c in rest if (A.search(cs[c]) or MORE.search(cs[c])) and c not in ch[:1]]
        if not ch and len(tx) > 1 and MORE.search(cs[tx[1]]) and not MORE.search(cs[tx[0]]):
            ch, tx = tx[:1], tx[1:]
        ids = ids or [c for c in range(1, q) if len(body[c]) >= len(body[q]) / 2 and sum(bool(re.fullmatch(r"\S*\d\S*", v)) for v in body[c]) > len(body[c]) / 2]
        if ch or tx:
            score = 2 * bool(tx) + bool(ch) + bool(ids)
            if not best or score > best[0]:
                best = score, {"sure": True, "top": r, "q": q, "text": tx[0] if tx else None, "choice": ch[0] if ch else None, "id": ids[0] if ids else None, "mixed": bool(lists) and not C.search(cs[ch[0]]), "rows": [r + 1, R]}
                first = next(k for k in range(1, r + 1) if s.get(k, (ch or tx)[0]) == cs[(ch or tx)[0]])
                while ids and first > 1 and s.get(first, q) and re.fullmatch(r"\S*\d\S*", s.get(first, ids[0])):
                    first -= 1
                k = first
                while ids and k > 1 and s.get(k - 1, q) and re.fullmatch(r"[A-Z]*[-.]?\d\S*", s.get(k - 1, ids[0])):
                    k -= 1
                first = k - 1 if k < first else first
                best[1].update(rows=[first + 1, R])  # the same heading further up: a block of questions with fewer columns
    if best:
        return best[1]
    size = {c: [len(v) for (r, k), v in s.cells.items() if k == c and files.asks(v)] for c in range(1, W + 1)}
    q = max(size, key=lambda c: len(size[c]), default=None)
    if not q or not size[q]:
        return None
    first = min(r for (r, c), v in s.cells.items() if c == q and files.asks(v))
    ch = next((c for c in range(q + 1, W + 4) if s.options(first, c)), None)
    word = hasattr(s, "under")
    tx = None if ch else next((c for c in range(q + 1, W + 2) if sum(bool(s.get(r, c)) for r in range(first, R + 1)) < (R - first + 1) / 3), None)
    if word and (tx or 0) > W:
        tx = None
    if word and not tx and not ch and first < R:  # the answer goes in the box under the question
        return {"q": q, "text": q, "choice": None, "id": None, "below": True, "rows": [first, R]}
    return {"q": q, "text": tx, "choice": ch, "id": q - 1 if q > 1 and all(len(s.get(r, q - 1)) < 14 for r in range(first, R + 1)) and any(s.get(r, q - 1) for r in range(first, R + 1)) else None, "rows": [first, R]} if tx or ch else None


def extras(s, m):
    """Other empty columns meant for us, such as an evidence link or who owns the control."""
    if not m.get("sure") or s.name == "Text":
        return {}
    r, span = m["rows"][0] - 1, max(m["rows"][1] - m["rows"][0] + 1, 1)
    out = {}
    for c in range(m["q"] + 1, s.size()[1] + 1):
        h = s.get(r, c)
        menu = any(s.options(k, c) for k in range(r + 1, min(r + span, r + 20) + 1)) and not re.search(r"\b(internal|scor\w+|weight\w*|reviewer|analyst)\b", h, re.I)
        if h and c not in (m["text"], m["choice"], m["id"]) and (menu or not THEIRS.search(h)) and sum(bool(s.get(k, c)) for k in range(r + 1, r + span + 1)) < span / 10:
            out[letter(c)] = h
    return out


def rows(s, m):
    """Every question in a sheet, with the heading it falls under."""
    head = getattr(s, "under", "")
    if m.get("sure") and not Q.search(s.get(m["rows"][0] - 1, m["q"])):
        head = next((s.get(m["rows"][0] - 1, c) for c in range(1, m["q"] + 1) if s.get(m["rows"][0] - 1, c)), head)
    heads = getattr(s, "headings", None)
    for r in range(m["rows"][0], min(m["rows"][1], s.size()[0]) + 1):
        t = s.get(r, m["q"])
        num = s.get(r, m["id"]) if m.get("id") else ""
        if s.name == "Text":
            if heads and r in heads:
                head = t
            elif t and files.asks(t):
                yield r, "", head, t
            continue
        if m.get("below"):
            if files.asks(t) and r < s.size()[0] + 1 and not files.asks(s.get(r + 1, m["q"])):
                yield r, "", head, t
            continue
        if m.get("sure") and any(c and s.get(r, c) and s.get(r, c) == s.get(m["rows"][0] - 1, c) for c in (m["text"], m["choice"])):
            head = next(s.get(r, c) for c in range(1, s.size()[1] + 1) if s.get(r, c))  # the headings, printed again
            continue
        full = [v for c in range(1, s.size()[1] + 1) for v in [s.get(r, c)] if v]
        if not t:
            if len(full) == 1 and len(full[0]) < 120:
                head = full[0]
            continue
        if any(c and s.home(r, c) == s.home(r, m["q"]) for c in (m["text"], m["choice"])):
            head = t  # one heading merged across the row
            continue
        filled = any(s.get(r, c) for c in (m["text"], m["choice"]) if c)
        if not filled and not files.asks(t) and len(t.split()) <= 7 and (len(full) == 1 or m.get("id") and not re.search(r"\d", num)) and not (m.get("choice") and s.options(r, m["choice"]) and num):
            head = t
            continue
        yield r, num, head, t


def places(s, m, r):
    """Where the pick and the words go on this row. Some forms change columns from block to block."""
    text, choice = m.get("text"), m.get("choice")
    if m.get("sure") and text and choice:
        k = m["top"]
        label, more = s.get(k, choice), s.get(k, text)
        up = next((j for j in range(r - 1, 0, -1) if s.get(j, choice) == label), None)
        if label and more and (up is None or not s.get(up, text)) and not s.get(r, text):
            text = None  # nothing here is headed as the place for words
    menu = bool(choice) and s.options(*s.home(r, choice)) is not None
    if choice and not menu and (not text or m.get("mixed")):
        return {"text": choice}
    return {"text": text, "choice": choice}


def mapping(specs, book):
    out = {}
    for s in specs or []:
        name, _, rest = s.rpartition(":")
        sh = next((x for x in book.sheets if x.name.lower() == name.strip().lower()), None)
        if not sh:
            raise Bad(f"no sheet called '{name}'. There is: {', '.join(x.name for x in book.sheets)}")
        if rest.strip() == "skip":
            out[sh.name] = None
            continue
        m = {"rows": [1, sh.size()[0]]}
        for kv in rest.split(","):
            k, _, v = kv.strip().partition("=")
            if k == "rows" and re.fullmatch(r"\d+-\d*", v):
                a, b = v.split("-")
                m["rows"] = [int(a), int(b or sh.size()[0])]
            elif k in ("q", "text", "choice", "id") and re.fullmatch("[A-Za-z]{1,3}", v):
                m[k] = files.col(v.upper())
            else:
                raise Bad(f"can't read '{kv}'. Use --map \"Sheet:q=B,choice=C,text=D,id=A,rows=5-80\" or \"Sheet:skip\"")
        if "q" not in m or not (m.get("text") or m.get("choice")):
            raise Bad("a map needs q and at least one of text or choice")
        out[sh.name] = m
    return out


def for_them(s):
    return bool(re.search(r"\b(evaluation|evaluator|analyst|scoring|scorecard|internal|instructions?)\b", s.name, re.I))


def survey(f, specs):
    forced = mapping(specs, f)
    out = []
    for s in f.sheets:
        if s.name in forced:
            m = layout(s, forced[s.name]) if forced[s.name] else None
        else:
            m = None if s.hidden or for_them(s) or specs and any(v for v in forced.values()) else layout(s)
        out.append((s, m, list(rows(s, m)) if m else []))
    if any(m and m.get("sure") for _, m, _ in out):  # a proper table of questions somewhere: a lone sentence elsewhere is an instruction
        out = [(s, None, []) if m and s.name != "Text" and s.name not in forced and not m.get("sure") and len(q) < 3 and not m["choice"] else (s, m, q) for s, m, q in out]
    return out


def says(m):
    if m.get("below"):
        return f"questions in {letter(m['q'])}, answers in the box under each"
    return ", ".join(f"{n} in {letter(m[k])}" for k, n in (("id", "number"), ("q", "question"), ("choice", "pick"), ("text", "answer")) if m.get(k)) + f", rows {m['rows'][0]} to {m['rows'][1]}"


def report(plan):
    for s, m, qs in plan:
        if m:
            also = extras(s, m)
            spare = [f'{letter(c)} "{short(s.get(m["rows"][0] - 1, c), 30)}"' for c in range(1, s.size()[1] + 1) if m["rows"][0] > 1 and s.get(m["rows"][0] - 1, c) and c not in (m["q"], m["text"], m["choice"], m["id"]) and letter(c) not in also]
            print(f"  {s.name}: {many(len(qs), 'question')} ({says(m)})" + ("".join(f'. Also ours to fill: {k} "{short(h, 40)}"' for k, h in also.items())) + (f". Not touched: {', '.join(spare)}" if spare and s.name != "Text" else ""))
        elif s.cells:
            print(f"  {s.name}: no questions taken" + (" (hidden sheet)" if s.hidden else " (by its name, for the customer's own use)" if for_them(s) else ""))


# --- commands: the library ---

def init(o):
    p = os.path.join(o.dir, "vanwinkle.json")
    if os.path.exists(p):
        raise Bad("there is already an answers folder here")
    save(p, {"name": o.name, "people": [], "review_months": 12, "customers": {}, "may_name": [], "never": []})
    print(f"Started {o.dir}")


def config(o):
    b = Book(o.dir)
    if o.key:
        v = sys.stdin.read() if o.value == "-" else o.value
        try:
            v = json.loads(v)
        except (ValueError, TypeError):
            pass
        want = {"name": str, "people": list, "review_months": int, "customers": dict, "may_name": list, "never": list, "voice": str}
        if o.key not in want:
            raise Bad(f"no setting called {o.key}. There is: {', '.join(want)}")
        if not isinstance(v, want[o.key]):
            raise Bad(f"{o.key} has to be a {want[o.key].__name__}, as JSON")
        if o.key == "people" and not all(isinstance(x, dict) and x.get("name") for x in v):
            raise Bad('people look like [{"name": "Priya Nair", "email": "priya@example.com", "knows": "security, privacy"}]')
        b.cfg[o.key] = v
        save(b.p("vanwinkle.json"), b.cfg)
    print(json.dumps(b.cfg, ensure_ascii=False, indent=1))


def add_item(b, q, a, pick, source, on, **more):
    """Returns what happened: new, same or changed."""
    twin = next(iter(b.twins(q)), None)
    more = {k: v for k, v in more.items() if v}
    if twin:
        if same(twin["a"]) == same(a) and (twin.get("pick") or "").lower() == (pick or "").lower():
            if on > twin["on"]:
                b.write(twin["id"], on=on, source=source, **more)
            return "same", twin["id"], None
        old = dict(twin)
        if on < twin["on"]:
            return "older", twin["id"], old
        b.write(twin["id"], a=a, pick=pick or "", source=source, on=on, by=more.pop("by", ""), until=more.pop("until", ""), **more)
        return "changed", twin["id"], old
    i = b.new_id()
    b.write(i, q=q, a=a, pick=pick or "", source=source, on=on, **more)
    return "new", i, None


POINTS = re.compile(r"\W*(?:(?:same as|see|refer to|as per|as in|please see|same as in)\s+(?:question |answer |item |#)?([A-Z&]{0,6}[-.]?\d[\w.\-]*?)|(?:same )?as above|see above|ditto)\W*", re.I)


def learn(o):
    b = Book(o.dir)
    f = files.read(o.file)
    if f is None:
        raise Bad("learn reads .xlsx, .docx and .csv. For a policy or any other document use: doc")
    on = day(o.on)
    if on > str(today()):
        raise Bad("that date is in the future. Give the day it was sent")
    plan = survey(f, o.map)
    report(plan)
    got, blank = [], 0
    for s, m, qs in plan:
        for r, num, head, q in qs:
            at = places(s, m, r)
            a = s.get(r + bool(m.get("below")), at["text"]) if at["text"] else ""
            pick = s.get(r, at["choice"]) if at.get("choice") else ""
            if files.PLACEHOLDER.fullmatch(a):
                a = ""
            if not a and not pick:
                blank += 1
                continue
            if len(pick.split()) > 6 or not lean(pick) and s.options(r, m["choice"] or 0) is None and len(pick) > 12:  # words, not a pick
                a, pick = "\n".join(x for x in (pick, a) if x), ""
            elif pick and not a and not lean(pick) and s.options(r, m["choice"] or 0) is None:
                a, pick = pick, ""
            got.append((q, a or pick, pick, head, num))
    by_id, loose = {}, []
    for k, (q, a, p, h, num) in enumerate(got):  # "Same as DOCU-01" means nothing once it is on its own
        m = POINTS.fullmatch(a)
        if m:
            t = by_id.get((m[1] or "").lower()) if m[1] else (got[k - 1][1] if k else None)
            if t:
                a = t
                got[k] = (q, a, p, h, num)
        if POINTS.fullmatch(a) or re.search(r"\b(same as|as|see) (above|below)\b", a, re.I):
            loose.append(q)
        by_id[num.lower()] = a
    got = [g[:4] for g in got]
    if loose:
        print(f"{many(len(loose), 'answer')} lean on another one (\"as above\"), so they won't make sense alone: " + "; ".join(short(q, 50) for q in loose[:4]))
    if o.look:
        for q, a, p, h in got[:o.n]:
            print(f"\nQ {short(q, 200)}\nA {('[' + p + '] ') if p else ''}{short(a, 260)}")
        print(f"\n{many(len(got), 'answer')} would be learned, {blank} blank. Nothing saved yet")
        return
    b.customer(o.customer, o.alias or [])
    src = f"Sent to {o.customer}"
    n = collections.Counter()
    changed = []
    for q, a, p, h in got:
        what, i, old = add_item(b, b.mask(q, o.customer), b.mask(a, o.customer), p, src, on, topic=h)
        n[what] += 1
        if what in ("changed", "older"):
            changed.append((what, i, old, a))
    print(f"Learned {n['new']} new, {n['same']} already known, {n['changed']} changed, {n['older']} older than what is here and left out. {blank} had no answer")
    for what, i, old, a in changed[:12]:
        w, z = (old["a"], a) if what == "changed" else (a, old["a"])
        print(f"{i} {short(old['q'], 90)}\n   was: {short(w)}\n   now: {short(z)}")
    if len(changed) > 12:
        print(f"and {len(changed) - 12} more")


def doc(o):
    b = Book(o.dir)
    on = day(o.on)
    f = files.read(o.file) if o.file.lower().endswith((".docx", ".xlsx", ".csv", ".doc", ".xls")) else None
    if isinstance(f, files.Word):
        ps = [("# " if h else "") + t for _, t, h in f.paras if t]
        ps += [" | ".join(s.get(r, c) for c in range(1, s.size()[1] + 1) if s.get(r, c)) for s in f.sheets if s.name != "Text" for r in range(1, s.size()[0] + 1)]
    elif f:
        ps = [" | ".join(s.get(r, c) for c in range(1, s.size()[1] + 1) if s.get(r, c)) for s in f.sheets for r in range(1, s.size()[0] + 1)]
    else:
        with open(o.file, "rb") as h:
            raw = h.read(files.LIMIT)
        if raw[:5] == b"%PDF-" or b"\0" in raw[:4000]:
            raise Bad("this isn't text. Read it yourself, save its words to a .txt file, exactly as they are, and add that")
        ps = re.split(r"\n\s*\n", raw.decode("utf-8", "replace").replace("\r\n", "\n"))
    ps = [re.sub(r"\n\s*\n", "\n", p.strip()) for p in ps if p.strip()]
    if not ps:
        raise Bad("no text in it")
    title = o.title or os.path.basename(o.file)
    i = next((k for k, v in b.docs.items() if v["title"] == title), None) or f"D{max([int(k[1:]) for k in b.docs] or [0]) + 1}"
    put(b.p("sources", i + ".txt"), "\n\n".join(ps) + "\n")
    new = i not in b.docs
    b.docs[i] = {k: v for k, v in dict(title=title, on=on, until=day(o.until)).items() if v}
    save(b.p("sources", "index.json"), b.docs)
    print(f"{i} {title}: {many(len(ps), 'passage')}, {'added' if new else 'replaced'}. Good until {b.due(b.docs[i])}")


def add(o):
    b = Book(o.dir)
    if not o.by:
        raise Bad("say who gave this answer: --by \"Priya Nair\"")
    what, i, old = add_item(b, o.q, o.a, o.pick, o.source or f"{o.by} said", day(o.on), by=o.by, until=day(o.until))
    if what == "older":
        raise Bad(f"{i} is newer than that. It says: {short(old['a'])}")
    print(f"{i} {what}" + (f". It was: {short(old['a'])}" if old else ""))


def edit(o):
    b = Book(o.dir)
    if o.id not in b.items:
        raise Bad(f"there is no {o.id}")
    if o.what == "retire":
        if not o.why:
            raise Bad("say why: --why \"we stopped using this data center\"")
        b.write(o.id, gone=o.why)
        print(f"{o.id} retired. It won't be used again, and stays in the history")
    elif o.what == "restore":
        b.write(o.id, gone="")
        print(f"{o.id} is back")
    elif o.what == "fresh":
        if not o.by:
            raise Bad("say who checked it: --by \"Priya Nair\"")
        b.write(o.id, on=str(today()), by=o.by, until=day(o.until) or "")
        print(f"{o.id} checked by {o.by}, good until {b.due(b.items[o.id])}")
    else:
        for e in b.log:
            if e["id"] == o.id:
                print(e["at"], json.dumps(e["set"], ensure_ascii=False))


def show_source(b, i, exact=False, q=None, room=700):
    t, where, old, x = b.source(i)
    loose, exact = exact == "loose", exact is True
    tag = ("LOOSE, may have nothing to do with it, " if loose else "") + ("SAME QUESTION, " if exact else "") + where + (f", checked by {x['by']}" if x and x.get("by") else "") + (", OUT OF DATE" if old else "")
    print(f"  {i} ({tag})")
    if x:
        if not exact:
            print(f"     Q {short(x['q'], 220)}")
            if q:
                r, y = (set(re.findall(r"\w+", re.sub(r"\bat least (?=annual|once|every|one|a )|\bmost (?=recent|current)", "", plainly(t)))) for t in (q, x["q"]))
                w = r ^ y
                if w & OPPOSITE:
                    print(f"     CAREFUL, not the same question: {', '.join(sorted(w & OPPOSITE))}")
        print(f"     A {('[' + x['pick'] + '] ') if x.get('pick') else ''}{short(x['a'], room)}")
    else:
        print(f"     {short(t, room)}")


def find(o):
    b = Book(o.dir)
    hits = b.find(o.q, o.n)
    for i, e in hits:
        show_source(b, i, e, o.q, 3000)
    if not hits:
        print("Nothing in the library or the documents mentions this")


def list_(o):
    """Every question the library can answer, one line each, to match by meaning when the words differ."""
    b = Book(o.dir)
    for x in b.live():
        print(f"{x['id']} {short(x['q'], 110)}" + (" (OUT OF DATE)" if b.stale(x) else ""))
    for i, d in b.docs.items():
        print(f"{i} document: {d['title']}, {many(len(b.passages(i)), 'passage')}" + (" (OUT OF DATE)" if b.stale(d) else ""))


def upkeep(o):
    b = Book(o.dir)
    L = b.live()
    old = sorted((x for x in L if b.stale(x)), key=b.due)
    soon = [x for x in L if not b.stale(x) and b.due(x) <= str(today() + timedelta(45))]
    c = b.clashes()
    dd = [(i, d) for i, d in b.docs.items() if b.stale(d)]
    print(f"{many(len(L), 'answer')}, {many(len(b.docs), 'document')}. {len(old)} out of date, {len(soon)} due within 45 days, {many(len(c), 'pair')} found that disagree (only near-identical questions are compared)")
    for x, y, why in c[:o.n]:
        print(f"DISAGREE {why}\n  {x['id']} {x['on']} {short(x['q'], 80)}: {short(x['a'], 90)}\n  {y['id']} {y['on']} {short(y['q'], 80)}: {short(y['a'], 90)}")
    for i, d in dd:
        print(f"OLD DOCUMENT {i} {d['title']}, {d['on']}, was good until {b.due(d)}")
    for x in old[:o.n]:
        print(f"OUT OF DATE {x['id']} since {b.due(x)}: {short(x['q'], 80)}")
    for x in soon[:o.n]:
        print(f"SOON {x['id']} on {b.due(x)}: {short(x['q'], 80)}")


# --- commands: a questionnaire ---

DONE = ("approved", "skip")


def job_dir(b, name):
    j = b.p("jobs")
    L = sorted(os.listdir(j)) if os.path.isdir(j) else []
    L = [x for x in L if os.path.exists(os.path.join(j, x, "job.json"))]
    hit = [x for x in L if x == slug(name or "")] or [x for x in L if not name or slug(name) in x]
    if len(hit) != 1:
        raise Bad(("which one? " if L else "no questionnaire is open. ") + ", ".join(L))
    return os.path.join(j, hit[0])


def job(b, name):
    d = job_dir(b, name)
    return d, load(os.path.join(d, "job.json"))


def open_job(o):
    b = Book(o.dir)
    f = files.read(o.file)
    if f is None:
        L = load(o.file) if o.file.endswith(".json") else None
        if not isinstance(L, list):
            raise Bad('for a PDF, a portal or pasted text, write the questions to a .json file: [{"q": "...", "section": "...", "id": "1.1", "options": ["Yes", "No"]}]')
        qs = []
        for x in L:
            if not isinstance(x, dict) or not str(x.get("q", "")).strip():
                raise Bad("every question needs a q")
            qs.append({"id": str(x.get("id", "")), "section": x.get("section", ""), "q": x["q"].strip(), "options": x.get("options"), "limit": x.get("limit") or limit(x["q"])})
        if any(q["limit"] and not (isinstance(q["limit"], list) and len(q["limit"]) == 2) for q in qs):
            raise Bad('a limit looks like [500, "char"] or [200, "word"]')
    else:
        plan = survey(f, o.map)
        print("Found:")
        report(plan)
        qs = []
        for s, m, L in plan:
            for r, num, head, q in L:
                x = {"id": num, "section": head or (s.name if len(f.sheets) > 1 and f.kind == "excel" else ""), "q": q, "sheet": s.name, "row": r, "options": None, "limit": limit(q)}
                taken = 0
                for k, h in extras(s, m).items():
                    if (r, files.col(k)) not in s.formulas and not s.get(r, files.col(k)) and s.home(r, files.col(k)) == (r, files.col(k)):
                        x.setdefault("more", {})[k] = {"head": h, "options": s.options(r, files.col(k))}
                at = places(s, m, r)
                if s.name == "Text" and s.options(r, 3) is None:
                    at = {"text": m["text"]}
                for k in ("choice", "text"):
                    if at.get(k):
                        _, c = s.home(r, at[k])
                        x[k] = [r + 1, c] if m.get("below") else [s.home(r, c)[0], c]
                        have = s.get(*x[k])
                        if have and not files.PLACEHOLDER.fullmatch(have) and not re.search("[☐□]", have):
                            taken += 1
                            x["had"] = have
                        if re.search("[☐□]", have) and s.options(*x[k]) is None:
                            x["boxes"] = have
                        if tuple(x[k]) in s.formulas:
                            x["locked"] = "the answer cell holds a formula"
                        op = s.options(*x[k])
                        if op is not None and k == "choice":
                            x["options"] = op
                        elif k == "choice" and m.get("top"):
                            x["hint"] = heading_picks(s.get(m["top"], at[k]))
                if x.get("locked"):
                    x.update(state="theirs", had=x.get("had") or "a formula fills this in")
                if (taken or x.get("locked")) and not (o.over and not x.get("locked")):
                    x["state"] = "theirs"
                qs.append(x)
        if f.kind == "word":
            qs.sort(key=lambda x: f.place(*(["Text", x["row"], 1] if x["sheet"] == "Text" else [x["sheet"], *x[next(k for k in ("text", "choice") if k in x)]])))
        if not qs:
            raise Bad("no questions found. Look at the file with: look <file>, then say where they are with --map \"Sheet:q=B,choice=C,text=D,rows=5-80\"")
        asked = {q["q"] for q in qs}
        for t in {s.get(r, c) for s in f.sheets for r in range(1, s.size()[0] + 1) for c in range(1, s.size()[1] + 1)}:
            if t and t not in asked and limit(t) and not o.limit:
                print(f"THEIR RULE: {short(t, 240)}\n  If that is for every answer, open it with --limit \"{limit(t)[0]} {limit(t)[1]}\"")
        first = {}
        for q in qs:  # one box merged over several rows: the first question gets the text, the others keep only their pick
            at = (q["sheet"], *q["text"]) if q.get("text") else None
            if at and at in first and q.get("choice"):
                del q["text"]
            first.setdefault(at, q)
        spots = collections.Counter((q["sheet"], *q[k]) for q in qs for k in ("choice", "text") if q.get(k))
        if any(n > 1 for n in spots.values()):
            print("NOTE: some questions share one answer cell (merged). Answer them together under the first and skip the others")
    if o.limit:
        every = limit("up to " + o.limit)
        if not every:
            raise Bad('--limit looks like "300 char" or "200 word"')
        for q in qs:
            q["limit"] = q.get("limit") or every
    if o.look:
        for q in qs[:o.n]:
            print(f"  {q['id'] or '-'} [{short(q['section'], 30)}] {short(q['q'], 150)}" + (f"  pick: {' / '.join(q['options'])}" if q.get("options") else ""))
        if len(qs) > o.n:
            print(f"  and {len(qs) - o.n} more. See them all with --n {len(qs)}")
        print("Nothing opened yet")
        return
    name = slug(o.name or f"{o.customer} {today():%Y-%m}")
    d = b.p("jobs", name)
    if os.path.exists(d):
        raise Bad(f"there is already a questionnaire called {name}. Give this one its own --name")
    os.makedirs(d)
    b.customer(o.customer, o.alias or [])
    J = {"name": name, "customer": o.customer, "due": day(o.due), "opened": str(today()), "file": os.path.basename(o.file), "kind": f.kind if f else "list", "questions": []}
    if f:
        shutil.copyfile(o.file, os.path.join(d, J["file"]))
    for n, q in enumerate(qs, 1):
        J["questions"].append({**{k: v for k, v in q.items() if v or k == "q"}, "n": n, "state": q.get("state", "open")})
    save(os.path.join(d, "job.json"), J)
    had = sum(q["state"] == "theirs" for q in J["questions"])
    print(f"Opened {name}: {many(len(qs), 'question')}" + (f", {had} already filled in by them and left alone (--over to answer those too)" if had else ""))
    lim = sum(bool(q.get("limit")) for q in J["questions"])
    blind = [q["n"] for q in J["questions"] if q.get("options") == []]
    if lim:
        print(f"{many(lim, 'question')} with a length limit, which will be enforced")
    if any(q.get("boxes") for q in J["questions"]):
        print(f"NOTE: {sum(bool(q.get('boxes')) for q in J['questions'])} have boxes to tick inside the answer. Write the whole cell again, with ☒ in place of the right ☐")
    if blind:
        print(f"NOTE: the dropdown on {len(blind)} can't be read. Ask what the choices are")
    if any(q.get("locked") for q in J["questions"]):
        print(f"{sum(bool(q.get('locked')) for q in J['questions'])} are filled in by the form's own formulas and were left alone")


def look(o):
    f = files.read(o.file)
    if f is None:
        raise Bad("look reads .xlsx, .docx and .csv")
    for s in f.sheets:
        R, W = s.size()
        if o.sheet and s.name.lower() != o.sheet.lower():
            continue
        print(f"== {s.name}{' (hidden)' if s.hidden else ''}: {R} rows, {W} columns")
        for r in range(o.row, min(R, o.row + o.n - 1) + 1):
            L = [f"{letter(c)}={short(s.get(r, c), 70)}" + (f" <{'/'.join(s.options(r, c)[:6])}>" if s.options(r, c) else "") for c in range(1, W + 3) if s.get(r, c) or s.options(r, c)]
            if L:
                print(f"{r}: " + " | ".join(L))
        if R >= o.row + o.n:
            print(f"rows {o.row + o.n} to {R} not shown. Go on with --row {o.row + o.n}")


def fresh_same(b, q):
    """An answer that can be used again as it is: same question, in date, and nothing disagrees with it."""
    for x in b.twins(q["q"]):
        if b.stale(x):
            continue
        pick, text = x.get("pick", ""), x["a"]
        op = q.get("options")
        if op == [] or q.get("boxes") or q.get("locked"):
            return None
        if op:
            pick = next((v for v in op if v.lower() == (pick or "").lower()), None) or next((v for v in op if lean(v) and lean(v) == lean(pick, text)), None)
            if not pick or sum(lean(v) == lean(pick) for v in op) > 1 and pick.lower() != (x.get("pick") or "").lower():
                return None
        elif q.get("choice"):
            pick = pick or {"yes": "Yes", "no": "No", "na": "N/A"}.get(lean("", text), "")
            if not pick:
                return None
        else:
            if pick and same(text) != same(pick) and lean("", text) != lean(pick):
                text = f"{pick}. {text}"
            pick = ""
        if q.get("choice") and same(text) == same(x.get("pick", "")):
            text = ""
        if not q.get("text") and q.get("choice"):
            text = ""
        return {"n": q["n"], "pick": pick, "answer": text, "from": [x["id"]]}
    return None


def check(b, J, q, d, bad):
    """Checks one draft. Adds to bad what has to be fixed, returns what a person should look at."""
    n, flags = q["n"], []
    a, pick = files.clean(d.get("answer") or "").strip(), str(d.get("pick") or "").strip()
    a = named(a, J["customer"])
    src = d.get("from") or []
    src = [src] if isinstance(src, str) else src
    if not a and not pick:
        bad.append(f"{n}: no answer. If nobody knows, use {{\"n\": {n}, \"ask\": \"who\", \"why\": \"what is missing\"}}")
        return None
    if not src:
        bad.append(f"{n}: no source. An answer comes from the library, a document or a person")
        return None
    texts, items = [], []
    for i in src:
        try:
            t, where, old, x = b.source(str(i))
        except Bad as e:
            bad.append(f"{n}: {e}")
            return None
        texts.append(named(t, J["customer"]))
        if x:
            items.append(x)
        if old:
            flags.append(f"{i} is out of date")
    no = unproven(a, texts + [b.cfg["name"], J["customer"]])
    # "every quarter, not monthly" may repeat what they asked for, to say it isn't so
    no = [x for x in no if not (x.lower() in q["q"].lower() and a.lower().count(x.lower()) == 1 and re.search(r"\b(?:not|rather than|instead of) (?:every |within |in |the |a )?" + re.escape(x), a, re.I))]
    if no:
        bad.append(f"{n}: not in {', '.join(map(str, src))}: {', '.join(no)}")
    if q.get("options"):
        hit = next((v for v in q["options"] if v.lower() == pick.lower()), None)
        if not hit and (pick or not a or not no_pick(q)):
            bad.append(f"{n}: pick has to be one of: {' / '.join(q['options'])}")
        pick = hit or pick
    elif q.get("choice") and not pick and not (a and no_pick(q)):
        bad.append(f"{n}: this one needs a pick, such as Yes or No")
    elif pick and not q.get("choice") and J["kind"] != "list":
        bad.append(f"{n}: there is nowhere to put a pick. Say it in the answer")
    if a and not q.get("text") and J["kind"] != "list":
        bad.append(f"{n}: there is only a pick here, no room for text. Put the caveat in note")
    if q.get("text") and not a and not q.get("choice"):
        bad.append(f"{n}: no answer text")
    if q.get("limit"):
        m, u = q["limit"]
        size = len(a.split()) if u.startswith("word") else len(a)
        if size > m:
            bad.append(f"{n}: {size} {u}s, the limit is {m}")
    leak = b.leaks(a, J["customer"])
    if leak:
        bad.append(f"{n}: names another customer: {', '.join(leak)}")
    for w in b.cfg.get("never", []):
        if re.search(r"(?<!\w)" + re.escape(w) + r"(?!\w)", a, re.I):
            bad.append(f"{n}: says \"{w}\", which is on the never-say list")
    if re.search(r"\[[^\]]*\]|\{[^}]*\}|\bTBD\b|\bTBC\b|\bXX+\b|lorem ipsum", a):
        bad.append(f"{n}: still has a blank to fill in it")
    me = lean(pick, a)
    for x in items:
        if any(same(s) == same(q["q"]) for s in [x["q"]] + x.get("also", [])):
            it = lean(x.get("pick"), x["a"])
            if me and it and me != it:
                flags.append(f"{x['id']} said {it} to this same question")
    if a and not all(same(a) == same(named(x["a"], J["customer"])) for x in items[:1]):
        mine, theirs = set(words(a)), set(words(" ".join(texts)))
        if len(mine) >= 6 and len(mine - theirs) / len(mine) > .5:
            flags.append("mostly words that aren't in the source")
    if POINTS.fullmatch(a) or re.search(r"\b(same as|as|see) (above|below)\b", a, re.I):
        flags.append("points at another answer that may not be next to it here")
    far = ""
    if not set(words(q["q"])) & set(words(" ".join(texts))):
        far = next((f"{i} answers \"{b.items[i]['q']}\"" if i in b.items else f"{i} is from {b.source(i)[1]}" for i in map(str, src) if i != "new"), "")
    more = {}
    for k, v in (d.get("more") or {}).items():
        slot = (q.get("more") or {}).get(k)
        v = files.clean(v).strip()
        if not slot:
            bad.append(f"{n}: there is no column {k} to fill here")
        elif slot["options"] and v not in slot["options"]:
            bad.append(f"{n}: {k} has to be one of: {' / '.join(slot['options'])}")
        elif b.leaks(v, J["customer"]):
            bad.append(f"{n}: {k} names another customer")
        else:
            more[k] = v
    if d.get("note"):
        flags.append(str(d["note"]))
    if d.get("ask"):
        flags.append(f"waiting for {d['ask']}: {d.get('why', '')}")
    return {"who": str(d.get("ask") or ""), "why": str(d.get("why") or "") if d.get("ask") else "", "far": far, "answer": a, "pick": pick, "extra": more, "from": [str(i) for i in src], "flags": flags, "state": "check" if flags else "draft"}


def fill(o):
    b = Book(o.dir)
    path, J = job(b, o.job)
    Qs = {q["n"]: q for q in J["questions"]}
    if o.same:
        clash = {x["id"] for p in b.clashes() for x in p[:2]}
        L = [d for q in J["questions"] if q["state"] == "open" for d in [fresh_same(b, q)] if d and d["from"][0] not in clash]
    else:
        L = json.load(sys.stdin) if o.file == "-" else load(o.file)
        L = [L] if isinstance(L, dict) else L
    if not isinstance(L, list) or not all(isinstance(d, dict) for d in L):
        raise Bad("drafts are a JSON list of objects")
    bad, done, held = [], 0, 0
    for d in L:
        q = Qs.get(d.get("n"))
        if not q:
            bad.append(f"{d.get('n')}: no such question")
            continue
        if q["state"] in ("approved", "theirs") and not o.over:
            bad.append(f"{q['n']}: {'approved already' if q['state'] == 'approved' else 'filled in by them'}. Use --over to change it")
            continue
        if q.get("locked"):
            bad.append(f"{q['n']}: {q['locked']}")
            continue
        keys = ("answer", "pick", "extra", "from", "flags", "far", "who", "why", "by")
        if d.get("ask") and not d.get("answer") and not d.get("pick") or "skip" in d:
            for k in keys:
                q.pop(k, None)
            if d.get("ask"):
                q.update(state="ask", who=str(d["ask"]), why=str(d.get("why", "")))
            else:
                q.update(state="skip", why=str(d["skip"]))
            done += 1
            continue
        mine = []
        r = check(b, J, q, d, mine)
        if mine:
            if not o.same:
                bad += mine
            held += 1
            continue
        for k in keys:
            q.pop(k, None)
        q.update({k: v for k, v in r.items() if v})
        done += 1
    save(os.path.join(path, "job.json"), J)
    if o.same:
        print(f"{many(done, 'question')} answered before in the same words, still in date, reused as it was" + (f". {held} didn't fit here and were left open" if held else ""))
    else:
        print(f"Saved {done} of {len(L)}")
    if bad:
        print("NOT SAVED, fix these:")
        for x in bad:
            print("  " + x)
    print(count(J))
    return 1 if bad else 0


def count(J):
    c = collections.Counter(q["state"] for q in J["questions"])
    name = {"open": "still to do", "draft": "drafted", "check": "to look at", "ask": "waiting for someone", "approved": "approved", "skip": "skipped", "theirs": "filled in by them"}
    return ", ".join(f"{c[k]} {name[k]}" for k in name if c[k])


def next_(o):
    b = Book(o.dir)
    path, J = job(b, o.job)
    L = [q for q in J["questions"] if q["state"] == "open"]
    if o.only:
        L = [q for q in J["questions"] if q["n"] in o.only]
    lost = []
    for q in L[:o.n]:
        print(f"#{q['n']} {('(' + q['id'] + ') ') if q.get('id') else ''}{('[' + short(q['section'], 50) + '] ') if q.get('section') else ''}{q['q']}")
        if q.get("options"):
            print(f"  pick one: {' / '.join(q['options'])}" + (", or leave the pick out: this isn't a yes or no question" if no_pick(q) else "" if q.get("text") else ", no room for text"))
        elif q.get("choice"):
            print("  needs a pick" + (f": {' / '.join(q['hint'])}" if q.get("hint") else "") + (", or leave it out: this isn't a yes or no question" if no_pick(q) else ""))
        for k, m in (q.get("more") or {}).items():
            print(f"  also {k} \"{short(m['head'], 60)}\"" + (f": {' / '.join(m['options'])}" if m["options"] else ""))
        if q.get("limit"):
            print(f"  at most {q['limit'][0]} {q['limit'][1]}s")
        if q.get("boxes"):
            print(f"  boxes: {q['boxes']}")
        hits = b.find(q["q"], o.top)
        for i, e in hits:
            show_source(b, i, e, q["q"])
        if not any(e is not None and e != "loose" for _, e in hits):
            lost.append(q["n"])
        if not hits:
            print("  nothing here in these words")
        print()
    if lost and b.live():
        print(f"NO GOOD MATCH IN WORDS for {', '.join('#' + str(n) for n in lost)}. Before asking anyone, look by meaning " + ("in the whole library with: list\n" if len(b.live()) > 150 else "here:"))
        if len(b.live()) <= 150:
            list_(o)
            print()
    left = len([q for q in L if q["state"] == "open"]) - o.n
    print(f"MORE: {left} still to do after these" if left > 0 else "That is all of them" if L else "Nothing left to do")


def uneven(J):
    """Answers in the same questionnaire that contradict each other."""
    L = [(q, set(words(q["q"])), set(re.findall(r"\w+", plainly(q["q"])))) for q in J["questions"] if q.get("answer") or q.get("pick")]
    out = []
    for i, (q, w, r) in enumerate(L):
        for p, v, s in L[i + 1:]:
            if len(w & v) / max(len(w | v), 1) >= .6 and not (r ^ s) & OPPOSITE:
                why = disagree({"a": q.get("answer", ""), "pick": q.get("pick")}, {"a": p.get("answer", ""), "pick": p.get("pick")})
                if why:
                    out.append((q["n"], p["n"], why))
    return out


def owes(q):
    """Waiting for a person: for the whole answer, or for the part a draft is missing."""
    return q.get("who") if q["state"] in ("ask", "check") else None


def status(o):
    b = Book(o.dir)
    if not o.job:
        j = b.p("jobs")
        for x in sorted(os.listdir(j)) if os.path.isdir(j) else []:
            J = load(os.path.join(j, x, "job.json"))
            if J:
                print(f"{x}: {J['customer']}, " + (f"due {J['due']}, " if J.get("due") else "") + count(J) + (f", sent {J['sent']}" if J.get("sent") else ""))
        return
    path, J = job(b, o.job)
    print(f"{J['name']}, {J['customer']}" + (f", due {J['due']} ({(date.fromisoformat(J['due']) - today()).days} days)" if J.get("due") else "") + f"\n{count(J)}")
    who = collections.defaultdict(list)
    for q in J["questions"]:
        if owes(q):
            who[q["who"]].append(q)
    for w, L in who.items():
        print(f"\nWAITING FOR {w}")
        for q in L:
            print(f"  #{q['n']} {short(q['q'], 160)}" + (f"\n      {q['why']}" if q.get("why") else ""))
    L = [q for q in J["questions"] if q["state"] == "check"]
    if L:
        print("\nLOOK AT")
        for q in L:
            print(f"  #{q['n']} {short(q['q'], 90)}\n      {('[' + q['pick'] + '] ') if q.get('pick') else ''}{short(q.get('answer', ''), 120)}\n      {'; '.join(q['flags'])}")
    L = [q for q in J["questions"] if q["state"] in ("draft", "check") and q.get("far")]
    if L:
        print("\nMATCHED BY MEANING, not by words. Does each source answer what they ask?")
        for q in L:
            print(f"  #{q['n']} {short(q['q'], 110)}\n      {short(q['far'], 130)}")
    for x, y, why in uneven(J):
        print(f"\nCONTRADICTION #{x} and #{y}: {why}")


def nums(s):
    out = []
    for x in s:
        for y in x.replace(",", " ").split():
            m = re.fullmatch(r"#?(\d+)(?:-(\d+))?", y)
            if not m:
                raise Bad(f"'{y}' is not a question number")
            out += range(int(m[1]), int(m[2] or m[1]) + 1)
    return out


def show(o):
    b = Book(o.dir)
    path, J = job(b, o.job)
    want = nums(o.n) if o.n else [q["n"] for q in J["questions"]]
    for q in J["questions"]:
        if q["n"] in want:
            print(f"#{q['n']} {q['state'].upper()} {q['q']}\n   {('[' + q['pick'] + '] ') if q.get('pick') else ''}{q.get('answer', '') or q.get('why', '') or q.get('had', '')}")
            if q.get("from"):
                print("   from " + "; ".join(f"{i} ({b.source(i)[1]})" for i in q["from"] if i not in b.items or not b.items[i].get("gone")) + (f". FLAG {'; '.join(q['flags'])}" if q.get("flags") else ""))


ASK = ["No.", "Question", "What we know", "Pick", "Your answer", "True until (if it expires)"]
REVIEW = ["No.", "Question", "Pick", "Answer", "Where it comes from", "Look at", "OK?", "If changed, the right answer"]


def sheet(o):
    """A small Excel file one colleague can answer or approve in, without Claude."""
    b = Book(o.dir)
    path, J = job(b, o.job)
    L = [q for q in J["questions"] if (q["state"] in ("draft", "check") if o.review else (owes(q) or "").lower() == o.who.lower())]
    if not L:
        who = sorted({q["who"] for q in J["questions"] if owes(q)})
        raise Bad("nothing is drafted for a review" if o.review else f"nothing is waiting for {o.who}. " + (f"Waiting: {', '.join(who)}" if who else "Nobody owes an answer"))
    due = f"Needed by {day(o.by_day)}. " if o.by_day else ""
    lists, rows_ = {}, []
    clean_src = lambda i: b.mask_all(b.source(i)[1], J["customer"])
    if o.review:
        for r, q in enumerate(L, 5):
            lists[r, 7] = ["Yes", "Changed", "No"]
            rows_.append([str(q["n"]), q["q"], q.get("pick", ""), q.get("answer", ""), "\n".join([clean_src(i) for i in q["from"]] + ([b.mask_all(q["far"], J["customer"])] if q.get("far") else [])), "\n".join((b.mask_all(x, J["customer"]) for x in q.get("flags", []))), "", ""])
        note = due + "Choose Yes, Changed or No in the OK column. For Changed, write the right answer next to it. Save the file and send it back."
        data = files.workbook("Review", f"{J['customer']}: answers for {o.who} to approve", note, REVIEW, rows_, [6, 42, 10, 58, 26, 30, 11, 48], (7, 8), lists)
    else:
        for r, q in enumerate(L, 5):
            if (q.get("options") or q.get("choice")) and not no_pick(q):
                lists[r, 4] = q.get("options") or q.get("hint") or ["Yes", "No", "Partial", "N/A"]
            cap = f"\n(at most {q['limit'][0]} {q['limit'][1]}s)" if q.get("limit") else ""
            rows_.append([str(q["n"]), q["q"] + cap, b.mask_all((f"We would say: {q['answer']}\nStill missing: " if q.get("answer") else "") + q.get("why", ""), J["customer"]), "", "", ""])
        note = due + "Fill in the shaded cells. Write it the way the customer should read it. If you don't know, say who would. Save the file and send it back."
        data = files.workbook("Questions", f"{J['customer']}: {many(len(L), 'question')} for {o.who}", note, ASK, rows_, [6, 52, 42, 12, 62, 16], (4, 5, 6), lists)
    out = o.out or os.path.join(path, f"{'Review' if o.review else 'Questions'} for {o.who}, {J['customer']}.xlsx".replace("/", "-"))
    put(out, data)
    print(f"Wrote {out}: {many(len(L), 'question')}" + ("" if o.review else ". It holds nothing from other customers"))


def back(o):
    """Takes in a sheet a colleague filled in."""
    b = Book(o.dir)
    path, J = job(b, o.job)
    f = files.read(o.file)
    s = next((x for x in getattr(f, "sheets", []) if x.get(4, 1) == "No."), None)
    review = bool(s) and s.get(4, 7) == "OK?"
    if not s or not (review or s.get(4, 5) == ASK[4]):
        raise Bad("this isn't a sheet made by: sheet. If they answered another way, read it and use add")
    if not s.get(1, 1).startswith(J["customer"] + ":"):
        raise Bad(f"this sheet is for another questionnaire: {s.get(1, 1)}")
    Qs = {str(q["n"]): q for q in J["questions"]}
    got, left, bad = 0, [], []
    for r in range(5, s.size()[0] + 1):
        num = s.get(r, 1)
        if not any(s.get(r, c) for c in range(1, 9)):
            continue
        q = Qs.get(num)
        if not q or not same(s.get(r, 2)).startswith(same(q["q"])):
            bad.append(f"row {r}: the number or question was changed, so it can't be matched")
            continue
        if review:
            ok, new = s.get(r, 7).lower(), s.get(r, 8)
            if q["state"] not in ("draft", "check"):
                left.append(f"#{num} is no longer a draft")
                continue
            if new and ok in ("changed", ""):
                pick, a, until = q.get("pick", ""), new, ""
            elif ok == "yes" and not new:
                if (s.get(r, 4), s.get(r, 3)) != (" ".join(q.get("answer", "").split(" ")).strip(), q.get("pick", "")):
                    bad.append(f"#{num}: the answer has changed since this sheet was made. Ask again")
                    continue
                q.update(state="approved", by=o.by, on=str(today()))
                got += 1
                continue
            else:
                if ok == "yes":
                    bad.append(f"#{num}: marked Yes, but with another answer next to it. Ask which one")
                elif ok == "no" or ok == "changed":
                    q["flags"] = [x for x in q.get("flags", []) if not x.startswith(o.by)] + [f"{o.by} says no" + (f": {new}" if new else "")]
                    q["state"] = "check"
                    left.append(f"#{num} {o.by} says no" + (f": {short(new)}" if new else ", without saying what is right"))
                else:
                    left.append(f"#{num} not looked at")
                continue
        else:
            pick, a, until = s.get(r, 4), s.get(r, 5), s.get(r, 6)
            if not owes(q):
                left.append(f"#{num} isn't waiting for an answer any more")
                continue
            if not pick and not a:
                left.append(f"#{num} still blank")
                continue
            if re.match(r"\W*(i )?(do ?n[o']?t know|not sure|no idea|unsure|ask |check with|tbd|\?+$)", a.replace("’", "'"), re.I):
                left.append(f"#{num} {o.by} doesn't know: {short(a)}")
                continue
        try:
            until = day(until) if until else ""
        except Bad:
            bad.append(f"#{num}: can't read the date '{until}'")
            continue
        d = {"n": q["n"], "from": ["new"]}
        if q.get("choice") or J["kind"] == "list":
            d["pick"] = pick
        elif pick:
            a = a or pick
        if a and (q.get("text") or J["kind"] == "list"):
            d["answer"] = a
        # checked against their own words first, so nothing is learned from an answer that can't be used
        mine = []
        words_ = {"q": q["q"], "a": a or pick, "pick": pick, "source": f"{o.by} said", "on": str(today()), "id": "new"}
        b.items["new"] = words_
        res = check(b, J, q, d, mine)
        del b.items["new"]
        if mine:
            bad += [f"#{x}" for x in mine]
            continue
        what, i, old = add_item(b, b.mask(q["q"], J["customer"]), b.mask(a or pick, J["customer"]), pick, f"{o.by} said", str(today()), by=o.by, until=until)
        for k in ("answer", "pick", "from", "flags", "far", "who", "why", "by"):
            q.pop(k, None)
        q.update({k: v for k, v in res.items() if v})
        q["from"] = [i]
        if review:
            q.update(state="approved", by=o.by, on=str(today()))
        got += 1
        if old:
            print(f"{i} CHANGED {short(old['q'], 80)}\n   was: {short(old['a'])}\n   now: {short(a or pick)}")
    save(os.path.join(path, "job.json"), J)
    print(f"{many(got, 'answer')} from {o.by} {'approved' if review else 'taken in as drafts, and kept in the library'}")
    for x in left:
        print("  " + x)
    if bad:
        print("NOT TAKEN IN:")
        for x in bad:
            print("  " + x)
    print(count(J))
    return 1 if bad else 0


def approve(o):
    b = Book(o.dir)
    path, J = job(b, o.job)
    if not o.by:
        raise Bad("say who approved: --by \"Sam Ortiz\"")
    want = nums(o.n) if o.n else None
    if want is None and not o.clean:
        raise Bad("give the numbers, or --clean for every draft with nothing to look at")
    done, no = 0, []
    for q in J["questions"]:
        if want is None and q["state"] == "draft" and not q.get("far") or want is not None and q["n"] in want and q["state"] in ("draft", "check"):
            q.update(state="approved", by=o.by, on=str(today()))
            done += 1
        elif want is not None and q["n"] in want and q["state"] != "approved":
            no.append(q["n"])
    save(os.path.join(path, "job.json"), J)
    print(f"{done} approved by {o.by}" + (f". Nothing to approve on {', '.join(map(str, no))}" if no else ""))
    far = [str(q["n"]) for q in J["questions"] if q["state"] == "draft" and q.get("far")]
    if want is None and far:
        print(f"Matched by meaning and not approved: {' '.join(far)}. Once someone has seen that each source fits, approve them by number")
    print(count(J))


def export(o):
    b = Book(o.dir)
    path, J = job(b, o.job)
    ok = {"approved"} | ({"draft", "check"} if o.draft else set())
    L = [q for q in J["questions"] if q["state"] in ok]
    left = [q["n"] for q in J["questions"] if q["state"] not in ok | {"skip", "theirs"}]
    if not L:
        raise Bad("nothing is approved yet. For a look before that, use --draft")
    for q in L:
        leak = b.leaks(q.get("answer", ""), J["customer"])
        if leak:
            raise Bad(f"#{q['n']} names another customer: {', '.join(leak)}. Nothing was written")
    uv = uneven({"questions": L})
    if J["kind"] == "list":
        out = o.out or os.path.join(path, J["name"] + ".docx")
        if out.endswith(".csv"):
            s = io.StringIO(newline="")
            w = csv.writer(s)
            w.writerow(["Number", "Section", "Question", "Pick", "Answer"])
            for q in L:
                w.writerow([q.get("id") or q["n"], q.get("section", ""), q["q"], q.get("pick", ""), q.get("answer", "")])
            put(out, s.getvalue().encode("utf-8-sig"))
        elif out.endswith(".docx"):
            parts, sec = [], None
            for q in L:
                if q.get("section") and q["section"] != sec:
                    sec = q["section"]
                    parts.append(("h", sec))
                parts.append(("q", (q["id"] + "  " if q.get("id") else "") + q["q"]))
                a = q.get("answer", "")
                parts.append(("p", f"{q['pick']}. {a}".strip() if q.get("pick") else a))
            put(out, files.document(f"{b.cfg['name']}: response to {J['customer']}", parts))
        else:
            raise Bad("write to a .docx or a .csv")
    else:
        src = os.path.join(path, J["file"])
        ext = J["file"].rpartition(".")[2]
        out = o.out or os.path.join(path, f"{J['file'][:-len(ext) - 1]}, {'draft' if o.draft else 'answered'}.{ext}")
        if os.path.abspath(out) == os.path.abspath(src):
            raise Bad("that would write over the customer's original. Give another name")
        if not out.lower().endswith("." + ext.lower()):
            raise Bad(f"their file is .{ext}, so the answer has to be too")
        f = files.read(src)
        put_in = {}
        for q in L:
            both = q.get("choice") and q.get("text")
            for k, v in (("choice", q.get("pick")), ("text", q.get("answer"))):
                if q.get(k) and v:
                    at = (q["sheet"], *q[k])
                    if at in put_in:
                        raise Bad(f"#{q['n']} shares its answer cell with an earlier question. Skip one of them")
                    put_in[at] = v
            for k, v in q.get("extra", {}).items():
                if v:
                    put_in[q["sheet"], q["row"], files.col(k)] = v
        data = f.write(put_in)
        os.makedirs(os.path.dirname(os.path.abspath(out)), exist_ok=True)
        put(out, data)
        wrong = verify(f, files.read(out), put_in)
        if wrong:
            os.remove(out)
            raise Bad(f"the file didn't come out right at {', '.join(wrong[:5])}, so it was not kept")
    if not o.draft and not left:
        J["sent"] = str(today())
        save(os.path.join(path, "job.json"), J)
    print(f"Wrote {out}\n{many(len(L), 'answer')} in it" + (", read back and matching. Everything else in their file is as it was" if J["kind"] != "list" else ""))
    if o.draft and any(q["state"] != "approved" for q in L):
        print(f"DRAFT: {sum(q['state'] != 'approved' for q in L)} not approved by anyone. Don't send this one")
    bare = [f"#{q['n']}" for q in L if q.get("choice") and q.get("text") and not q.get("pick")]
    if bare:
        print(f"WORDS BUT NO PICK: {', '.join(bare)}. If they insist on every cell, ask the user what to put")
    if left:
        print(f"LEFT BLANK: {', '.join('#' + str(n) for n in left)}")
    for x, y, why in uv:
        print(f"CONTRADICTION #{x} and #{y}: {why}")


def verify(old, new, put_in):
    """Every answer where it belongs, and nothing else moved."""
    wrong = []
    if old.kind == "word":
        want = collections.Counter(t for _, t, _ in old.paras if t and not files.PLACEHOLDER.fullmatch(t))
        t = next((x for x in old.sheets if x.name == "Text"), None)
        for (s, r, c), v in put_in.items():
            if s == "Text" and c == 3:
                was = old.paras[t.boxes[r] - 1][1]
                want[was] -= was in want
                want[files.tick(was, v) if v in files.labels(was) else v] += 1
            elif s == "Text":
                want[" ".join(files.clean(v).split())] += 1
        have = collections.Counter(" ".join(t.split()) for _, t, _ in new.paras if t)
        want = collections.Counter(" ".join(k.split()) for k in want.elements())
        wrong += [short(k, 40) for k in (want - have)]
    for s in old.sheets:
        if s.name == "Text":
            continue
        t = next((x for x in new.sheets if x.name == s.name), None)
        if not t:
            return [s.name]
        want = dict(s.cells)
        want.update({(r, c): files.tick(s.get(r, c), v) if v in files.labels(s.get(r, c)) else v for (n, r, c), v in put_in.items() if n == s.name})
        for k in set(want) | set(t.cells):
            if k in s.formulas:
                if k not in t.formulas:
                    wrong.append(f"{s.name} {letter(k[1])}{k[0]}")
                continue  # its result may follow from an answer
            x, y = (" ".join(files.clean(z.get(k, "")).split()) for z in (want, t.cells))
            if x != y and not (old.kind == "csv" and y == "'" + x):
                wrong.append(f"{s.name} {letter(k[1])}{k[0]}")
    return wrong


def keep(o):
    b = Book(o.dir)
    path, J = job(b, o.job)
    n = collections.Counter()
    for q in J["questions"]:
        if q["state"] != "approved":
            continue
        a, pick = q.get("answer", ""), q.get("pick", "")
        src = [b.items[i] for i in q["from"] if i in b.items]
        if src and src[0].get("gone") is None and same(named(src[0]["a"], J["customer"])) == same(a or src[0]["a"]) and lean(src[0].get("pick"), src[0]["a"]) == lean(pick, a):
            x = src[0]
            if same(q["q"]) not in [same(s) for s in [x["q"]] + x.get("also", [])]:
                b.write(x["id"], also=x.get("also", []) + [b.mask(q["q"], J["customer"])])
                n["another way of asking"] += 1
            if not b.stale(x) or q.get("by"):
                b.write(x["id"], on=max(x["on"], q["on"]), by=q["by"], source=f"Sent to {J['customer']}", **({"until": ""} if b.stale(x) and x.get("until") else {}))
            n["used again"] += 1
            continue
        until = min((x["until"] for x in src if x.get("until")), default="")
        what, i, old = add_item(b, b.mask(q["q"], J["customer"]), b.mask(a or pick, J["customer"]), pick, f"Sent to {J['customer']}", q["on"], by=q["by"], topic=q.get("section", ""), until=until)
        n[what] += 1
        if what == "changed":
            print(f"{i} CHANGED {short(old['q'], 80)}\n   was: {short(old['a'])}\n   now: {short(a or pick)}")
    print("Library: " + (", ".join(f"{v} {k}" for k, v in n.items()) or "nothing approved to keep"))


def forget(o):
    b = Book(o.dir)
    if not o.yes:
        raise Bad(f"this erases {o.job} and its files for good. The library keeps what it learned. Add --yes")
    d = job_dir(b, o.job)
    shutil.rmtree(d)
    print(f"Erased {os.path.basename(d)}")


def view(o):
    import page
    b = Book(o.dir)
    J = job(b, o.job)[1] if o.job else None
    out = o.out or b.p("answers.html")
    page.write(sys.modules[__name__], b, J, out)
    print(f"Wrote {out}")


def main(argv=None):
    for s in (sys.stdout, sys.stderr):
        if hasattr(s, "reconfigure"):
            s.reconfigure(encoding="utf-8", errors="replace")
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--dir", default="answers")
    p.add_argument("--version", action="version", version=VERSION)
    S = p.add_subparsers(dest="cmd", required=True)

    def cmd(name, fn, *args):
        x = S.add_parser(name)
        x.set_defaults(fn=fn)
        for a, kw in args:
            x.add_argument(*([a] if isinstance(a, str) else a), **kw)

    M = ("--map", dict(action="append", help='where things are: "Sheet:q=B,choice=C,text=D,id=A,rows=5-80"'))
    ON = ("--on", dict(required=True, help="when it was true: 2026-01-31, or 2026-01 if only the month is known"))
    BY = ("--by", dict(help="the person who says so"))
    UN = ("--until", dict(help="last day it is true"))
    LK = ("--look", dict(action="store_true", help="show what would happen, save nothing"))
    JOB = ("job", {})
    AL = ("--alias", dict(action="append", help="another name of this customer, to keep it out of other answers"))
    OV = ("--over", dict(action="store_true", help="also change what is approved or was already filled in"))
    num = lambda d: ("--n", dict(type=int, default=d, help=f"how many to show ({d})"))
    cmd("init", init, ("--name", dict(required=True)))
    cmd("config", config, ("key", dict(nargs="?")), ("value", dict(nargs="?", default="-")))
    cmd("look", look, ("file", {}), ("--sheet", {}), ("--row", dict(type=int, default=1)), num(25))
    cmd("learn", learn, ("file", {}), ("--customer", dict(required=True)), ON, M, LK, AL, num(8))
    cmd("doc", doc, ("file", {}), ("--title", {}), ON, UN)
    cmd("add", add, ("--q", dict(required=True)), ("--a", dict(required=True)), ("--pick", {}), BY, ("--source", {}), ("--on", dict(default="today")), UN)
    for w in ("retire", "restore", "fresh", "history"):
        cmd(w, edit, ("id", {}), ("--why", {}), BY, UN)
        S.choices[w].set_defaults(what=w)
    cmd("find", find, ("q", {}), num(6))
    cmd("list", list_)
    cmd("upkeep", upkeep, num(20))
    cmd("open", open_job, ("file", {}), ("--customer", dict(required=True)), ("--due", {}), ("--name", dict(help="what to call this job")), M, LK, AL, OV, ("--limit", dict(help='length limit for every answer: "300 char" or "200 word"')), num(60))
    cmd("next", next_, JOB, num(8), ("--top", dict(type=int, default=4, help="sources shown per question (4)")), ("--only", dict(type=int, nargs="+")))
    cmd("fill", fill, JOB, ("file", dict(nargs="?", default="-")), ("--same", dict(action="store_true")), OV)
    cmd("status", status, ("job", dict(nargs="?")))
    cmd("show", show, JOB, ("n", dict(nargs="*")))
    cmd("sheet", sheet, JOB, ("who", {}), ("--review", dict(action="store_true")), ("--by-day", {}), ("--out", {}))
    cmd("back", back, JOB, ("file", {}), ("--by", dict(required=True)))
    cmd("approve", approve, JOB, ("n", dict(nargs="*")), BY, ("--clean", dict(action="store_true")))
    cmd("export", export, JOB, ("--out", {}), ("--draft", dict(action="store_true")))
    cmd("keep", keep, JOB)
    cmd("forget", forget, JOB, ("--yes", dict(action="store_true")))
    cmd("view", view, ("job", dict(nargs="?")), ("--out", {}))
    o = p.parse_args(argv)
    try:
        return o.fn(o) or 0
    except Bad as e:
        print(f"Not done: {e}", file=sys.stderr)
        return 1
    except BrokenPipeError:  # the reader, such as head, had seen enough
        os.dup2(os.open(os.devnull, os.O_WRONLY), 1)
        return 0
    except FileNotFoundError as e:
        print(f"Not done: there is no {e.filename}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
