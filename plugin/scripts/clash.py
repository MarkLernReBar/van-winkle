"""Finds answers that contradict each other or a document: the same subject with another number, date or yes/no. Words and arithmetic only, so it misses some."""
import collections, math, re

APART = [("high", "low"), ("critical", "low"), ("minimum", "maximum"), ("inside", "outside"), ("internal", "external"), ("weekday", "weekend"), ("first", "second"), ("clock", "point"), ("high", "medium"), ("medium", "low"), ("critical", "high"), ("critical", "medium"), ("respons", "resolution")]
TIME = {"second": 1 / 60, "minute": 1, "hour": 60, "day": 1440, "week": 10080, "month": 43830, "quarter": 131490, "year": 525960}
U = "(second|minute|hour|day|week|month|quarter|year)"
WEEK = "monday tuesday wednesday thursday friday saturday sunday".split()
# words that say nothing about the subject, and words that mean the same when a fact is stated
EMPTY = set("around approximately about roughly over under up more less than least most within then also each every per once twice last late latest recent recently current currently standard above below higher later newer older greater full typical typically usually normally perform complet done do run provid offer use take make get give commit guarante requir need take long many much often soon quick quickly fast first second third one two three yes no not all any other monday tuesday wednesday thursday friday saturday sunday available availabl commitment".split())
GENERIC = set("customer data servic user account system platform staff".split())
MEANS = dict(keep="retention", kept="retention", hold="retention", held="retention", notifi="notify", notific="notify", told="notify", tell="notify", inform="notify", peopl="staff", employ="staff", worker="staff", uptim="uptime", performanc="perform", contract="terminate", end="terminate")
SPLIT = re.compile(r",\s+|\s+(?:and|but|while|whereas)\s+|\s+[-–—]\s+", re.I)
NUMBER = re.compile(r"\d|\b(?:monday|weekdays|business hours|around the clock|at all hours|once|twice|every|daily|weekly|quarterly|yearly|annually|two|three|four|five|six|seven|eight|nine|ten|eleven|twelve|fifteen|twenty|thirty|sixty|ninety)\b", re.I)


def root(A, w):
    w = A.stem(w)
    w = A.SAME.get(w + "e", w)
    return MEANS.get(w, w)


def ask(A, s):
    """The words of a text that name its subject."""
    out = set()
    for w in re.findall(r"\w+", A.plainly(s)):
        w = "" if w in A.STOP else root(A, w)
        if w and not w[0].isdigit() and w not in EMPTY and w not in TIME:
            out.add(w)
    return out


def names(A, s, own):
    """Proper names, which make two alike questions different ones: Ohio and Utah, Payroll and Time Tracking, SOC 1 and SOC 2."""
    out = {re.sub(r"\W", "", m).lower() for m in re.findall(r"\b[A-Z]{2,}[ -]?\d+\b(?!\.\d)", s)}
    for m in re.finditer(r"(?<![.!?:\n])(?<![.!?:] )(?<!^)\b[A-Z][a-zA-Z]\w*\b", s):
        w = m[0].lower()
        if m[0].upper() not in A.COMMON and w not in own and w not in WEEK and m[0] not in A.MONTHS:
            out.add(w)
    return out


def amounts(A, s):
    """What a clause says that is either right or wrong, as (kind, value, how it reads)."""
    s = re.sub(r"(?<=\d),(?=\d{3}\b)", "", s)
    s = re.sub(r"\b(" + "|".join(sorted(A.COUNT, key=len, reverse=True)) + r")\b", lambda m: str(A.COUNT[m[0].lower()]), s, flags=re.I)
    out = []

    def take(p, kind, value):
        nonlocal s
        for m in re.finditer(p, s, re.I):
            out.append((kind(m) if callable(kind) else kind, value(m), " ".join(m[0].split())))
        s = re.sub(p, " ", s, flags=re.I)
    s = re.sub(r"\b(?:last|past|previous|prior|next|first) (\d+ )?" + U + r"s?\b", " ", s, flags=re.I)  # a stretch of time looked back over is no claim
    take(r"\b24 ?[/x] ?7\b|\baround the clock\b|\bat all hours\b", "hours", lambda m: "always")
    take(r"\bmonday (?:to|through|until|-|–) friday\b|\bweekdays\b|\bbusiness hours\b", "hours", lambda m: "weekdays")
    take(r"\bevery (\d+) " + U + r"s?\b", "freq", lambda m: round(TIME["year"] / TIME[m[2].lower()] / int(m[1] or 1) if int(m[1]) else 0, 1))
    n = lambda w: {"once": 1, "twice": 2}.get(w.lower()) or int(re.match(r"\d+", w)[0])
    take(r"\b(once|twice|\d+ times) (?:a|an|per|each|every) (?:calendar )?" + U + r"\b", "freq", lambda m: round(n(m[1]) * TIME["year"] / TIME[m[2].lower()], 1))
    take(r"\b(?:every|each) (?:single |calendar )?" + U + r"\b", "freq", lambda m: round(TIME["year"] / TIME[m[1].lower()], 1))
    take(r"\b(daily|weekly|quarterly|yearly|annually)\b(?! (?!by|and|with|at|on|in|or|using)\w)", "freq", lambda m: round(TIME["year"] / TIME[{"dai": "day", "wee": "week", "qua": "quarter"}.get(m[1].lower()[:3], "year")], 1))
    if not re.search(r"\d", s):
        return out, s
    take(r"\b(" + "|".join(A.MONTHS) + r")\b(?: \d{1,2}(?:st|nd|rd|th)?,?)? (20\d\d)\b", "date", lambda m: (m[2], m[1].lower()))
    take(r"(?<![\w.])(\d+(?:\.\d+)?)[\s-]+(?:business |working |calendar |consecutive )?" + U + r"s?\b", "time", lambda m: float(m[1]) * TIME[m[2].lower()])
    take(r"(?<![\w.])(\d+(?:\.\d+)?)\s?(?:%|percent\b)", "%", lambda m: float(m[1]))
    take(r"[$€£]\s?(\d+(?:\.\d+)?)\s?(million|billion|m|k|bn)?\b", "$", lambda m: float(m[1]) * {"m": 1e6, "k": 1e3, "b": 1e9}.get((m[2] or " ")[0].lower(), 1))
    take(r"\b([A-Z][A-Za-z]+) ?v?(\d+\.\d+)\b", lambda m: "v " + m[1].lower(), lambda m: m[2])
    take(r"\bnet[ -](\d+)\b", "net", lambda m: int(m[1]))
    take(r"(?<![\w.])(\d+)\+? (?:(?!(?:of|or|and|to|in|on|at|per|for|by|is|are|the|as|from|with|via)\b)([a-z]+) )?([a-z]+s|people|staff)\b", lambda m: "n " + (m[2].lower() + " " if m[2] else "") + (root(A, m[3].lower()) if m[3].lower() != "people" else "people"), lambda m: int(m[1]))
    return out, s


def clauses(s):
    """The parts of a text that hold a number, each with the words before it that belong to it."""
    for line in re.split(r"(?<=[.;:!?])\s+|\n+", s):
        lead = ""
        for part in SPLIT.split(line):
            lead = (lead + " " + part).strip()
            if NUMBER.search(part):
                yield lead
                lead = ""


class Claim:
    __slots__ = ("at", "kind", "value", "shown", "clause", "whole", "names")


class Clashes:
    def __init__(self, A, b, live=None, docs=True):
        self.A, self.b = A, b
        self.own = {w.lower() for w in re.findall(r"\w+", b.cfg.get("name", ""))}
        self.things, self.claims, self.said = [], [], collections.defaultdict(set)
        self.all, self.known, self.n = None, {}, None
        for x in b.live() if live is None else live:
            self.add(x, [x["q"]] + x.get("also", []), x["a"])
        for d, m in b.docs.items():
            if docs is not True and d not in (docs or ()):
                continue
            head = m["title"]
            for n, p in enumerate(b.passages(d), 1):
                if p.startswith("#") and "\n" not in p:
                    head = p.strip("# ")
                elif p.strip():
                    self.add({"id": f"{d}:{n}", "q": m["title"], "a": p, "on": m["on"], "doc": d}, [head], p)

    def add(self, x, asks, text):
        k = len(self.things)
        mine, seen, who = [], None, None
        for part in clauses(text) if NUMBER.search(text) else ():
            got, rest = amounts(self.A, part)
            if not got:
                continue
            c = None
            for kind, value, shown in got:
                self.said[k, kind].add(value)
                if kind == "date" and not re.search(r"\b(last|latest|recent|current|currently)\b", part, re.I):
                    continue
                if c is None:
                    c = ask(self.A, rest) - self.own
                    seen = seen or [ask(self.A, q) - self.own for q in asks]
                    who = who if who is not None else set() if x.get("doc") else names(self.A, x["q"], self.own)
                    also = names(self.A, " " + part.strip()[:1].lower() + part.strip()[1:], self.own)
                e = Claim()
                e.at, e.kind, e.value, e.shown = k, kind, value, shown
                e.clause = c | (set(kind[2:].split()) if kind[:2] in ("n ", "v ") else set())
                e.whole = [e.clause | q for q in seen]
                e.names = also
                mine.append(e)
        self.things.append((x, who))
        self.claims += mine

    def fits(self, e, f):
        """Two claims about one subject that can't both be right. How they read, or nothing."""
        if e.at == f.at or e.kind != f.kind or e.value == f.value or e.kind == "time" and abs(e.value - f.value) <= .03 * max(e.value, f.value):
            return ""
        (x, n), (y, m) = self.things[e.at], self.things[f.at]
        if x.get("doc") and y.get("doc") or e.kind != "hours" and (f.value in self.said[e.at, e.kind] or e.value in self.said[f.at, e.kind]):
            return ""
        if n and m and n != m or e.names and f.names and not e.names & f.names or x.get("about", "") != y.get("about", ""):
            return ""
        if not x.get("doc") and not y.get("doc"):  # each asks about something the other never mentions
            (p, s), (q, t) = self.about(e.at), self.about(f.at)
            if len(p - t) > 1 and len(q - s) > 1:
                return ""
        s, t = self.about(e.at)[1] | e.clause, self.about(f.at)[1] | f.clause
        if any((a in s) != (a in t) and (z in s) != (z in t) and (a in s) != (z in s) for a, z in APART):
            return ""
        return f"{e.shown} against {f.shown}"

    def about(self, k):
        if k not in self.known:
            x = self.things[k][0]
            q = ask(self.A, x["q"])
            self.known[k] = q, q | ask(self.A, " ".join(x.get("also", []) + [x["a"]]))
        return self.known[k]

    def alike(self, L):
        """Pairs of claims where the smaller set of words is nearly all in the larger one. L: (claim number, words)"""
        n = collections.Counter(w for _, s in L for w in s)
        by = collections.defaultdict(list)
        for j, (_, s) in enumerate(L):
            for w in s:
                by[w].append(j)
        for j, (e, s) in enumerate(L):
            if len(s) < 2:
                continue
            need = max(2, math.ceil(.75 * len(s) - 1e-9))
            done = set()
            for w in sorted(s, key=lambda w: (n[w], w))[:len(s) - need + 1]:
                if n[w] > 300:  # a word in everything singles nothing out
                    continue
                for i in by[w]:
                    f, t = L[i]
                    if i in done or len(t) < len(s) or len(t) == len(s) and i <= j:
                        continue
                    done.add(i)
                    both = s & t
                    if len(both) >= need and both - GENERIC:
                        yield e, f, len(s)

    def numbers(self):
        C, out = self.claims, {}
        kinds = collections.defaultdict(list)
        for k, e in enumerate(C):
            kinds[e.kind].append(k)
        for kind, L in kinds.items():
            if len({C[k].value for k in L}) < 2:
                continue
            thin = {k for k in L if len(C[k].clause) < 2}
            pairs = [p[:2] for p in self.alike([(k, C[k].clause) for k in L if k not in thin])]
            if thin and kind != "hours":
                # "304 employees" says little by itself, so a short one has to meet another short one
                pairs += [(i, j) for i, j, size in self.alike([(k, w) for k in L for w in C[k].whole]) if i in thin and j in thin or (i in thin or j in thin) and (size > 2 or kind[:2] != "n ")]
                if kind[:2] == "n ":  # "How many people work here?" and "Number of employees"
                    bare = [k for k in thin if any(len(w) <= 2 for w in C[k].whole)]
                    alone = [k for k in bare if any(len(w) == 1 for w in C[k].whole)]
                    pairs += [(i, j) for i in alone for j in bare if j != i]
                elif kind == "%":
                    alone = [k for k in thin if any(len(w) == 1 for w in C[k].whole)]
                    pairs += [(i, j) for i in alone for j in alone if i < j and any(w in C[j].whole for w in C[i].whole)]
            for i, j in pairs:
                a, z = sorted((C[i], C[j]), key=lambda e: e.at)
                if (a.at, z.at) not in out:
                    why = self.fits(a, z)
                    if why:
                        out[a.at, z.at] = why
        return out

    def alike_names(self, x, y):
        return names(self.A, x["q"], self.own) == names(self.A, y["q"], self.own) and x.get("about", "") == y.get("about", "")

    def figures(self):
        if self.n is None:
            self.n = self.numbers()
            self.seen = self.tidy(self.n)
        return self.seen

    def tidy(self, out):
        T = [x for x, _ in self.things]
        return [(T[i], T[j], why) for (i, j), why in sorted(out.items()) if not settled(self.A, T[i], T[j])]

    def yes_no(self, out):
        """Nearly the same question with another answer, and a document that says the opposite."""
        A, b = self.A, self.b
        L = [(k, x, set(A.words(x["q"])), set(re.findall(r"\w+", A.plainly(x["q"])))) for k, (x, _) in enumerate(self.things) if not x.get("doc")]
        place = {x["id"]: j for j, (_, x, _, _) in enumerate(L)}
        same = {tuple(sorted(place[i] for i in p)) for s in b.asked.values() if len(s) > 1 for t in [[i for i in s if i in place]] for n, i in enumerate(t) for p in [(i, j) for j in t[n + 1:]]}
        self.twice = []
        for i, j in sorted(set(A.near([w for _, _, w, _ in L], .75)) | same):
            (k, x, _, r), (m, y, _, s) = L[i], L[j]
            if (k, m) in out or x.get("about", "") != y.get("about", ""):
                continue
            if (i, j) not in same and ((r ^ s) & A.OPPOSITE or names(A, x["q"], self.own) != names(A, y["q"], self.own)):
                continue
            why = "" if (i, j) in same and x.get("stack") and y.get("stack") and x["stack"] != y["stack"] else A.disagree(x, y)
            if why:
                out[k, m] = why
            elif A.same(x["a"]) == A.same(y["a"]) and len(A.words(x["a"])) > 3 and x.get("stack", "") == y.get("stack", ""):
                self.twice.append((x, y))
        n = collections.Counter(w for _, _, w, _ in L for w in w)
        rare = collections.defaultdict(list)
        yes = {}
        for k, x, _, r in L if b.docs else ():
            v = A.lean(x.get("pick"), x["a"])
            w = ask(A, x["q"]) - self.own
            if v in ("yes", "no") and len(w - GENERIC) >= 2 and len(w) >= 3 and not r & {"outside", "except", "unless", "only", "without"}:
                yes[k] = v, w, A.same(x["a"])
                rare[min(w, key=lambda w: (n[w], w))].append(k)
        for m, (d, _) in enumerate(self.things):
            for part in re.split(r"(?<=[.;!?])\s+|\n", d["a"]) if d.get("doc") else ():
                w = ask(A, part)
                no = bool(re.search(r"\b(not|never|no|cannot|prohibited|forbidden|neither|without)\b|n't\b", part, re.I))
                if re.search(r"\b(if|unless|except|only|when|where|may)\b", part, re.I):
                    continue
                for v in w:
                    for k in rare.get(v, ()):
                        lean, want, said = yes[k]
                        if want <= w and (lean == "no") != no and (k, m) not in out and A.same(part) not in said:  # an answer that quotes the document agrees with it
                            out[k, m] = f"one says {lean}, the document says {'no' if no else 'yes'}"

    def pairs(self):
        """[(answer, answer or passage, why)], without those a person has settled."""
        if self.all is None:
            self.figures()
            out = dict(self.n)
            self.yes_no(out)
            self.all = self.tidy(out)
            self.twice = [(x, y) for x, y in self.twice if not settled(self.A, x, y)]
        return self.all


def mark(A, x):
    return A.gist_id(x.get("pick", "") + " " + x["a"])


def settled(A, x, y):
    """A person looked at these two and said both are right. It holds for as long as neither changes."""
    return bool(x.get("fine") or y.get("fine")) and (mark(A, y) in x.get("fine", []) or mark(A, x) in y.get("fine", []))
