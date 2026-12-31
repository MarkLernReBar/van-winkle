#!/usr/bin/env python3
"""Van Winkle: your past answers, awake. Fills in RFPs and security questionnaires from what you have already said.

A folder of text files: vanwinkle.json (who you are, who knows what), library.jsonl (every answer, change by change),
sources/ (policies and documents, as text) and jobs/ (one folder per questionnaire, with the customer's own file).
Python 3.8+, standard library only. It opens no network connection."""
import argparse, collections, csv, functools, hashlib, html, io, itertools, json, math, os, re, shlex, shutil, sys, time, unicodedata
from datetime import date, timedelta

sys.dont_write_bytecode = True  # leave nothing behind in the plugin's folder
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import bid
import clash
import files
import rich
from files import Bad, letter

VERSION = "0.7.0"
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
        with open(p, encoding="utf-8-sig") as f:
            return json.load(f)
    except FileNotFoundError:
        return d
    except (ValueError, RecursionError) as e:
        raise Bad(f"{os.path.basename(p)} is damaged: {e}")


def put(p, s):
    os.makedirs(os.path.dirname(p) or ".", exist_ok=True)
    b = s if isinstance(s, bytes) else s.encode("utf-8")
    t = f"{p}.{os.getpid()}.tmp"
    try:
        with open(t, "wb") as f:
            f.write(b)
            f.flush()
            os.fsync(f.fileno())
        for wait in (.1, .3, 1, 0):  # on Windows a virus scanner or a sync program can hold a file for a moment
            try:
                os.replace(t, p)
                break
            except PermissionError:
                if not wait:
                    raise
                time.sleep(wait)
    finally:
        if os.path.exists(t):
            os.remove(t)


class Turn:
    """One change at a time in a folder, so that two people or two Claudes never save over each other."""

    def __init__(self, root):
        self.f = None
        if not os.path.isdir(root):
            return
        try:
            self.f = open(os.path.join(root, ".lock"), "a+b")
        except OSError:
            return
        until = time.time() + 45
        while not self._take():
            if time.time() > until:
                raise Bad("someone else is saving to this answers folder. Try again in a minute")
            time.sleep(.05)

    def _take(self):
        try:
            if os.name == "nt":
                import msvcrt
                self.f.seek(0)
                msvcrt.locking(self.f.fileno(), msvcrt.LK_NBLCK, 1)
            else:
                import fcntl
                fcntl.flock(self.f, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except (BlockingIOError, PermissionError):
            return False
        except (OSError, ImportError):  # some network folders can't do this
            return True
        return True

    def __enter__(self):
        return self

    def __exit__(self, *a):
        if self.f:
            self.f.close()  # which also lets the next one in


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
    return bool(re.match(r"(?:please )?(?:describe|list|explain|state|name|give|provide|specify|outline|summari[sz]e)\b", s) or re.search(r"(?:^|[.?!:;,]\s+|^(?:in|into|at|for|to|from|by|on|of|with|under|within|after|before|until|during|over|through|per|since|against|between|about) )(?:what|which|where|when|who|how|why)\b", s) and s.endswith("?"))


def heading_picks(s):
    """The choices, when a column with no dropdown names them in its heading: Yes / No / Partial, or (F/P/N)."""
    m = re.search(r"\byes\b(?:\s*(?:/|,|\||\bor\b)\s*(?:no|in[- ]part|partial(?:ly)?|partly|n/a|na|not applicable)\b)+", s, re.I)
    if m:
        return re.findall(r"yes|not applicable|n/a|\bna\b|\bno\b|in[- ]part|partially|partial|partly", m[0], re.I)
    for x in re.findall(r"\(([^()]{3,160})\)", s) + [s]:
        L = [v.split("=")[0].strip(" .:\n") for v in re.split(r"\s*(?:[/|,;\n]|\bor\b)\s*", re.sub(r"\bn/a\b", "N\0A", x, flags=re.I))]
        L = [v.replace("\0", "/") for v in L if v]
        if 2 <= len(L) <= 8 and len(set(L)) == len(L) and (all(re.fullmatch(r"[A-Z]{1,2}|N/A", v) for v in L) or sum(bool(files.CHOICE.fullmatch(v)) for v in L) > len(L) / 2 and all(len(v.split()) < 4 for v in L)):
            return L
    return []


def filename(s):
    """Without what Windows refuses in a name. A colon there would even hide the file inside another."""
    return re.sub(r'[\\/:*?"<>|\x00-\x1f]+', "-", s)


def many(n, w):
    return f"{n} {w}{'s' * (n != 1)}"


def short(s, n=110):
    s = " ".join(str(s).split())
    return s if len(s) <= n else s[:n - 1].rstrip() + "…"


def laid(s, n):
    """An answer on one line, with ⏎ where it starts a new one, so that its lists can be written again."""
    return short(re.sub(r"\n+(\s*)", lambda m: " ⏎ " + "› " * (len(m[1]) // 2), str(s).strip()), n)


# --- words ---

STOP = set("a an and any are as at be been by can could did do does for from has have how if in into is it its of on or our out please that the their them there these they this those to us was we were what when where which who will with would you your yours describe explain provide list detail confirm state indicate whether etc also all company organization organisation vendor supplier solution service services product system".split())
OPPOSITE = set("no not never without outside except unless non only external internal before after least most minimum maximum neither nor cannot dont doesnt isnt arent".split())
SAME = {}
for _g in ("mfa 2fa multifactor twofactor", "sso saml oidc okta", "pentest penetration", "dr disaster bcp continuity", "subprocessor subcontractor thirdparty supplier", "encrypt encryption cryptographic cipher scramble unreadable",
           "backup restore", "uptime availability sla", "breach incident", "soc2 soc", "delete deletion erase erasure destroy dispose disposal wipe wiping purge shred", "staff employee personnel workforce", "train training awareness",
           "price pricing cost fee", "implement implementation onboarding rollout", "vulnerability patch patching cve remediate remediation", "log logging audit", "region residency location country geography", "rbac role permission privilege authorization granular", "reference customer client", "insurance insured coverage",
           "gdpr european ccpa", "privacy dpo", "ai ml llm generative", "mobile ios android app iphone", "login logon signin password credential passcode", "nda confidentiality nondisclosure secret", "law regulation regulatory legislation", "earthquake flood storm hurricane tornado quake weather environmental", "government police subpoena warrant authority", "discipline disciplinary sanction punish", "asset inventory", "clock ntp time", "capacity scaling scalability", "credit refund compensation penalty", "api rest webhook integration endpoint", "accessibility accessible wcag vpat 508 disability",
           "support helpdesk desk ticket", "hire background screening screened prescreen", "terminate termination offboard offboarding leaver leave leaving quit resign depart departure", "export extract portability", "segregate segregation isolation isolate multitenant tenant separate separation",
           "firewall perimeter ids ips intrusion", "facility premises physical badge visitor", "laptop workstation endpoint device byod phone smartphone tablet", "malware antivirus edr virus ransomware", "retention retain",
           "own owner ownership ip", "change release deploy deployment", "code sdlc sast dast", "sue lawsuit litigation legal lawyer counsel attorney court", "revenue financial finance profitable", "size headcount fte", "escalate escalation"):
    for _w in _g.split():
        SAME[_w] = _g.split()[0]


def plainly(s):
    s = unicodedata.normalize("NFKC", rich.bare(str(s))).lower().replace("’", "").replace("'", "")
    for a, b in ((r"multi[- ]factor", "multifactor"), (r"two[- ]factor", "twofactor"), (r"single sign[- ]on", "sso"), (r"\bpen[- ]?test\w*", "pentest"), (r"sub[- ]processor", "subprocessor"), (r"third[- ]part(y|ies)", "thirdparty"), (r"\bsoc ?(\d)", r"soc \1"), (r"\bback(ed|ing)? up\b", "backup"), (r"\bmulti[- ]tenan", "multitenan"), (r"\bhelp ?desk", "helpdesk"), (r"\boff[- ]board", "offboard"), (r"\bmachine learning", "ml"), (r"\bdata protection officer", "dpo"), (r"back[- ]ups?\b", "backup"), (r"role[- ]based", "rbac")):
        s = re.sub(a, b, s)
    return s


@functools.lru_cache(100000)
def same(s):
    """Two questions are the same only when every word is, apart from numbering and punctuation."""
    s = re.sub(r"^\W*(q(uestion)?\s*)?(\d+[.):]?)+\s+", "", plainly(s))
    return " ".join(re.findall(r"\w+", s))


def gist(s):
    """A text without what doesn't change its meaning: spaces, capitals, punctuation and the look of a list."""
    return " ".join(re.findall(r"\w+|[$€£%<>≤≥=+]", plainly(s)))


def gist_id(s):
    return hashlib.sha256(gist(s).encode("utf-8", "replace")).hexdigest()[:16]


def stem(w):
    if w in SAME or w[-1:] == "s" and w[:-1] in SAME:
        return SAME.get(w) or SAME[w[:-1]]
    b = w
    for e in ("ations", "ation", "ingly", "ings", "ing", "ies", "ed", "es", "s", "ly"):
        if b.endswith(e) and len(b) - len(e) >= 4:
            b = b[:-len(e)] + ("y" if e == "ies" else "")
            break
    b = b[:-1] if b.endswith("e") and len(b) > 4 else b
    return SAME.get(b, b)


def words(s):
    return [stem(w) for w in re.findall(r"\w+", plainly(s)) if w not in STOP]


COUNT = {w: i for i, w in enumerate("zero one two three four five six seven eight nine ten eleven twelve thirteen fourteen fifteen sixteen seventeen eighteen nineteen".split()) if i > 1}
COUNT.update(zip("twenty thirty forty fifty sixty seventy eighty ninety".split(), range(20, 100, 10)))
COUNT.update({f"{t}-{w}": COUNT[t] + i for t in "twenty thirty forty fifty sixty seventy eighty ninety".split() for i, w in enumerate("one two three four five six seven eight nine".split(), 1)})
UNIT = r"(second|minute|hour|day|week|month|quarter|year)"
LONG = dict(second=1, minute=60, hour=3600, day=86400, week=604800, month=1, quarter=3, year=12)  # the last three in months
MONTHS = "January February March April June July August September October November December".split()
MON = r"(Jan(?:uary)?|Feb(?:ruary)?|Mar(?:ch)?|Apr(?:il)?|May|June?|July?|Aug(?:ust)?|Sept?(?:ember)?|Oct(?:ober)?|Nov(?:ember)?|Dec(?:ember)?)\b\.?"
DATE = re.compile(r"\b(?:(\d{4})-(\d\d)-(\d\d)|(\d{1,2})(?:st|nd|rd|th)?(?: of)? " + MON + r",? (\d{4})|" + MON + r" (\d{1,2})(?:st|nd|rd|th)?,? (\d{4})|" + MON + r",? (\d{4}))\b")
MONEY = {"US$": "USD", "C$": "CAD", "CA$": "CAD", "A$": "AUD", "NZ$": "NZD", "$": "$", "€": "EUR", "£": "GBP"}
CASH = r"(?:(?:US|CA?|A|NZ)?\$|[€£]|\b(?:USD|CAD|AUD|NZD|EUR|GBP|CHF)\b)"
COMMON = set("IT HR OK FAQ VP PDF RFP RFI NA N/A US USA UK EU ID URL TBC AM PM II III IV AND OR NOT NO YES THE ALL SAAS SLA KPI SMS".split())
PLAIN = set("CEO CTO CFO CISO COO CIO RTO RPO MFA SSO BYOK SIEM DPO NDA DPA BAA BCP DR API VPN CI CD QA PII PHI SOP SME ISMS BYOD DDOS".split())  # what a thing is called, not a claim about it


def dated(m):
    """What a match of DATE says, as 2027-06-30 or 2027-06."""
    mon = next((x for x in (m[5], m[7], m[10]) if x), "")
    k = f"{'jan feb mar apr may jun jul aug sep oct nov dec'.split().index(mon[:3].lower()) + 1:02}" if mon else m[2]
    d = m[3] or m[4] or m[8]
    return f"{m[1] or m[6] or m[9] or m[11]}-{k}" + (f"-{int(d):02}" if d else "")


def canon(s):
    """The same text with numbers, spans and dates written one way."""
    s = re.sub("[\u2010-\u2015]", "-", unicodedata.normalize("NFKC", rich.bare(str(s))))
    s = re.sub(r"(?m)^\s*(\(?\d{1,2}[.)]|[-•*])\s+", "", s)
    s = re.sub(r"(?<=\d),(?=\d{3}\b)", "", s)
    s = DATE.sub(lambda m: f" @{dated(m)} ", s)
    s = re.sub(r"\b(" + "|".join(sorted(COUNT, key=len, reverse=True)).replace("-", "[- ]") + r")\b", lambda m: str(COUNT[m[0].lower().replace(" ", "-")]), s, flags=re.I)
    s = re.sub(r"\b(?:one(?= " + UNIT + r"\b)|a(?= hundred\b| thousand\b))", "1", s, flags=re.I)
    s = re.sub(r"\b(?<!well )(within|after|in|under) an? " + UNIT + r"\b", r"\1 1 \2", s, flags=re.I)
    s = re.sub(r"\b(per|each|every) (?:calendar|full|single|whole) " + UNIT, r"\1 \2", s, flags=re.I)
    s = re.sub(r"\ba fortnight\b", "2 weeks", s, flags=re.I)
    s = re.sub(r"\b(?:a )?couple of\b", "2", s, flags=re.I)
    s = re.sub(r"\b(?:(\d+)|a) dozen\b", lambda m: str(12 * int(m[1] or 1)), s, flags=re.I)
    for a, b in (("US|American", "USD"), ("Canadian", "CAD"), ("Australian", "AUD")):
        s = re.sub(r"\b(?:" + a + r") dollars\b", b, s)
    big = lambda k: {"h": 100, "t": 1000, "k": 1000, "m": 10 ** 6, "b": 10 ** 9}[k[0].lower()]
    s = re.sub(r"\b(\d+(?:\.\d+)?)[ -]?(hundred|thousand|million|billion|bn)\b", lambda m: f"{float(m[1]) * big(m[2]):.12g}" if big(m[2]) * float(m[1]) < 1e12 else m[0], s, flags=re.I)
    s = re.sub("(" + CASH + r" ?)(\d+(?:\.\d+)?) ?(k|m|mm|b)\b", lambda m: f"{m[1]}{float(m[2]) * big(m[3]):.12g}", s, flags=re.I)
    s = re.sub(r"\b24 ?[/x] ?7\b|\b24 hours a day,? (?:and )?7 days a week\b|\b(?:a?round[- ]the[- ]clock)\b", "24x7", s, flags=re.I)
    s = re.sub(r"\b(\d{1,2})(?::(\d\d))? ?([ap])\.?m\b\.?", lambda m: f"{int(m[1]) % 12 + 12 * (m[3] in 'pP')}:{m[2] or '00'}", s, flags=re.I)
    s = re.sub(r"\b0(\d:\d\d)\b", r"\1", s)
    s = re.sub(r"\b(\d+) ?(h|hrs?|mins?|secs?|yrs?|mths?)\b", lambda m: f"{m[1]} " + {"h": "hour", "m": "minute", "s": "second", "y": "year"}.get(m[2][0].lower() if m[2].lower()[:2] != "mt" else "", "month"), s, flags=re.I)
    s = re.sub(r"\bISO/IEC\b", "ISO", s)
    s = re.sub(r"\b([A-Z]{2,})(?=\d)", r"\1 ", s)
    s = re.sub(r"\b(Type|Tier|Level|Class|Phase|Stage) (I{1,3}|IV|V|[1-5])\b", lambda m: f"{m[1]}_{dict(I=1, II=2, III=3, IV=4, V=5).get(m[2], m[2])}", s, flags=re.I)
    for a, b in ((r"semi-?annual(?:ly)?|half-yearly|(?:twice|2 times) (?:a|per|each|every) year", "every 6 months"), (r"bi-?ennial(?:ly)?|every (?:other|second) year", "every 2 years"),
                 (r"(?:4 times|four times) (?:a|per) year", "every quarter"), (r"every other week", "every 2 weeks"), (r"every hour|hourly", "every 1 hour"), (r"nightly|every night", "every 1 day")):
        s = re.sub(r"\b(?:" + a + r")\b", b, s, flags=re.I)
    return s


def facts(s):
    """The things in a text that are either right or wrong: numbers, spans of time, dates, standards and named technology."""
    out, t = {}, canon(s)

    def take(how, name):  # each thing is read once
        nonlocal t
        t = re.sub(how, lambda m: out.update({name(m): m[0].strip()}) or " ; ", t, flags=re.I)
    take(r"@[\d-]+", lambda m: m[0])
    take(r"\b24x7\b", lambda m: "24x7")
    take(r"\b\d{1,2}:\d\d\b", lambda m: m[0])
    take(r"\b[a-z]+_\d\b", lambda m: m[0].lower().replace("_", " #"))
    out = {k: v.replace("_", " ") for k, v in out.items()}
    for m in re.finditer(CASH + r"(?= ?\d)|(?<=\d )(?:USD|CAD|AUD|NZD|EUR|GBP|CHF|dollars|euros|pounds)\b", t):
        out["in " + {"dollars": "$", "euros": "EUR", "pounds": "GBP"}.get(m[0], MONEY.get(m[0], m[0]))] = m[0]
    every = lambda m: f"every {int(m[1] or 1)} {m[2].lower()}".replace("every 1 ", "every ")
    take(r"\bevery (?:(\d+)[- ])?" + UNIT + r"s?\b", every)
    for m in re.finditer(r"(?<![\w.])[$€£]?(\d+(?:\.\d+)*)(?=(\s*%|[-\s]+(?:(?:business|working|calendar|consecutive) )?" + UNIT + r")?)", t, re.I):
        n = re.sub(r"^(\d+\.\d*?)0+$", r"\1", m[1]).rstrip(".")
        u = (m[2] or "").strip(" -").lower().split(" ")[-1].split("-")[-1]
        out[n + (" " + u if u else "")] = m[0].strip() + (m[2] or "")
    t = re.sub(CASH, " ", t)
    for m in re.finditer(r"\b[A-Za-z]*\d+(?:[.x]\d+)*[A-Za-z]*\b|\b[A-Z][A-Z&/]+[A-Z]\b|\b[A-Z]{2,}s?\b|\b[a-z]*[A-Z][a-z]+[A-Z]\w*\b", t):
        w = m[0]
        if re.sub("(?<=[A-Z]{2})s$", "", w).upper() in COMMON or re.fullmatch(r"\d+(\.\d+)*", w):
            continue
        for x in re.findall(r"\d+|[A-Za-z]+", w) if re.fullmatch(r"\d+x\d+", w) else [w]:
            out[re.sub(r"(?<=[a-z]{2})s$", "", x.lower()) if not x.isdigit() else x] = w
    for m in re.finditer(r"\b(?:(?:each|per|once an?|[a-z]+s an?) (?:single )?" + UNIT + r"(?!s)|(dai|week|month|quarter|year|annual)(?:ly)?\b(?! \d))", t, re.I):
        w = (m[1] or m[2]).lower()
        if m[1] or re.fullmatch(r"(daily|weekly|monthly|quarterly|yearly|annual|annually)", m[0], re.I):
            out["every " + {"dai": "day", "annual": "year"}.get(w, w)] = m[0]
    for m in re.finditer(r"\b(" + "|".join(MONTHS) + r"|May(?= \d))\b", t):
        out[m[0].lower()] = m[0]
    return out


def length(k):
    """A span or a frequency in one measure, so that 5 weeks is 35 days and annually is every 12 months."""
    m = re.fullmatch(r"(every )?(?:([\d.]+) )?" + UNIT, k)
    try:
        return ((m[1] or "") + ("months" if m[3] in ("month", "quarter", "year") else "seconds"), round(float(m[2] or 1) * LONG[m[3]], 3)) if m else k
    except ValueError:
        return k


def real_day(s):
    try:
        return date.fromisoformat(s)
    except ValueError:
        return None


def spans(have):
    """What these facts prove, however it is written."""
    out = set(have) | {length(k) for k in have}
    for k in have:
        if re.match(r"every \d", k):
            out |= {k[6:], length(k[6:])}
        elif k[0] == "@":  # a whole date also proves its month and its year
            out |= {k[:8], k[1:5], str(int(k[9:] or 0)), MONTHS[int(k[6:8]) - 1 - (int(k[6:8]) > 5)].lower() if k[6:8] != "05" else "may"}
        elif re.fullmatch(r"\d+:\d\d", k):
            out |= {str(int(k.split(":")[0]) % 12 or 12), k.split(":")[0]}
    D = sorted(x for k in have if k[0] == "@" and len(k) == 11 for x in [real_day(k[1:])] if x)
    out |= {("months", round((y - x).days / 30.44, 0)) for x, y in itertools.combinations(D, 2)}  # from July 1 to June 30: twelve months
    for how, n in [x for x in out if isinstance(x, tuple)]:  # a month is 30 days, for as long as the difference doesn't matter
        if how.endswith("months") and n <= 3:
            out.add((how.replace("months", "seconds"), n * 30 * 86400.0))
        elif how.endswith("seconds") and n in (30 * 86400, 60 * 86400, 90 * 86400):
            out.add((how.replace("seconds", "months"), n / 86400 / 30))
    return out


def initials(s):
    """AWS for Amazon Web Services: what the words of a text can be shortened to."""
    L = [w[0].lower() for w in re.findall(r"[A-Za-z][\w']*|[.;:!?]", str(s)) for w in [w if w[0].isalpha() else "."]]
    return ({"gcp"} if "Google Cloud" in str(s) else set()) | {x for n in (2, 3, 4, 5) for i in range(len(L) - n + 1) for x in ["".join(L[i:i + n])] if "." not in x}


def unproven(answer, sources):
    have = {}
    for s in sources:
        have.update(facts(s))
    ok = spans(have)
    nums = {k.split(" ")[0] for k in ok if isinstance(k, str)}
    short_for = {x for s in sources for x in initials(s)}
    out = []
    for k, shown in facts(answer).items():
        n, _, u = k.partition(" ")
        if k in ok or length(k) in ok or re.match(r"every \d", k) and length(k[6:]) in ok:
            continue
        if k.startswith("in "):  # $ may be any dollar, USD has to be US dollars
            if k == "in $" and any(re.fullmatch("in ..D", x) for x in have) or k == "in USD" and "in $" in have or not any(x.startswith("in ") for x in have) and n in nums:
                continue
        elif n != "every" and not u.startswith("#") and (u and n in nums and not any(x.startswith(n + " ") for x in have) or not u and n in nums):
            continue
        elif k[0] == "@" and len(k) > 8 and k[1:5] in nums and any(re.search(r"\b" + MON + r" 0?" + str(int(k[9:])) + r"\b|\b0?" + str(int(k[9:])) + r"(?:st|nd|rd|th)?(?: of)? " + MON, re.sub(DATE, " ", s)) for s in map(str, sources)) and (k[6:8] == "05" or MONTHS[int(k[6:8]) - 1 - (int(k[6:8]) > 5)].lower() in ok):
            continue  # June 28 to 30, 2027
        elif re.fullmatch("[a-z]{2,5}", k) and shown.isupper() and k in short_for:
            continue
        out.append(shown if n == "every" else " ".join(re.sub("^@", "", shown).split()))
    return out


# --- what is likely wrong, for a person to look at ---

COUNTRIES = {"US": ("USA|United States|America", "Ohio Oregon Virginia Iowa Texas California Carolina Dallas Chicago Seattle Boston Phoenix Atlanta Denver"), "UK": ("United Kingdom|Great Britain|England", "London Manchester Cardiff Birmingham Leeds Bristol Edinburgh Glasgow Slough"),
          "Canada": ("", "Montreal Toronto Calgary Vancouver Ottawa Quebec"), "Germany": ("", "Frankfurt Berlin Munich Hamburg"), "Ireland": ("", "Dublin"), "France": ("", "Paris Marseille"), "the Netherlands": ("Netherlands", "Amsterdam"),
          "Sweden": ("", "Stockholm"), "Spain": ("", "Madrid Barcelona"), "Italy": ("", "Milan"), "Belgium": ("", "Brussels"), "Poland": ("", "Warsaw Krakow"), "Finland": ("", "Helsinki Hamina"), "Portugal": ("", "Lisbon Porto"), "Denmark": ("", "Copenhagen"), "Austria": ("", "Vienna"),
          "Switzerland": ("", "Zurich Geneva"), "Norway": ("", "Oslo"), "Australia": ("", "Sydney Melbourne"), "Japan": ("", "Tokyo Osaka"), "India": ("", "Mumbai Hyderabad Bangalore Chennai Pune"), "Singapore": ("", ""), "Brazil": ("", "Paulo"), "Israel": ("", "Aviv"), "China": ("", "Beijing Shanghai"), "Mexico": ("", ""), "Philippines": ("", "Manila"), "Ukraine": ("", "Kyiv")}
UNION = "Germany,Ireland,France,the Netherlands,Sweden,Spain,Italy,Belgium,Poland,Finland,Portugal,Denmark,Austria".split(",")
TITLES = set("chief officer security information technology head director manager lead president vice senior team department policy plan program standard agreement service services customer customers data product products english internet web cloud monday tuesday wednesday thursday friday saturday sunday may board general central european company enterprise section appendix canadian american australian european yes no the our we it a an".split()) | {x.lower() for x in MONTHS}
NOT = r"\b(?:not?|none|never|nor|neither|without|cannot|rather than|instead of|\w+n['’]t|un(?:able|available))\b"
LIMITS = re.compile(NOT.replace("|without", "") + r"|\b(?:only|except|excluding|apart from|unless|most(?! recent|\w)|mostly|partial\w*|partly|some|optional|on request|planned|roadmap|yet|not yet|limited to(?! \W?\d))\b", re.I)


def lands(s):
    """Countries a text names, or whose cities it names."""
    got = {k for k, (also, towns) in COUNTRIES.items() if re.search(r"\b(?:" + "|".join(filter(None, [k.replace("the ", ""), also, towns.replace(" ", "|")])) + r")\b", s)}
    return got | ({"the EU"} if got & set(UNION) or re.search(r"\b(?:EU|EEA|European Union)\b", s) else set())


def sentences(s):
    return [x.strip() for x in re.split(r"(?<=[.!?])\s+(?=[\"'(A-Z0-9])|\n+", rich.bare(str(s))) if x.strip()]


def strangers(a, known):
    """Names of people, companies, clouds and places in a that known doesn't have. known holds the source, the question and our own names."""
    low, stems = set(re.findall(r"\w+", known.lower())), set(words(known))
    caps = {x.lower() for x in re.findall(r"\b[A-Z]{2,6}\b", known)}
    out = []
    for l in sentences(a):
        l = re.sub(r"^\W*(?:(?:yes|no)\b\W*)?", "", l, flags=re.I)
        L = re.findall(r"(?<![\w@.])[A-Z][a-zà-ÿ]{2,}(?:[ -][A-Z][a-zà-ÿ]{1,})*(?![A-Za-z])", l)
        if len(L) == 1 and len(L[0].split()) > 3 and len(L[0]) > .8 * len(l):
            continue  # a heading
        at = 0
        for run in L:
            i, at = l.index(run, at), l.index(run, at) + len(run)
            W = re.split("[ -]", run)
            if "".join(w[0] for w in W).lower() in caps:
                continue
            if i == 0 and (len(W) == 1 or W[0].lower() in STOP):
                W = W[1:]
            W = [w for w in W if w.lower() not in low and re.sub("(?<=day)s$", "", w.lower()) not in TITLES and w.lower() not in STOP and stem(w.lower()) not in stems]
            if W:
                out.append(" ".join(W))
    return list(dict.fromkeys(out))


BOUND = r"(?:(?P<min>at least|minimum(?: of)?|not? (?:less|fewer) than|more than|over)|(?P<max>at most|up to|within|not? more than|maximum(?: of)?|less than|fewer than|under)|(?P<exact>exactly|precisely)) (?:\w+ )?\W?"
AFTER = r"(?:\W? ?(?:\w+ )?(?:(?P<min2>or (?:higher|more|above|later|newer|longer)|minimum|at least)|(?P<max2>or (?:less|fewer|lower)|at most|maximum)|(?P<exact2>only|exactly)))?"


def bounds(s):
    """Which numbers are a least, a most or exact."""
    out = collections.defaultdict(set)
    for m in re.finditer("(?:" + BOUND + r")?(?<![\w.])(\d+(?:\.\d+)*)" + AFTER, canon(s), re.I):
        for k, v in m.groupdict().items():
            if v:
                out[m[4]].add(k.strip("2"))
    return out


def doubts(a, texts, q, ours):
    """What reads as if it says more than the source, in words a person can act on."""
    out, t = [], "\n".join(texts)
    no = lean("", a) == "no"
    odd = [] if no else sorted(lands(a) - lands(t + "\n" + ours))
    odd = [x for x in odd if not any(re.search(NOT + r"[^.;]*\b" + x.replace("the ", ""), l, re.I) for l in sentences(a))]
    country = lambda x: x in COUNTRIES or f"the {x}" in COUNTRIES or any(x in v.split("|") for v, _ in COUNTRIES.values())
    odd = [x for x in strangers(a, "\n".join([t, q, ours])) if not country(x)] + odd
    if odd:
        out.append(f"names {', '.join(odd[:4])}, which the source doesn't")
    kind = lambda s: {(m[1], m[3].lower()): m[2].lower() for m in re.finditer(r"\b(\d+)[- ](?:(business|working|calendar) )" + UNIT, canon(s), re.I)}
    mine, theirs, f, g = kind(a), kind(t), facts(a), facts(t)
    for n, u in sorted(set(mine) | set(theirs)):
        x, y = ({"working": "business", "calendar": ""}.get(z, z) for z in (mine.get((n, u), ""), theirs.get((n, u), "")))
        if x != y and f"{n} {u}" in f and f"{n} {u}" in g:
            out.append(f"says {n} {mine.get((n, u), '')} {u}s where the source says {n} {theirs.get((n, u), '')} {u}s".replace("  ", " "))
    m, s = bounds(a), bounds(t)
    for n in m:
        if s.get(n) and not m[n] & s[n]:
            say = dict(min="at least", max="at most", exact="exactly")
            out.append(f"says {say[min(m[n])]} {n} where the source says {say[min(s[n])]} {n}")
    return out + crossed(a, t) + dropped(a, texts)


def clauses(s):
    """The parts of a text that each say one thing. "Except ..." stays with what it limits."""
    out = []
    for l in sentences(s):
        for c in re.split(r"[,;]\s+(?!(?:except|unless|excluding|apart from|but not|and not|not |only )\b)|\s+(?:and|but|while|whereas)\s+(?!not\b)", l):
            if c.strip():
                out.append(c.strip())
    return out


def marks(s):
    return set(words(s)) - {"yes", "no", "not", "only"} | {k for k in facts(s) if "#" in k}


def limited(a, texts):
    """[(sentence of a, part of the source with a limit)] where a speaks of what only that part is about."""
    L = [(marks(x), x) for t in texts for x in clauses(t)]
    n = collections.Counter(w for v, _ in L for w in v)
    but = lambda x: set(words(" ".join(re.findall(r"\b(?:except|unless|excluding|apart from)\b(.*)", x, re.I))))
    return [(l, x) for l in sentences(a) for w in [marks(l)] for v, x in L if LIMITS.search(x) and not but(x) & set(words(a)) and (any(n[y] == 1 for y in w & v) or len(w & v) >= max(3, .7 * len(w)))]


def dropped(a, texts):
    """A sentence taken from the source without its "not", "most" or "only", or with an "all" of its own."""
    if LIMITS.search(a):
        return []
    for _, x in limited(a, texts):
        return [f"leaves out a limit in the source: \"{short(x, 120)}\""]
    for m in re.finditer(r"\b(?:all|every|any) (?:of )?(?:our |the )?(?!" + UNIT.replace("(", "(?:") + r")([a-z]{3,})\b", a, re.I):
        w = set(words(m[1]))
        L = [x for t in texts for x in sentences(t) if w and w <= set(words(x))]
        if L and not any(re.search(r"\b(?:all|every|each|any|everyone|no)\b", x, re.I) for x in L):
            return [f"says {m[0].lower()}, which the source doesn't say of all"]
    return []


def crossed(a, t):
    """A number that stands next to what another number belongs to in the source: 142 engineers, when 38 of the 142 are."""
    def beside(s, wide=False):
        out = collections.defaultdict(list)
        for l in sentences(canon(s)):
            for c in re.split(r"[,;:]| and | but |, of whom ", l):
                N = re.findall(r"(?<![\w.@-])(\d+(?:\.\d+)*)(?:[- ](?:business |working )?" + UNIT + r")?", c, re.I)
                if len(N) == 1:
                    short_for = {x for x in initials(c) if wide and len(x) > 2}
                    out[N[0][0]].append((N[0][1].lower(), short_for | set(w for w in words(re.sub(r"[\d.]+", " ", c)) if not re.fullmatch(UNIT + "s?", w))))
        return out
    A_, T = beside(a), beside(t, True)
    for n, L in A_.items():
        for u, w in L:
            if n in T and w and not any(w & v for _, v in T[n]):
                for k, M in T.items():
                    if k != n and k not in A_ or k != n and any(not x or x & y for _, x in A_[k] for _, y in T[n]):
                        if any(u == v and w & x and w <= x for v, x in M):
                            return [f"puts {n} where the source has {k}"]
    return []


def passed(s):
    """A "valid until" in a text that is over."""
    for m in DATE.finditer(str(s)):
        d = dated(m)
        if re.search(r"(?:\buntil|\btill|\bexpires?(?: on| in)?|\bexpir(?:y|ation)(?: date)?(?: is| of|:)?|\b(?:valid|runs|good|effective|current)[^.;]{0,40} (?:to|through|thru)|\bends?(?: on| in)?)\s*$", str(s)[:m.start()], re.I) and d < str(today())[:len(d)]:
            return " ".join(m[0].split())
    return ""


def theirs_only(x):
    """The sentence of an answer that was true for the one customer it was written for: their price, their start date, their contract."""
    if re.search(r"\b(?:our|my) (?:\w+ ){0,2}(?:account (?:manager|executive|team|rep\w*)|success manager|project (?:manager|team|lead)|point of contact|contact)\b|\bassigned to (?:us|our)\b", x["q"], re.I):
        return x["a"]
    for l in sentences(x["a"]):
        t = re.sub(r"\b[A-Z]{2,}[- /]*\d[\d.:]*|\b24x7\b|\d+(?:\.\d+)? ?(?:%|percent\b|(?:- ?)?(?:(?:business|working|calendar) )?" + UNIT + r"s?\b)", " ", canon(l))
        if "{customer}" in t and (re.search(r"\d\d|[$€£]", t) or re.search(r"\b(?:since|references?|similar (?:customers|clients)|agreed|under contract|contracted|discount\w*|fees?|pric\w+|pays?|paid|seats?|renew\w*|signed|account manager|statement of work|SOW|MSA)\b", t, re.I)):
            return l
        if re.search(r"\b(?:as|we|was|were|been) (?:already )?(?:agreed|discussed|negotiated)\b|\byour (?:counsel|lawyers?|attorneys?|account manager|current contract|existing contract|renewal|discount|purchase order)\b", t, re.I):
            return l
    return ""


FOLLOW = re.compile(r"\W*(?:(?:and )?if (?:yes|no|so|not|any|applicable|other|partial(?:ly)?|the answer|you answered|answered|checked|selected)\b|(?:please )?(?:elaborate|specify)\W*$)", re.I)


def follows(q):
    """"If yes, please describe" means nothing without the question before it."""
    return bool(FOLLOW.match(q)) or not re.search(r"\b(?:company|organi[sz]ation|services?|vendor|supplier|who|what)\b", q, re.I) and not words(re.sub(r"\b(?:above|below|details?|comments?|additional|further|more|information|why|how|answer|response|elaborate|specify|same|attach|here)\b", "", q, flags=re.I))


def parents(L):
    """For a list of (heading, question): the question each follow-up belongs to, or nothing."""
    out, head, last = [], None, ""
    for h, q in L:
        if follows(q):
            out.append(last if h == head else "")
        else:
            out.append("")
            head, last = h, q
    return out


def whole(q):
    """A question of a questionnaire as the library knows it: a follow-up together with its parent."""
    return f"{q['after']} {q['q']}" if q.get("after") else q["q"]


def lean(pick, text=""):
    s = (pick or "").strip().lower() or re.split(r"[\s,.;:]", (text or "").strip().lower(), maxsplit=1)[0]
    if re.match(r"(not applicable|n/?a\b)", s):
        return "na"
    if re.match(r"(no\b|not\b|non|false|does not|doesn|cannot|unable)", s):
        return "no"
    if re.match(r"(yes|y$|true|compl|fully|full\b|meets|in place|supported|standard)", s):
        return "yes"
    return ""


@functools.lru_cache(4096)
def fold(s):
    """A text without accents, hidden characters and curly quotes, and where each character of it came from."""
    out, at = [], []
    for i, c in enumerate(str(s)):
        if unicodedata.category(c) == "Cf":
            continue
        for d in unicodedata.normalize("NFKD", {"ß": "ss", "ø": "o", "Ø": "O", "ł": "l", "Ł": "L", "æ": "ae", "Æ": "Ae"}.get(c, c)):
            if not unicodedata.combining(d):
                out.append("'" if d in "‘’ʼ`´′" else "-" if unicodedata.category(d) == "Pd" else d)
                at.append(i)
    return "".join(out), at


# customers whose name is also a word: those only count where they are written as a name
ORDINARY = set("access acorn alliance allied anchor apex apple arch aspire atlas balance beacon block bolt box bridge bright brink brave canvas capital chase chime circle clear cloud compass concord core cornerstone crown delta discover dish echo edge element elevate ember envoy equity express fidelity first focus forge foundation frontier fusion gap gateway general global gold guardian harbor harvest harmony haven horizon icon ideal impact insight integrity intuitive island journey keystone kind latitude legacy level liberty light link live lumen match matter medallion merit method metro mint momentum monday mosaic mutual national noble notion nova oak oasis open optimum oracle orange orbit orchard origin outreach pace paragon patriot pilot pinnacle pioneer planet premier prime principal progress progressive prudential pulse quest radius ramp range reach relay reliant river root sage scale sentinel shell shift signal sky slack slate snap solid spark spectrum spring sprint sprout square staples star state stellar sterling strategy stride stripe summit sun surge swift target titan toast traction transit trinity triumph trust twin union unity unison universal value vanguard vantage venture verge victory village vision visa vista vital wave way wise zoom".split())


@functools.lru_cache(4096)
def written(name):
    """How a customer's name is looked for: (how it starts, pattern, folded name, is it one word, is it short)."""
    name = unicodedata.normalize("NFC", name).strip()
    n, _ = fold(name)
    if not re.search(r"\w", n):
        return None
    one, tight = not re.search(r"[\s&_-]", n), len(n) <= 5
    plain = lambda w: "".join({"ä": "ae?", "ö": "oe?", "ü": "ue?"}.get(c.lower(), re.escape(fold(c)[0])) for c in w)
    if one and tight and n.isupper():
        how = r"[. ]?".join(map(re.escape, n)) + r"(?:\.(?=\s\w))?" if len(n) > 2 else re.escape(n)  # N.G.B.
    else:
        parts = re.findall(r"&|[^\s&_-]+", re.sub(r"[^\w&'’\s-]", " ", name) if len(re.sub(r"\W", "", n)) > 1 else name)
        how = r"[\W_]{0,3}".join(r"(?:and|&)?" if w == "&" else "'?".join(plain(x) for x in re.split("['’]", w)) for w in parts)
    many_ = r"(?:s(?=\W|$))?" if one and not tight and n[-1] not in "sS" else ""
    start = re.match(r"[^\W_äöüÄÖÜ]{0,3}", name)[0]
    return fold(start)[0].lower()[:1 if one and tight else 3], re.compile(r"(?<![^\W_])" + how + many_ + r"(?![^\W_])", re.I), n, one, tight


def spot(text, name):
    """Every place where a customer's name stands in a text, as (start, end, sure). Not sure: it may be the ordinary word."""
    text, how = str(text), written(str(name))
    t, at = fold(text)
    if not how or how[0] not in t.lower():
        return []
    _, how, n, one, tight = how
    out = []
    for m in how.finditer(t):
        w, before, after = m[0], t[:m.start()], t[m.end():]
        web = bool(re.search(r"[@/.]$", before) and re.match(r"[\w-]*\.[a-z]{2,}", after) or re.match(r"\.(?:com|org|net|io|co|example|gov|edu)\b", after))
        word = one and n.lower() in ORDINARY
        if not one:
            sure = web or bool(re.search("[A-Z]", w)) or not re.search(r"\s", w) or n.islower()
        elif w == n and n.isupper() or web and not tight or n.islower():
            sure = True
        elif not w[0].isupper() or tight and w[1:] != n[1:] and not re.search(r"\W", w):
            if tight or word:
                continue
            sure = False
        elif w[0].isupper() and word:  # "Target uses us", but "Target recovery time" and "Recovery Target: 4 hours"
            opens = not before.strip() or re.search(r"[.!?:;\n•|-]\s*$", before)
            sure = bool(re.match(r"'s\b|,? (?:has|have|had|uses?|used|pays?|requires?|asked|will|can|signed|joined|chose|wants?|Inc|Corp|Ltd|LLC|GmbH)\b", after)) or not opens and not re.search(r"\b[A-Z][a-z]{3,} $", before)
        else:
            sure = True
        i, j = at[m.start()], at[m.end() - 1] + 1
        while j < len(text) and (unicodedata.combining(text[j]) or unicodedata.category(text[j]) == "Cf"):
            j += 1
        out.append((i, j, sure))
    return out


AI = re.compile(r"\W*(?:an? |the |my )?(?:claude(?:[ -](?:code|ai|opus|sonnet|haiku|desktop|cowork)[\w .-]*)?|chat ?gpt[\w .-]*|gpt[\w .-]*|copilot|gemini|openai|anthropic|van ?winkle|(?:ai|llm|language model|virtual)?[ -]?(?:ai|assistant|agent|bot|chatbot|model|script|system|automation|automatic(?:ally)?|computer|plugin|user|me|myself|human|person|someone))\W*", re.I)


def signed(b, name):
    """The person who says so. An answer is vouched for by somebody who can be asked about it."""
    name = " ".join(str(name or "").split())
    known = {p["name"].lower() for p in b.cfg.get("people", [])}
    if not re.search(r"\w", name) or AI.fullmatch(name) and name.lower() not in known:
        raise Bad(f"--by has to be the person who said so, {repr(name) + ' is not one' if name else 'by name'}. Ask the user who it was")
    if known and not any(name.lower() == k or name.lower() in k.split() for k in known):
        print(f"NOTE: {name} isn't among the people in the settings. Make sure this is who said so, then add them there")
    return name


def limit(q):
    m = re.search(r"(?:max(?:imum)?(?: of)?|up to|no more than|limit(?:ed)?(?: to)?|not (?:to )?exceed|within|under)[\s:]*(\d[\d,]*)\s*(word|char)", q, re.I) or re.search(r"(\d[\d,]*)\s*[- ]?(word|char)\w*\s*(?:max|limit|or (?:less|fewer))", q, re.I)
    return [int(m[1].replace(",", "")), m[2].lower()] if m else None


def near(L, least):
    """Pairs of word sets that share at least this much (Jaccard), without comparing every pair."""
    n = collections.Counter(w for s in L for w in s)
    by, out = collections.defaultdict(list), []
    for k, s in enumerate(L):
        rare = sorted(s, key=lambda w: (n[w], w))[:len(s) - math.ceil(least * len(s) - 1e-9) + 1]  # two sets this alike have to share one of these
        for j in sorted({j for w in rare for j in by[w]}):
            if len(s & L[j]) / len(s | L[j]) >= least:
                out.append((j, k))
        for w in rare:
            by[w].append(k)
    return sorted(out)


# --- the book ---

SETTINGS = {"name": str, "people": list, "review_months": int, "customers": dict, "may_name": list, "never": list, "voice": str}


def settings(c):
    """Says what is wrong with the settings, before they can do any harm."""
    if not isinstance(c, dict):
        raise Bad("vanwinkle.json is damaged: it has to hold settings between { and }")
    for k, t in SETTINGS.items():
        if k in c and (not isinstance(c[k], t) or isinstance(c[k], bool)):
            raise Bad(f"{k} has to be {dict(str='text', list='a list, as JSON', int='a whole number', dict='names with a list each, as JSON')[t.__name__]}")
    c.setdefault("name", "")
    if not 1 <= c.get("review_months", 12) <= 120:
        raise Bad("review_months has to be from 1 to 120")
    if not all(isinstance(x, dict) and isinstance(x.get("name"), str) and x["name"] for x in c.get("people", [])):
        raise Bad('people look like [{"name": "Priya Nair", "email": "priya@example.com", "knows": "security, privacy"}]')
    for k in ("may_name", "never"):
        if not all(isinstance(x, str) and x.strip() for x in c.get(k, [])):
            raise Bad(f'{k} looks like ["one", "two"]')
    if not all(isinstance(v, list) and all(isinstance(x, str) for x in v) for v in c.get("customers", {}).values()):
        raise Bad('customers look like {"Northgate Bank": ["Northgate", "NGB"]}')


def lines(p):
    """(good changes, [(line number, damaged line)], (offset, bytes) of a last line that was cut off)"""
    try:
        with open(p, "rb") as f:
            data = f.read()
    except FileNotFoundError:
        return [], [], None
    good, bad, cut, at = [], [], None, 0
    L = data.split(b"\n")
    for i, l in enumerate(L, 1):
        t = l[3:] if i == 1 and l[:3] == b"\xef\xbb\xbf" else l
        if t.strip(b" \t\r\0"):
            try:
                e = json.loads(t.decode("utf-8"))
                if not isinstance(e, dict) or not re.fullmatch(r"A\d+", str(e.get("id"))) or not isinstance(e.get("set"), dict):
                    raise ValueError
                e.setdefault("at", "")
                good.append(e)
            except (ValueError, RecursionError):
                if i == len(L):
                    cut = at, l
                else:
                    bad.append((i, l))
        at += len(l) + 1
    have = {}
    for e in list(good):  # an answer can't start with a change to it
        if e["id"] not in have and not all(isinstance(e["set"].get(k), str) for k in ("q", "a", "source", "on")):
            good.remove(e)
            bad.append((0, json.dumps(e, ensure_ascii=False).encode()))
        elif "q" in e["set"]:
            if e["id"] in have and same(have[e["id"]]) != same(e["set"]["q"]):
                e["twice"] = True  # two copies of the library were joined, and both had given out this number
            have[e["id"]] = e["set"]["q"]
    return good, bad, cut


def heading(s):
    s = s.strip()
    return "\n" not in s and (s[0] == "#" or len(s.split()) <= 8 and s[0].isalnum() and s[-1].isalnum() and not lean("", s))


class Book:
    def __init__(self, root):
        self.root = root
        self.cfg = load(self.p("vanwinkle.json"))
        if self.cfg is None:
            raise Bad("no answers folder here. Start one with: init")
        settings(self.cfg)
        self.months = self.cfg.get("review_months", 12)
        self.items, self.log, self.new, self.past, self.top = {}, [], [], {}, 0
        good, bad, self.cut = lines(self.p("library.jsonl"))
        if bad:
            raise Bad(f"library.jsonl is damaged at line {', '.join(str(n) for n, _ in bad[:5])}{' and more' if len(bad) > 5 else ''}, so nothing was opened or changed. See what is there with: repair")
        twice = sorted({e["id"] for e in good if e.get("twice")})
        if twice:
            raise Bad(f"library.jsonl has two different answers called {', '.join(twice[:5])}, which happens when two copies are joined, so nothing was opened or changed. See them with: repair")
        if self.cut:
            print("NOTE: the last thing saved to the library was cut off halfway, and is left out. Do that one again", file=sys.stderr)
        for e in good:
            self._apply(e)
        self.docs = load(self.p("sources", "index.json"), {})
        self._index = self._clash = None
        self.replies, self.who, self._pages = {}, "", {}  # who: the customer of the questionnaire at hand
        self.copies()
        self.asked = {}
        for x in self.items.values():
            self._ask(x)

    def copies(self):
        """A sync program makes a second copy of a file when two people save at once. Nobody would see what is only in there."""
        say = lambda f, t: print(f"NOTE: {os.path.relpath(f, self.root)} is a second copy, which a sync program makes when two people save at once. {t}", file=sys.stderr)
        for f in sorted(os.listdir(self.root)):
            if re.fullmatch(r"library.+\.jsonl", f):
                say(self.p(f), f"Bring in what is new in it with: import {shlex.quote(self.p(f))} --from 'the other copy', then delete it")
            elif re.fullmatch(r"vanwinkle.+\.json", f):
                try:
                    other = load(self.p(f), {})
                    more = [k for k in SETTINGS if isinstance(other, dict) and other.get(k) and other.get(k) != self.cfg.get(k)]
                except Bad:
                    more = ["it can't be read"]
                say(self.p(f), (f"These settings are different in it: {', '.join(more)}. Set what is missing here with config, above all customers, whose names are kept out of other answers. Then delete it") if more else "It holds nothing new. Delete it")
        for d in ("sources", "jobs"):
            for f in sorted(os.listdir(self.p(d))) if os.path.isdir(self.p(d)) else []:
                if d == "sources":
                    if re.fullmatch(r"index.+\.json|D\d+\D.*\.txt", f):
                        say(self.p(d, f), "Compare it with the document here. If the other is the right one, add it again with doc. Then delete it")
                    continue
                try:
                    L = [x for x in os.listdir(self.p(d, f)) if re.fullmatch(r"job.+\.json", x)]
                except NotADirectoryError:
                    continue
                for x in L:
                    try:
                        mine, other = ({q["n"]: (q["state"], q.get("pick", ""), q.get("answer", "")) for q in load(self.p(d, f, y), {}).get("questions", [])} for y in ("job.json", x))
                        n = [k for k in sorted(set(mine) | set(other)) if mine.get(k) != other.get(k)]
                        t = f"It differs at {' '.join('#' + str(k) for k in n[:20])}{f' and {len(n) - 20} more' if len(n) > 20 else ''}. Someone's answers or approvals may be only in there. Read it, do those again here, then delete it" if n else "It holds nothing new. Delete it"
                    except (Bad, KeyError, TypeError, AttributeError):
                        t = "It can't be read"
                    say(self.p(d, f, x), t)

    def _ask(self, x):
        for q in [x["q"]] + x.get("also", []):
            self.asked.setdefault(same(q), set()).add(x["id"])

    def twins(self, q):
        """Live answers to this very question. With a questionnaire at hand, not those about another customer."""
        L = [self.items[i] for i in sorted(self.asked.get(same(q), ())) if not self.items[i].get("gone")]
        mine = lambda x: f", {self.who}, " in f", {x['about']}, " if x.get("about") else None
        return sorted((x for x in L if not self.who or mine(x) is not False), key=lambda x: mine(x) is None)

    def p(self, *a):
        return os.path.join(self.root, *a)

    def _apply(self, e):
        self.top = max(self.top, int(e["id"][1:]))
        self.past.setdefault(e["id"], []).append((len(self.log), e))
        self.log.append(e)
        x = self.items.setdefault(e["id"], {"id": e["id"]})
        x.update(e["set"])

    def write(self, i, **kv):
        old = self.items.get(i, {})
        kv = {k: v for k, v in kv.items() if old.get(k) != v}
        if not kv:
            return
        e = {"id": i, "at": str(today()), "set": kv}
        self.new.append(e)
        self._apply(e)
        self._ask(self.items[i])
        self._index = self._clash = None

    def commit(self):
        """Everything one command changed, added to the library in one go."""
        if not self.new:
            return
        out = "".join(json.dumps(e, ensure_ascii=False) + "\n" for e in self.new).encode("utf-8", "replace")
        with open(self.p("library.jsonl"), "a+b") as f:
            if self.cut:
                f.truncate(self.cut[0])
                put(self.p("library.damaged.txt"), self.cut[1])
            f.seek(0, 2)
            if f.tell():
                f.seek(-1, 2)
                if f.read(1) != b"\n":
                    out = b"\n" + out
            f.seek(0, 2)
            size = f.tell()
            try:
                f.write(out)
                f.flush()
                os.fsync(f.fileno())
            except OSError:  # a full disk: all of it or nothing
                try:
                    f.flush()
                except OSError:
                    pass
                f.truncate(size)
                raise
        self.new, self.cut = [], None

    def live(self):
        return [x for x in self.items.values() if not x.get("gone")]

    def new_id(self):
        return f"A{self.top + 1}"  # nothing is ever taken out of the log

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
            for i, j, sure in reversed(spot(text, a)):
                if sure:
                    own = a[-1:] in "sS" and re.match(r"['’](?!\w)", text[j:])
                    text = text[:i] + "{customer}" + ("'s" + text[j + 1:] if own else text[j:])
        return text

    def mask_all(self, text, but=None):
        for n in self.names():
            if n == but:
                continue
            text = self.mask(text, n).replace("{customer}", "another customer")
        return text

    def leaks(self, text, customer, sure=True):
        """Other customers named in a text. With sure=False: those it may name, when their name is also an ordinary word."""
        ok = {fold(n)[0].lower() for n in self.cfg.get("may_name", []) + self.names().get(customer, [customer])}
        own = [(i, j) for a in self.names().get(customer, [customer]) for i, j, _ in spot(text, a)]  # Meridian Health is not Meridian Bank
        return sorted({n for n, a in self.names().items() if fold(n)[0].lower() not in ok for x in a if fold(x)[0].lower() not in ok and any(y == sure and not any(k <= i and j <= l and l - k > j - i for k, l in own) for i, j, y in spot(text, x))})

    def customer(self, name, also=()):
        c = self.cfg.setdefault("customers", {})
        if name:
            c[name] = sorted(set(c.get(name, [])) | {a for a in also if a and a != name})
            save(self.p("vanwinkle.json"), self.cfg)

    # passages of documents, as D1:12 where 12 is the paragraph
    def passages(self, d):
        if d not in self._pages:
            with open(self.p("sources", d + ".txt"), encoding="utf-8") as f:
                text = f.read()
            self._pages[d] = [s for s in re.split(r"\n\s*\n", text) if s.strip()]
            if self.docs.get(d, {}).get("text") not in (None, gist_id(text)):
                print(f"NOTE: the text of {d} is not the one that was added as \"{self.docs[d]['title']}\": a sync program or a crash mixed two documents up. Add that document again with doc, under the same title, before using it", file=sys.stderr)
        return self._pages[d]

    # what an answer was drawn from, to notice when that changes

    def says(self, i):
        """What a source says now."""
        if i in self.items:
            x = self.items[i]
            return f"(retired: {x['gone']})" if x.get("gone") else f"[{x['pick']}] {x['a']}" if x.get("pick") else x["a"]
        d, _, n = i.partition(":")
        ps = self.passages(d) if d in self.docs and n.isdigit() else []
        return ps[int(n) - 1] if ps and 1 <= int(n) <= len(ps) else ""

    def drawn(self, src):
        return {i: self.says(i) for i in src if self.says(i)}

    def said_on(self, i, on):
        """What an answer said at the end of a day."""
        x = {}
        for _, e in self.past[i]:
            if e["at"] <= on:
                x.update(e["set"])
        return f"[{x['pick']}] {x['a']}" if x.get("pick") else x.get("a", "")

    def moved(self, x, seen=()):
        """[(source, what it said, what it says now)] for what this was drawn from and has changed since."""
        out, drawn = [], x.get("drawn") or {}
        for i in x.get("from") or list(drawn):
            was = drawn.get(i)
            if i in self.items:
                y, now = self.items[i], self.says(i)
                if was is None and x.get("state") == "approved" and x.get("on"):  # approved before this was kept
                    was = self.said_on(i, x["on"])
                if x.get("answer") and not y.get("gone") and gist(y["a"].replace("{customer}", "")) == gist(x["answer"]):
                    pass  # it now says what this one says
                elif was and gist(was) != gist(now) or not was and y.get("gone"):
                    out.append((i, was or "", now))
                elif i not in seen and y.get("drawn"):
                    out += self.moved(y, seen + (i,))
            elif not was and x.get("state") == "approved" and x.get("on") and self.docs.get(i.partition(":")[0], {}).get("on", "") > x["on"]:
                out.append((i, "", self.says(i)))
            elif was and gist(was) != gist(self.says(i)) and not self.still(i, was):
                ps = self.passages(i.partition(":")[0]) if i.partition(":")[0] in self.docs else []
                w = set(words(was))
                best = max(ps, key=lambda p: len(w & set(words(p))) / (len(w | set(words(p))) or 1), default="")
                out.append((i, was, best if len(w & set(words(best))) * 3 >= len(w) else ""))
        return out

    def still(self, i, was):
        """The same sentences are still in the document, though they may have another place in it."""
        d = i.partition(":")[0]
        cut = lambda s: "\n" + "\n".join(g for g in map(gist, re.split(r"(?<=[.!?;])\s+|\n", s)) if g) + "\n"
        if d not in self.docs:
            return False
        if ("still", d) not in self._pages:
            self._pages["still", d] = cut("\n".join(self.passages(d)))
        return cut(was) in self._pages["still", d]

    def since(self, i, q):
        """Whether someone changed or retired this answer after q was approved."""
        return any(e["set"].keys() & {"a", "pick", "gone"} and (e["at"] > q["on"] or n >= q.get("seq", len(self.log))) for n, e in self.past.get(i, ()))

    def under(self, d):
        """The heading each passage of a document stands under."""
        out, h = [], ""
        for s in self.passages(d):
            out.append(h)
            h = s.lstrip("# ").strip() if heading(s) else h
        return out

    def source(self, i):
        """(text to check against, how it reads, is it out of date, entry)"""
        if i in self.items:
            x = self.items[i]
            if x.get("gone"):
                raise Bad(f"{i} was retired: {x['gone']}")
            return f"{x['q']}\n{x.get('pick', '')}\n{x['a']}", f"{x['source']}, {x['on']}", self.stale(x), x
        if i in self.replies:
            x = self.replies[i]
            return f"{x.get('pick', '')}\n{x['text']}", f"{x['by']} said, {x['on']}", self.stale(x), None
        d, _, n = i.partition(":")
        if d in self.docs and n.isdigit():
            ps = self.passages(d)
            if 1 <= int(n) <= len(ps):
                m = self.docs[d]
                return ps[int(n) - 1], f"{m['title']}, {m['on']}", self.stale(m), None
        if i in self.docs:
            raise Bad(f"{i} is a whole document. Cite the passage that says it, such as {i}:{min(2, len(self.passages(i)))}. See them with: find and a few of its words")
        raise Bad(f"there is no source {i}")

    def index(self):
        if self._index is None:
            rows, self.own = [], {}
            for x in self.live():
                q = words(x["q"])
                also = words(" ".join(x.get("also", []) + [x.get("topic", ""), x.get("tags", "")]))
                rows.append((x["id"], collections.Counter(q * 3 + also + words(x["a"])), set(q)))
            for d in self.docs:
                about, heads = words(self.docs[d]["title"]), [words(h) for h in self.under(d)]
                for n, s in enumerate(self.passages(d), 1):
                    if len(s.split()) > 3 and not heading(s):
                        self.own[f"{d}:{n}"] = set(words(s) + heads[n - 1])
                        rows.append((f"{d}:{n}", collections.Counter(words(s) + heads[n - 1] + about), set()))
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
            if i in self.own and not want & self.own[i]:  # only the title of the document has to do with it
                s *= .5
            out.append((exact, s * (1 + j) * (.3 if weak else 1), i, "loose" if weak and not exact else "" if exact or sum(rare(w) for w in hit) >= .5 * whole else "part"))
        old = {i for _, _, i, _ in out if self.aged(i)}
        out = [(e, s * (.5 if i in old else 1), i, w) for e, s, i, w in out]
        out.sort(key=lambda r: (-(r[0] and r[2] not in old), -r[1], r[2]))
        L = [r for r in out if r[3] != "loose"][:top] or out[:2]
        best = L[0][1] if L else 0
        L = [r for r in L if r[0] or r[1] > .25 * best]
        if L and all(r[2] in old for r in L):  # something newer on the same thing, before an old answer is all there is
            L += [r for r in out if r[2] not in old and r[1] > .1 * best][:1]
        L.sort(key=lambda r: r[2] in old)
        return [(i, w or e) for e, s, i, w in L]  # True: the same question. "part" and "loose": few of the words

    def rank(self, q):
        """Answers that share the rarer words of q, best first."""
        rows, df, avg, where = self.index()
        want = set(words(q))
        rare = lambda w: math.log(1 + (len(rows) - df[w] + .5) / (df[w] + .5))
        n = collections.Counter()
        for w in want:
            for k in where.get(w, ()):
                n[rows[k][0]] += rare(w)
        top = max((v for i, v in n.items() if i in self.items), default=0)
        L = sorted((i for i, v in n.items() if i in self.items and v >= .45 * top), key=lambda i: (-n[i], len(self.items[i]["q"])))
        return [self.items[i] for i in L]

    def clashing(self):
        if self._clash is None:
            self._clash = clash.Clashes(sys.modules[__name__], self)
        return self._clash

    def aged(self, i):
        return self.stale(self.items[i] if i in self.items else self.docs[i.partition(":")[0]])


    def against(self, x):
        """Live answers that disagree with this one on nearly the same question, and answers or passages with another number for the same thing."""
        rows, _, _, where = self.index()
        q, C = set(words(x["q"])), self.clashing()
        raw = lambda s: set(re.findall(r"\w+", plainly(s)))
        out = {z["id"] for p in C.figures() for y, z in (p[:2], p[1::-1]) if y["id"] == x["id"]}
        for k in {k for w in q for k in where.get(w, ())}:
            i, _, v = rows[k]
            if i != x["id"] and v and len(q & v) / len(q | v) >= .6 and i in self.items and not (raw(x["q"]) ^ raw(self.items[i]["q"])) & OPPOSITE and C.alike_names(x, self.items[i]) and disagree(x, self.items[i]) and not clash.settled(sys.modules[__name__], x, self.items[i]):
                out.add(i)
        return sorted(out, key=lambda i: (i[0], [int(n) for n in re.findall(r"\d+", i)]))

    def clashes(self):
        """Pairs of live answers, or of an answer and a passage of a document, that can't both be right."""
        return self.clashing().pairs()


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
    if {length(k) for k in f} & {length(k) for k in g}:
        return ""
    units = lambda s: {k.split(" ")[1]: k for k in s if " " in k}
    if f and g and not f & g and set(units(f)) & set(units(g)):
        return f"{', '.join(sorted(f))} against {', '.join(sorted(g))}"
    return ""


# --- finding the questions in a file ---

Q = re.compile(r"\b(questions?|requirements?|controls?|inquir(y|ies)|criteria|criterion|query|queries|descriptions?|specifications?|asks?|qualifications?|capabilit(y|ies)|features?|functionalit(y|ies)|frage|pregunta|exigence|anforderung|requisito)\b|שאלה|דרישה|السؤال|المتطلب", re.I)
A = re.compile(r"\b(responses?|answers?|comments?|explanations?|details?|narratives?|reply|remarks?|notes?|justifications?|additional information|supplier|bidder|vendor|réponse|antwort|respuesta|resposta|commentaires?|bemerkung(en)?|comentarios?)\b|תשובה|הערות|الإجابة|ملاحظات", re.I)
C = re.compile(r"(yes\s*/\s*no|y\s*/\s*n\b|\bcompl(y|ies|iant|iance)\b|\bmeets?\b|\bin place\b|\bstatus\b|\bsupported\b|\bcode\b)", re.I)
I = re.compile(r"^\W*((question|ques|q|req(uirement)?|control|item|section|criteri(a|on)|s)?[\s./]*(#|no|num|number|id|ref|reference|n|nr|n°|n\.º)|item)\W*$", re.I)
MORE = re.compile(r"\b(comments?|explanations?|details?|additional information|narratives?|justifications?|remarks?|notes?|descriptions?|commentaires?|bemerkung(en)?|comentarios?|explain|if (yes|no|so|not))\b|הערות|ملاحظات", re.I)
THEIRS = re.compile(r"\b(internal|scor\w+|weight\w*|points?|reviewer|analyst|assessor|guidance|instructions?|category|priority|control|specification|title|domain|csc|risk (level|rating|impact)|for .{1,20} use)\b", re.I)
OTHER = re.compile(r"\b(evidence|attachment|link|url|mapping|framework|weight(ing|age)?|score|points|internal|for .{1,20} use|reviewer|guidance|instructions?|(review|assessment) status)\b", re.I)
SET = re.compile(r"^\W*(is (this|it) )?(mandatory|required|desirable|optional|obligatory|moscow|must|importance|criticality|priority)\b(?!.*\b(response|answer|vendor|supplier|bidder)\b)", re.I)  # what the customer has decided already
FIELD = re.compile(r"\b(name|address|phone|telephone|mobile|fax|e-?mail|website|web site|url|years?|number|employees|headcount|contact|title|city|state|country|zip|post ?code|postal|tax|vat|duns|ein|fein|uei|abn|acn|cage|registration|registered|revenue|turnover|founded|established|incorporat\w+|ownership|parent company|subsidiar\w+|industry|headquarters|legal|company|date)\b", re.I)


def layout(s, forced=None, start=1):
    """Which column is which: {"q","text","choice","id","rows":[a,b]} or None. "sure" when the sheet has headings that say so."""
    if forced:
        return dict({"id": None, "text": None, "choice": None}, **forced)
    R, W = s.size()
    if s.name == "Text":
        return {"q": 1, "text": 2, "choice": 3 if s.lists else None, "id": None, "rows": [1, R]} if s.asked else None
    best = None
    for r in range(start, min(R, start + 159) + 1):
        if best and r >= start + 40:
            break
        raw = {c: s.get(r, c) for c in range(1, W + 1) if s.get(r, c) and len(s.get(r, c)) < (90 if not A.match(s.get(r, c)) and c not in (best or [0, {}])[1].values() else 200)}
        cs, low = {c: v.replace("_", " ") for c, v in raw.items()}, r
        over = [m for m in s.merged if m[0] == r and m[3] > m[1] and (r, m[1]) in s.cells]
        under = {c: s.get(r + 1, c) for c in range(1, W + 1) if s.get(r + 1, c)} if over and r < R else {}
        if len(cs) > 1 and under and all(len(v) < 60 and any(m[1] <= c <= m[3] for m in over) for c, v in under.items()):  # headings in two rows
            cs, low = {**cs, **{c: v.replace("_", " ") for c, v in under.items()}}, r + 1
        if len(cs) < 2 or re.fullmatch(r"[A-Z]{0,5}[-.]?\d+([-.]\d+)*", raw.get(min(cs), "")):  # a numbered row is a question, not the headings
            continue
        ids = [c for c, v in cs.items() if I.match(v)]
        qs = [c for c, v in cs.items() if Q.search(v) and c not in ids and not files.asks(v) and not heading_picks(v)]
        if not qs and not any(A.search(v) or C.search(v) for v in cs.values()):
            continue
        body = {c: [s.get(k, c) for k in range(low + 1, R + 1) if s.get(k, c)] for c in range(1, W + 1)}
        room = [c for c, v in cs.items() if (A.search(v) or C.search(v)) and not SET.search(v)]
        if not qs and room:  # the heading over the questions is a topic, or missing
            left = [c for c in range(1, min(room)) if c not in ids]
            asked = [c for c in left if sum(map(files.asks, body[c])) > (1 if len(room) > 1 else max(1, len(body[c]) / 2))]
            wide = [c for c in left if c in cs and len(body[c]) > 1 and len(set(body[c])) > len(body[c]) / 2 and all(len(body[k]) < len(body[c]) / 5 for k in room if k != c)] if len(left) < 5 and not files.asks(" ".join(cs.values())) else []
            qs = asked[-1:] or sorted(wide, key=lambda c: -sum(map(len, body[c])))[:1]
        if not qs:
            continue
        qs.sort(key=lambda c: (not re.search("question", cs.get(c, ""), re.I), -sum(map(files.asks, body[c])), -sum(map(len, body[c]))))
        q = qs[0]
        rest = [c for c in cs if c != q and c not in ids and (c not in qs[1:] or c > q and MORE.search(cs[c]) and (re.search(r"\b(implementation|optional|recommended|your|vendor|csp|supplier)\b", cs[c], re.I) or len(body[c]) < len(body[q]) / 3)) and not (OTHER.search(cs[c]) and not re.search(r"\b(response|answer)\b", cs[c], re.I)) and not SET.search(cs[c])]
        ours = [c for c in rest if not body[q] or sum((k, c) in s.formulas for k in range(low + 1, R + 1)) < .9 * len(body[q])]
        rest = ours or rest  # a column the form works out itself is not ours
        lists = [c for c in rest if any(s.options(k, c) or files.ticked(s.get(k, c)) for k in range(low + 1, R + 1))]
        ch = lists or [c for c in rest if C.search(cs[c]) or heading_picks(cs[c]) and A.search(cs[c])]
        tx = [c for c in rest if (A.search(cs[c]) or MORE.search(cs[c])) and c not in ch[:1]]
        if not ch and len(tx) > 1 and MORE.search(cs[tx[1]]) and not MORE.search(cs[tx[0]]):
            ch, tx = tx[:1], tx[1:]
        ids = ids or [c for c in range(1, q) if len(body[c]) >= len(body[q]) / 2 and sum(bool(re.fullmatch(r"\S*\d\S*", v)) for v in body[c]) > len(body[c]) / 2]
        ids.sort(key=lambda c: -len(set(body[c])))  # the number of the question, not of the control it belongs to
        if ch or tx:
            score = 2 * bool(tx) + bool(ch) + bool(ids)
            if not best or score > best[0]:
                best = score, {"sure": True, "top": low, "q": q, "text": tx[0] if tx else None, "choice": ch[0] if ch else None, "id": ids[0] if ids else None, "mixed": bool(lists) and not C.search(cs[ch[0]]), "rows": [low + 1, R]}
                first = next(k for k in range(start, r + 1) if s.get(k, (ch or tx)[0]) == raw.get((ch or tx)[0], ""))
                while ids and first > 1 and s.get(first, q) and re.fullmatch(r"\S*\d\S*", s.get(first, ids[0])):
                    first -= 1
                k = first
                while ids and k > 1 and s.get(k - 1, q) and re.fullmatch(r"[A-Z]*[-.]?\d\S*", s.get(k - 1, ids[0])):
                    k -= 1
                first = k - 1 if k < first else first
                best[1].update(rows=[max(first, low if first == r else first) + 1, R])  # the same heading further up: a block of questions with fewer columns
    if best:
        return best[1] if best[1]["rows"][0] <= R else None
    if start > 1:
        return None
    p = pairs(s)
    if p:
        return p
    size = {c: [len(v) for (r, k), v in s.cells.items() if k == c and files.asks(v)] for c in range(1, W + 1)}
    q = max(size, key=lambda c: len(size[c]), default=None)
    if not q or not size[q] or hasattr(s, "own"):
        return None
    first = min(r for (r, c), v in s.cells.items() if c == q and files.asks(v))
    ch = next((c for c in range(q + 1, W + 4) if s.options(first, c)), None)
    n = lambda c: sum(bool(s.get(r, c)) for r in range(first, R + 1))
    if n(q) > 5 * len(size[q]):  # one question mark in a column of other things
        return None
    tx = None if ch else next((c for c in range(q + 1, W + 2) if n(c) < (R - first + 1) / 3), None)
    if tx and tx > W > q and not any(s.get(r, W) for r in range(1, first)):  # no heading over it: someone has answered there
        tx = W
    return {"q": q, "text": tx, "choice": ch, "id": q - 1 if q > 1 and all(len(s.get(r, q - 1)) < 14 for r in range(first, R + 1)) and any(s.get(r, q - 1) for r in range(first, R + 1)) else None, "rows": [first, R]} if tx or ch else None


def pairs(s, last=None):
    """A form without columns: each label or question has its own box, beside it or under it.
    {"pairs": [(row, number, heading, question, {"text": cell, "choice": cell})]} or None"""
    own = getattr(s, "own", None)
    R, W = s.size()
    if own:
        R, W = max(r for r, c in own), max(c for r, c in own)
    R = min(R, last or R)
    tag = lambda v: bool(v) and (bool(files.LEAD.fullmatch(v)) or bool(files.PLACEHOLDER.fullmatch(v)) and bool(re.search(r"\w", v)))  # "Response:"
    here = lambda r, c: s.home(r, c) == (r, c) and (r <= R and (r, c) in own if own else c <= W + 1)
    empty = lambda r, c: here(r, c) and not s.get(r, c).strip(" _.$\n") or here(r, c) and s.options(r, c) is not None and not files.LEAD.search(s.get(r, c)) or here(r, c) and bool(files.PLACEHOLDER.fullmatch(s.get(r, c))) and not files.LEAD.fullmatch(s.get(r, c)) and not re.fullmatch(r"\W*(response|answer|comments?)\W*", s.get(r, c), re.I)
    wide = lambda r, c: next((m[3] for m in s.merged if m[0] == r and m[1] == c), c)
    grid = R > 1 and W > 1 and (s.get(1, 1) or s.get(1, 3)) and s.get(1, 2) and not files.asks(s.get(1, 1)) and not files.asks(s.get(1, 2))
    out, head, used = [], getattr(s, "near", "") or getattr(s, "under", ""), set()

    def put(r, num, t, at, menu=True):
        if at in used:
            return
        used.add(at)
        r1, c1 = at
        out.append((r, num, head, t, {"choice": at, **({"text": (r1, c1 + files.IN)} if at in s.inner else {})} if menu and s.options(r1, c1) is not None else {"text": at}))

    cells = [k for k in sorted(s.cells) if k[0] <= R]
    if own:
        for r, c in cells:
            t = s.get(r, c)
            if tag(t) or (r, c) in used or files.SIGN.match(t) or not re.search(r"[^\W\d_]{2}", t):
                continue
            ask, e = files.asks(t), wide(r, c) + 1
            num = s.get(r, c - 1) if c > 1 and re.fullmatch(r"\S*\d\S*", s.get(r, c - 1)) else ""
            if ask and (r, c) in s.inner:
                put(r, num, re.sub(r"\s+$", "", files.SLOT.fullmatch(t)[1].rpartition("\n")[0]) or t, (r, c + files.IN), False)
            elif ask and s.options(r, c) is not None:  # the boxes are in the same cell
                put(r, num, files.Word._stem(t) or t, (r, c))
            elif not ask and re.match(r"\W*(reference|referee|client|customer|project|contact|site)\s*(no\.? ?|#)?\d+\W*$", t, re.I):
                head = t
            elif empty(r, e) and (ask or not grid and len(t.split()) < 16 and s.get(r, c)[-1] != "."):
                if ask or not (r > 1 and re.match(r"\W*date\W*$", t, re.I) and files.SIGN.match(s.get(r - 1, c))):
                    put(r, num, t, (r, e))
            elif ask and empty(r + 1, c):
                put(r, num, t, (r + 1, c))
            elif ask and here(r + 1, c) and s.get(r + 1, c) and not s.get(r, e) and not files.asks(s.get(r + 1, c)) and not tag(s.get(r + 1, c)) and W < 4:
                put(r, num, t, (r + 1, c))
            elif ask and e == W and here(r, e) and s.get(r, e) and not files.asks(s.get(r, e)) and not grid:
                put(r, num, t, (r, e))
    else:
        for r, c in cells:  # the answer on the row under the question
            t = s.get(r, c)
            if not files.asks(t) or tag(t):
                continue
            num = s.get(r, c - 1) if c > 1 and re.fullmatch(r"\S*\d\S*", s.get(r, c - 1)) else ""
            k = next((k for k in range(1, W + 1) if s.get(r + 1, k)), None)
            if k and tag(s.get(r + 1, k)) and s.home(r + 1, k) == s.home(r + 1, k + 1):
                put(r, num, t, (r + 1, k))
            elif k and tag(s.get(r + 1, k)):
                put(r, num, t, (r + 1, wide(r + 1, k) + 1))
            elif s.home(r + 1, c) == (r + 1, c) and wide(r + 1, c) > c and not files.asks(s.get(r + 1, c)) and not s.get(r, wide(r, c) + 1):
                put(r, num, t, (r + 1, c))
        asked = sum(map(files.asks, s.cells.values()))
        if len(out) < 2 or len(out) < .6 * asked:
            out, used = [], set()
            if not last and asked > 2:
                return None
            run = []  # "Company name", "Address", "Website" one under the other
            for r, c in cells + [(R + 9, 0)]:
                t, e = s.get(r, c), wide(r, c) + 1
                ok = c and len(t.split()) < 13 and not files.SIGN.match(t) and not tag(t) and empty(r, e) and (r, e) not in s.formulas and (FIELD.search(t) or t.endswith((":", "?")))
                if run and (not ok or r - run[-1][0] > 2):
                    if len(run) > (0 if last else 2) and (not last or all(x[2][-1] in ":?" for x in run)):
                        for x in run:
                            put(x[0], "", x[2], x[3])
                    run = []
                if ok:
                    run.append((r, c, t, (r, e)))
                elif t and sum(k[0] == r for k in s.cells) == 1:
                    head = t
    if not out:
        return None
    return {"pairs": out, "q": out[0][4].get("text", out[0][4].get("choice"))[1], "text": None, "choice": None, "id": None, "rows": [out[0][0], out[-1][0]]}


def extras(s, m):
    """Other empty columns meant for us, such as an evidence link or who owns the control."""
    if not m.get("sure") or s.name == "Text":
        return {}
    r, span = m["rows"][0] - 1, max(m["rows"][1] - m["rows"][0] + 1, 1)
    out = {}
    for c in range(m["q"] + 1, s.size()[1] + 1):
        h = s.get(r, c).replace("_", " ")
        menu = any(s.options(k, c) for k in range(r + 1, min(r + span, r + 20) + 1)) and not re.search(r"\b(internal|scor\w+|weight\w*|reviewer|analyst)\b", h, re.I)
        if h and c not in (m["text"], m["choice"], m["id"]) and (menu or not THEIRS.search(h)) and sum(bool(s.get(k, c)) for k in range(r + 1, r + span + 1)) < span / 10:
            out[letter(c)] = h
    return out


def rows(s, m):
    """Every question in a sheet: (row, number, heading it falls under, question, {"text": cell, "choice": cell})"""
    if m.get("pairs"):
        yield from m["pairs"]
        return
    for r, num, head, t in lines_of(s, m):
        at = {k: (r, c) for k, c in places(s, m, r).items() if c}
        if list(at) == ["choice"] and at["choice"] in s.inner and s.name != "Text":  # room for words under the boxes
            at["text"] = r, at["choice"][1] + files.IN
        yield r, num, head, t, at


def lines_of(s, m):
    head = getattr(s, "under", "")
    if m.get("sure") and not Q.search(s.get(m["rows"][0] - 1, m["q"])):
        head = next((s.get(m["rows"][0] - 1, c) for c in range(1, m["q"] + 1) if s.get(m["rows"][0] - 1, c)), head)
    heads = getattr(s, "headings", None)
    if m.get("forced") and s.name == "Text":  # someone pointed at it, so it is a question whether or not it reads like one
        a, b = m["rows"]
        for r in range(a, b + 1):
            t = s.get(r, 1)
            if r not in s.asked and t and (r in s.loose or b - a < 3 and r not in s.headings and not files.LEAD.match(t)):
                s.take(r)
    fields = run = 0  # "Company name", "Address", "Website" one after the other are things to fill in, not headings
    for r in range(m["rows"][0], min(m["rows"][1], s.size()[0]) + 1):
        t = s.get(r, m["q"])
        num = s.get(r, m["id"]) if m.get("id") else ""
        if s.name == "Text":
            if r in s.asked:
                yield r, "", head, t
            if heads and r in heads:
                head = t
            continue
        if m.get("sure") and any(c and s.get(r, c) and s.get(r, c) == s.get(k, c) for c in (m["text"], m["choice"]) for k in {m["rows"][0] - 1, top(s, m)}):
            head = next(s.get(r, c) for c in range(1, s.size()[1] + 1) if s.get(r, c))  # the headings, printed again
            continue
        full = [v for c in range(1, s.size()[1] + 1) for v in [s.get(r, c)] if v]
        if not t:
            if len(full) == 1 and len(full[0]) < 120 and not any(c and s.get(r, c) for c in (m["text"], m["choice"])):
                head = full[0]
            continue
        if any(c and s.home(r, c) == s.home(r, m["q"]) for c in (m["text"], m["choice"])):
            head = t  # one heading merged across the row
            continue
        filled = any(s.get(r, c) for c in (m["text"], m["choice"]) if c)
        spot = m.get("text") or m["choice"]
        if hasattr(s, "own") and s.home(r, spot) not in s.own:
            head = t  # a row without a box to answer in
            continue
        if not filled and not re.match("[•▪◦·‣*–-]\\s", t) and not (m.get("forced") and not m.get("id")) and not files.asks(t) and not re.search(r"\b(must|shall|should)\b", t) and len(t.split()) <= 7 and (len(full) == 1 or m.get("id") and not re.search(r"\d", num)) and not (m.get("choice") and s.options(r, m["choice"]) and num):
            if r > fields and m.get("sure") and not m.get("id"):
                run = r
                while run <= s.size()[0] and s.get(run, m["q"]) and not files.asks(s.get(run, m["q"])) and len(s.get(run, m["q"]).split()) <= 7 and sum(bool(s.get(run, c)) for c in range(1, s.size()[1] + 1)) == 1 and (not hasattr(s, "own") or (run, m.get("text") or m["choice"]) in s.own):
                    run += 1
                if run - r >= (2 if hasattr(s, "own") else 3):
                    fields = run - 1
            if r > fields:
                head = t
                continue
        yield r, num, head, t


def headings(s, m, L):
    """Rows of the question column that were taken as headings, so that a missed question gets noticed."""
    got = {x[0] for x in L}
    return [] if s.name == "Text" or m.get("pairs") else [t for r in range(m["rows"][0], min(m["rows"][1], s.size()[0]) + 1) for t in [s.get(r, m["q"])] if t and r not in got]


def places(s, m, r):
    """Where the pick and the words go on this row. Some forms change columns from block to block."""
    text, choice = m.get("text"), m.get("choice")
    if s.name == "Text":
        return {"text": text, "choice": choice if s.options(r, 3) is not None or s.get(r, 3) else None}
    if text and choice and s.home(r, text) == s.home(r, choice):
        text = None
    if m.get("sure") and text and choice:
        k = m["top"]
        label, more = s.get(k, choice), s.get(k, text)
        up = next((j for j in range(r - 1, 0, -1) if s.get(j, choice) == label), None)
        if label and more and (up is None or not s.get(up, text)) and not s.get(r, text):
            text = None  # nothing here is headed as the place for words
    menu = bool(choice) and (s.options(*s.home(r, choice)) is not None or bool(files.ticked(s.get(r, choice))) or not text and bool(named_picks(s, m, choice)))
    if choice and not menu and (not text or m.get("mixed")):
        return {"text": choice}
    return {"text": text, "choice": choice}


def named_picks(s, m, c):
    """The choices that the heading of this column names, or the line under it."""
    k = m.get("top") or m["rows"][0] - 1
    return heading_picks(s.get(k, c)) or (heading_picks(s.get(k + 1, c)) if not s.get(k + 1, m["q"]) else [])


def mapping(specs, book):
    out = {}
    for s in specs or []:
        name, _, rest = s.rpartition(":")
        sh = next((x for x in book.sheets if x.name.lower() == name.strip().lower()), None)
        if not sh:
            raise Bad(f"no sheet called '{name}'. There is: {', '.join(x.name for x in book.sheets)}")
        if rest.strip() == "skip":
            out[sh.name] = []
            continue
        m = {"rows": [1, sh.size()[0]], "forced": True}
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
        for k in out.get(sh.name, []):
            if k["q"] == m["q"] and k["rows"][0] <= m["rows"][1] and m["rows"][0] <= k["rows"][1]:
                raise Bad(f"two maps of {sh.name} cover the same rows. Give each its own, such as rows=1-13")
        out.setdefault(sh.name, []).append(m)
    return out


def for_them(s):
    return bool(re.search(r"\b(evaluation|evaluator|analyst|scoring|scorecard|internal|instructions?)\b", s.name, re.I))


def survey(f, specs):
    """[(sheet, layout, questions)]. A sheet with several blocks comes up once for each. Sheets without a map are read as usual."""
    forced = mapping(specs, f)
    out = []
    for s in f.sheets:
        if s.name in forced:
            L = [layout(s, x) for x in forced[s.name]] or [None]
            if s.name == "Text" and L[0]:  # a map of a line or two adds to what was read
                few = [m for m in L if m["rows"][1] - m["rows"][0] < 3]
                for m in few:
                    list(rows(s, m))
                L = [m for m in L if m not in few] or [layout(s) or L[0]]
        else:
            L = [None if s.hidden or for_them(s) else layout(s)]
            m = L[0]
            if m and m.get("sure"):
                top = pairs(s, m["top"] - 1) if m["top"] > 2 and not hasattr(s, "own") else None
                L = ([top] if top else []) + blocks(s, m)
        out += [(s, m, list(rows(s, m)) if m else []) for m in L]
    if any(m and m.get("sure") for _, m, _ in out):  # a proper table of questions somewhere: a lone sentence elsewhere is an instruction
        out = [(s, None, []) if m and s.name != "Text" and s.name not in forced and not m.get("sure") and not m.get("pairs") and len(q) < 3 and not m["choice"] else (s, m, q) for s, m, q in out]
    return out


def top(s, m):
    """The row that names the question column. Headings can take two rows."""
    return m["top"] if s.get(m["top"], m["q"]) or m["top"] < 2 else m["top"] - 1


def blocks(s, m):
    """A sheet can start again further down, with the same headings over other columns."""
    k = top(s, m)
    names = {s.get(k, c) for c in range(1, s.size()[1] + 1)} - {""}
    for r in range(m["top"] + 2, s.size()[0]):
        row = {s.get(r, c): c for c in range(1, s.size()[1] + 1) if s.get(r, c)}
        if len(names & set(row)) > 1 and s.get(k, m["q"]) in row and row[s.get(k, m["q"])] != m["q"]:
            x = layout(s, start=r)
            if x and x["q"] != m["q"]:
                return [dict(m, rows=[m["rows"][0], r - 1])] + blocks(s, x)
    return [m]


def says(m):
    if m.get("pairs"):
        return "each with its own box beside or under it"
    return ", ".join(f"{n} in {letter(m[k])}" for k, n in (("id", "number"), ("q", "question"), ("choice", "pick"), ("text", "answer")) if m.get(k)) + f", rows {m['rows'][0]} to {m['rows'][1]}"


def report(f, plan):
    for s, m, qs in plan:
        if m:
            also = extras(s, m)
            spare = [f'{letter(c)} "{short(s.get(m["rows"][0] - 1, c), 30)}"' for c in range(1, s.size()[1] + 1) if m["rows"][0] > 1 and s.get(m["rows"][0] - 1, c) and c not in (m["q"], m["text"], m["choice"], m["id"]) and letter(c) not in also]
            hs = headings(s, m, qs)
            print(f"  {s.name}: {many(len(qs), 'question')} ({says(m)})" + ("".join(f'. Also ours to fill: {k} "{short(h, 40)}"' for k, h in also.items())) + (f". Not touched: {', '.join(spare)}" if spare and s.name != "Text" and not m.get("pairs") else "") + (f". Read as headings, not questions: {'; '.join(short(h, 40) for h in hs[:5])}{f' and {len(hs) - 5} more' if len(hs) > 5 else ''}" if hs else ""))
        elif s.cells:
            print(f"  {s.name}: no questions taken" + (" (hidden sheet)" if s.hidden else " (by its name, for the customer's own use)" if for_them(s) else ""))
    taken = {(s.name, x[0]) for s, _, qs in plan for x in qs}
    for s in f.sheets:
        maps = [m for t, m, _ in plan if t is s and m and m.get("forced")]
        L = [r for (r, c), v in sorted(s.cells.items()) for m in maps[:1] if c == m["q"] and files.asks(v) and (s.name, r) not in taken] if s.name != "Text" else []
        if L:
            print(f"  NOTE: {many(len(L), 'more row')} of {s.name} read like questions and are outside the map: {', '.join(map(str, L[:12]))}{' and more' if len(L) > 12 else ''}")
        if getattr(s, "loose", None):
            L = [r for r in s.loose if (s.name, r) not in taken]
            print(f"  NOTE: the form marks where it wants answers with \"Response:\". {many(len(L), 'other sentence')} read like questions without such a place, and were left out: " + "; ".join(f"row {r} \"{short(s.get(r, 1), 40)}\"" for r in L[:6]) + (" and more" if len(L) > 6 else "") + ". To take one: --map \"Text:q=A,text=B,rows=" + f"{L[0] if L else 1}-{L[0] if L else 1}\"") if L else None
    shall = [v for s in f.sheets if s.name == "Text" for (r, c), v in s.cells.items() if c == 1 and r not in s.asked and re.search(r"\b(system|solution|contractor|vendor|supplier|bidder|proposer|service|software|platform|portal)s? (shall|must|will)\b", v, re.I)]
    if len(shall) > 2:
        print(f"  NOTE: {len(shall)} paragraphs say what the system or the supplier shall do, without a place to answer, such as \"{short(shall[0], 70)}\". The rfp command lists them all")


def unread(f, taken):
    """Places in the customer's file that are still empty and that no question covers, so that nobody thinks the form is done."""
    out = []
    for s in f.sheets:
        if s.name == "Text":
            slots = {s.slots[r][1] for r in s.asked if (s.name, r, 2) in taken or (s.name, r, 3) in taken}
            slots |= {i - 1 for r in s.asked if (s.name, r, 3) in taken for i in s.boxes.get(r, {}).values()}
            for i, (_, t, h) in enumerate(f.paras):
                if i in slots or i + 1 in s.asked and (s.name, i + 1, 2) in taken:
                    continue
                if re.search(r"_{3,}", t) and re.search(r"\w", t.replace("_", "")) or files.LEAD.fullmatch(t):
                    out.append(f"\"{short(re.sub('_{3,}', '____', t), 60)}\"")
        elif hasattr(s, "own"):
            free = sorted((r, c) for r, c in s.own if not s.get(r, c).strip(" _$.\n") and s.home(r, c) == (r, c) and not {(s.name, r, c), (s.name, r, c + files.IN)} & taken)
            free = [(r, c) for r, c in free if not OTHER.search(s.get(1, c)) and not I.match(s.get(1, c)) and not (s.name, r, next((a for x, y, a, cols, _ in s.marks if x <= r <= y and c in cols.values()), 0)) in taken and not any(r == x - 1 and c in cols.values() for x, _, _, cols, _ in s.marks)]
            free = [(r, c) for r, c in free if any(s.get(r, k) for k in range(1, c)) or s.get(1, c) or r > 1 and s.get(r - 1, c)]
            if free:
                under = [short(s.get(1, c), 30) for c in dict.fromkeys(c for _, c in free) if s.get(1, c) and (1, c) not in free]
                by = [short(s.get(r, 1), 30) for r in dict.fromkeys(r for r, _ in free) if s.get(r, 1)]
                near = getattr(s, "near", "") or getattr(s, "under", "")
                out.append(f"{s.name}{f' ({short(near, 40)})' if near else ''}: {many(len(free), 'empty cell')} " + (f"under {', '.join(under[:4])}" if under else f"beside {', '.join(by[:4])}" if by else ""))
    return out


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
        if o.key not in SETTINGS:
            raise Bad(f"no setting called {o.key}. There is: {', '.join(SETTINGS)}")
        had = b.cfg.get("customers", {})
        b.cfg[o.key] = str(v) if SETTINGS[o.key] is str and isinstance(v, (int, float)) and not isinstance(v, bool) else v
        settings(b.cfg)
        if o.key == "customers":  # a list from a CRM must not take out those learned from past questionnaires
            v = b.cfg["customers"]
            b.cfg["customers"] = {n: sorted(set(had.get(n, [])) | set(v.get(n, []))) for n in {**had, **v}}
        save(b.p("vanwinkle.json"), b.cfg)
    print(json.dumps(b.cfg, ensure_ascii=False, indent=1))


MINE = re.compile(r"[$€£]\s?\d|\d[\d,.]*\s?(?:USD|EUR|GBP|dollars|euros)\b|\b\d[\d,]*\+? (?:[a-z]+ )?(?:employees|users|seats|people|staff|locations|sites|licen[cs]es|students|patients|beds|stores|members|vehicles|drivers)\b"
                  r"|\b(?:since|in|on|of|from|until) (?:\d{1,2} )?(?:[A-Z][a-z]+ )?(?:\d{1,2},? )?(?:19|20)\d\d\b|\breferences?\b|\bcase stud|\bsimilar (?:project|customer|client)", re.I)


def masked(b, q, a, customers):
    """(question, answer, who it is about) with customers' names taken out. A price, a count, a date or a reference is about the one it names, so there the name stays."""
    a = rich.unlink(rich.tidy(a), lambda u: any(leads(u, n) for c in customers for n in b.names().get(c, [c])))  # their own page, and no use to anyone else
    if any(rich.bare(b.mask(a, c)) != b.mask(rich.bare(a), c) for c in customers):  # part of the name is bold
        a = rich.bare(a)
    about = [c for c in customers if b.mask(a, c) != a] if MINE.search(a) else []
    for c in customers:
        q, a = b.mask(q, c), a if about else b.mask(a, c)
    return q, a, ", ".join(about)


def leads(url, name):
    """Does this address have a customer's name in it?"""
    if len(re.findall(r"\w", name)) < 4:  # NGB, on its own in the address
        return bool(re.search(r"(?<![a-z0-9])" + re.escape(name.lower()) + r"(?![a-z0-9])", url.lower()))
    squeeze = lambda x: re.sub(r"[^a-z0-9]+", "", fold(x)[0].lower())
    return len(squeeze(name)) > 3 and squeeze(name) in squeeze(re.sub(r"%[0-9A-Fa-f]{2}", "", url))


def alone(L):
    """[(question, what it stands under)] as they are called in the library. One asked more than once in a form, such as "Contact name" for three references, needs more than its own words."""
    n, out, last = collections.Counter(same(q) for q, _ in L), [], ""
    for q, head in L:
        out.append(q if n[same(q)] < 2 else f"{last} {q}" if follows(q) and last else f"{head}: {q}" if head else q)
        last = last if follows(q) else q
    k, seen = collections.Counter(map(same, out)), collections.Counter()
    for i, q in enumerate(out):
        seen[same(q)] += 1
        if k[same(q)] > 1:
            out[i] = f"{q} ({seen[same(q)]} of {k[same(q)]})"
    return out


def shelf(J):
    """What each question of a questionnaire is called in the library, by its number."""
    return dict(zip((q["n"] for q in J["questions"]), alone([(whole(q), q.get("section", "")) for q in J["questions"]])))


def add_item(b, q, a, pick, source, on, **more):
    """Returns what happened: new, same or changed."""
    more = {k: v for k, v in more.items() if v}
    L = [x for x in b.twins(q) if x.get("about", "") == more.get("about", "") and (not follows(q) or same(x["a"]) == same(a))]  # "If yes, please describe" on its own could be about anything
    agrees = lambda x: same(x["a"]) == same(a) and (x.get("pick") or "").lower() == (pick or "").lower()
    mixed = len({x.get("stack") for x in L if x.get("stack")}) > 1  # an answer for each product: words that don't say which replace neither
    twin = next((x for x in L if agrees(x)), None) or next((x for x in L if (x.get("stack", "") == more.get("stack", "") if mixed else not (more.get("stack") and x.get("stack")) or x["stack"] == more["stack"])), None)
    if twin:
        if agrees(twin):
            if on > twin["on"]:
                b.write(twin["id"], on=on, source=source, **more)
            return "same", twin["id"], None
        old = dict(twin)
        if on < min(twin["on"], str(today())):  # someone's clock may have run ahead
            return "older", twin["id"], old
        for k, v in (("doubt", ""), ("drawn", {}), ("fine", [])):
            if twin.get(k):
                more.setdefault(k, v)
        b.write(twin["id"], a=a, pick=pick or "", source=source, on=on, by=more.pop("by", ""), until=more.pop("until", ""), **more)
        return "changed", twin["id"], old
    i = b.new_id()
    b.write(i, q=q, a=a, pick=pick or "", source=source, on=on, **more)
    return "new", i, None


def stands(s, at):
    """(where an answer goes, what is there already). Room after "Response:" in a cell is a place of its own."""
    r, c = at
    if s.name == "Text":
        return at, s.get(r, c)
    r, c = s.home(r, c) if c <= files.IN else at
    if c > files.IN or (r, c) in s.inner:
        c = c if c > files.IN else c + files.IN
        have = s.inner[r, c - files.IN]
        return (r, c), "" if files.PLACEHOLDER.fullmatch(have) else have
    have = s.get(r, c)
    if files.TICKED.search(have) or files.BOXED.search(have):
        return (r, c), files.ticked(have)
    return (r, c), "" if files.PLACEHOLDER.fullmatch(have) else have


POINTS = re.compile(r"\W*(?:(?:same as|see|refer to|as per|as in|please see|same as in)\s+(?:question |answer |item |#)?([A-Z&]{0,6}[-.]?\d[\w.\-]*?)|(?:same )?as above|see above|ditto)\W*", re.I)


def real(name):
    if not re.search(r"\w", name):
        raise Bad("say which customer it is")
    return name


DAY = r"\b(?:\d{1,2} )?(?:" + "|".join(MONTHS) + r")(?: \d{1,2},?)? 20\d\d\b"


def echoes(b, was, now, ids):
    """Answers that repeat a name or a date that a change took out, though they don't cite what was changed."""
    out = collections.OrderedDict((m, 0) for m in re.findall(DAY, was) if m not in now)
    starts = {m[1] for m in re.finditer(r"(?:^|[.!?:|]\s+|\n\W*)([A-Z]\w+)", was)}
    for w in re.findall(r"\b[A-Z][a-z]{3,}\b", was):
        if w not in MONTHS and w not in out and not re.search(rf"\b{w}\b", now, re.I) and (w not in starts or len(re.findall(rf"\b{w}\b", was)) > 1):
            out[w] = 0
    for w in list(out)[:8]:
        L = [x["id"] for x in b.live() if x["id"] not in ids and re.search(rf"\b{re.escape(w)}\b", x["a"]) and not b.moved(x)]
        n = [f"{J['name']} #{q['n']}" for J in jobs(b) if not J.get("sent") for q in J["questions"] if q["state"] in ("draft", "check", "approved") and re.search(rf"\b{re.escape(w)}\b", q.get("answer", ""))]
        if L or n:
            print(f"STILL SAYS \"{w}\", which this change took out: {', '.join(L[:20])}{f' and {len(L) - 20} more' if len(L) > 20 else ''}" + (f"{'; ' if L else ''}{', '.join(n[:12])}{f' and {len(n) - 12} more' if len(n) > 12 else ''}" if n else "") + ". Are they still true?")


def unsent(b, customer, got):
    """(places in got, numbers by questionnaire) of answers that are only drafts here: a file made with --draft was never sent as it is."""
    at, out = set(), {}
    for J in jobs(b):
        if J["customer"].lower() != customer.lower():
            continue
        mine = {}
        for (n, name), q in zip(shelf(J).items(), J["questions"]):
            if q["state"] in ("draft", "check"):
                for s in {same(name), same(q["q"])}:
                    mine[s, same(q.get("answer") or q.get("pick", ""))] = n
        for k, (q, a) in enumerate(got):
            if (same(q), same(a)) in mine:
                at.add(k)
                out.setdefault(J["name"], []).append(mine[same(q), same(a)])
    return (at, out) if at else None


def learn(o):
    b = Book(o.dir)
    f = files.read(o.file)
    if f is None:
        raise Bad("learn reads .xlsx, .docx and .csv. For a policy or any other document use: doc")
    on = day(o.on)
    if on > str(today()):
        raise Bad("that date is in the future. Give the day it was sent")
    plan = survey(f, o.map)
    report(f, plan)
    got, blank = [], 0
    for s, m, qs in plan:
        for (r, num, head, q, at), up in zip(qs, parents([(x[2], x[3]) for x in qs])):
            q = f"{up} {q}" if up else q
            a, pick = (stands(s, at[k])[1] if k in at else "" for k in ("text", "choice"))
            menu = "choice" in at and s.options(*s.home(*at["choice"])) is not None
            if not a and not pick:
                blank += 1
                continue
            if len(pick.split()) > 6 or not lean(pick) and not menu and len(pick) > 12:  # words, not a pick
                a, pick = "\n".join(x for x in (pick, a) if x), ""
            elif pick and not a and not lean(pick) and not menu:
                a, pick = pick, ""
            if a and "text" in at and isinstance(f, files.Word):
                a = f.looks(s, stands(s, at["text"])[0], a)
            got.append((q, rich.tidy(a or pick), pick, head, num))
    twice = collections.defaultdict(set)
    for q, a, p, h, num in got:
        twice[same(q)].add(same(a))
    called = alone([(q if len(twice[same(q)]) > 1 else f"{q} {k}", h) for k, (q, _, _, h, _) in enumerate(got)])
    got = [(called[k] if len(twice[same(g[0])]) > 1 else g[0], *g[1:]) for k, g in enumerate(got)]
    raw = unsent(b, o.customer, [(g[0], g[1]) for g in got])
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
    if raw:
        print(f"LEFT OUT, drafts that nobody has approved: {'; '.join(f'{k} ' + ' '.join(f'#{n}' for n in L) for k, L in raw[1].items())}. If this file really was sent, have a person approve them there, then use: keep")
    got = [g[:4] for k, g in enumerate(got) if not raw or k not in raw[0]]
    if loose:
        print(f"{many(len(loose), 'answer')} lean on another one (\"as above\"), so they won't make sense alone: " + "; ".join(short(q, 50) for q in loose[:4]))
    if o.look:
        for q, a, p, h in got[:o.n]:
            print(f"\nQ {short(q, 200)}\nA {('[' + p + '] ') if p else ''}{laid(a, 400)}")
        print(f"\n{many(len(got), 'answer')} would be learned, {blank} blank. Nothing saved yet")
        return
    b.customer(real(o.customer), o.alias or [])
    src = f"Sent to {o.customer}"
    n = collections.Counter()
    changed = []
    for q, a, p, h in got:
        q, a, about = masked(b, q, a, [o.customer])
        what, i, old = add_item(b, q, a, p, src, on, topic=b.mask(h, o.customer), about=about)
        n[what] += 1
        if what in ("changed", "older"):
            changed.append((what, i, old, a))
    b.commit()
    print(f"Learned {n['new']} new, {n['same']} already known, {n['changed']} changed, {n['older']} older than what is here and left out. {blank} had no answer")
    for what, i, old, a in changed[:12]:
        w, z = (old["a"], a) if what == "changed" else (a, old["a"])
        print(f"{i} {short(old['q'], 90)}\n   was: {short(w)}\n   now: {short(z)}")
    if len(changed) > 12:
        print(f"and {len(changed) - 12} more")


# --- moving in from another tool, and out again ---

# What the columns are called in library exports: Loopio (backup and report), Responsive, and most others.
COLS = [("id", r"(library )?(entry|record|content|answer|qa|q&a)[ _-]*id|id"),
        ("also", r"(alternat\w*|additional|other|similar) (questions?|wordings?|phras\w+)( ?\d+)?|question variations?|also asked( as)?"),
        ("q", r"(primary |main |standard )?questions?( ?/ ?(entry name|title))?( text)?|(entry|content) (name|title)|prompt"),
        ("a", r"(primary |main |standard |approved )?(answers?|responses?)( text| content| body)?|answer ?/ ?response"),
        ("pick", r"compliance( (option|response|status|answer))?|pick|short answer|yes ?/ ?no"),
        ("top", r"stack|collections?|library"), ("topic", r"category|section|topic|folder"), ("sub", r"sub[ -]?category"), ("tags", r"tags?( ?/ ?keywords)?|keywords?"),
        ("on", r"(latest|last)[ -]review(ed)?( date| on| at)?|review(ed)? date|date reviewed|last verified"),
        ("edited", r"last[ -](edited|updated|modified)( date| on| at)?|(updated|modified)( date| on| at)?|date (updated|modified)"),
        ("made", r"(created|added)( date| on| at)?|date (created|added)|creation date"),
        ("until", r"next review( date| cycle)?|(expir\w*|valid until|good until|review due)( date| on)?"),
        ("by", r"(latest|last) review(er|ed by)|reviewed by|checked by|approved by"),
        ("owner", r"(entry |content |answer )?(owner|sme|subject matter expert|moderator)s?( name)?"),
        ("note", r"(entry )?alerts?( text)?|(internal )?(notes?|comments?)"), ("state", r"(entry |content |approval )?status|archived|active"),
        ("about", r"about customer"), ("doubt", r"other answer"), ("source", r"source")]
OUT = ["ID", "Question", "Answer", "Compliance", "Alternate Questions", "Category", "Tags", "Entry Owner", "Reviewed By", "Last Reviewed Date", "Expiration Date", "Alert", "Source", "Stack", "About Customer", "Status", "Other Answer"]


def untagged(s):
    """Answers in other tools are often kept as web page text."""
    if not rich.TAG.search(s):
        return html.unescape(s).replace("\xa0", " ").strip() if re.search(r"&(\w{2,8}|#\d+|#x[0-9a-f]+);", s, re.I) else s.strip()
    return rich.from_html(s)


def dates(L):
    """A reader for one column of dates. 03/04/2026 is only clear from its neighbours."""
    two = [tuple(map(int, m.groups())) for x in L for m in [re.match(r"(\d{1,2})[/.-](\d{1,2})[/.-]\d{2,4}\b", x)] if m]
    first = any(a > 12 for a, b in two)

    def one(x):
        x = x.strip()
        m = re.match(r"(\d{4})[-/.](\d{1,2})[-/.](\d{1,2})", x)
        n = re.match(r"(\d{1,2})[/.-](\d{1,2})[/.-](\d{4}|\d\d)\b", x)
        w = re.search(r"\b(?:(\d{1,2})(?:st|nd|rd|th)?[ -])?([A-Za-z]{3})[a-z]*\.?[ -](?:(\d{1,2})(?:st|nd|rd|th)?,? )?(\d{4})\b", x)
        try:
            if m:
                return str(date(*map(int, m.groups())))
            if n:
                d, k, y = map(int, n.groups())
                return str(date(y + 2000 * (y < 100), *((k, d) if first else (d, k))))
            if w:
                k = "jan feb mar apr may jun jul aug sep oct nov dec".split().index(w[2].lower()) + 1
                return str(date(int(w[4]), k, int(w[1] or w[3] or 1)))
        except ValueError:
            pass
        return ""
    return one, bool(two) and not first and all(b <= 12 for a, b in two)


def table(path):
    """Rows of a library export, as dicts, and the columns that were understood."""
    if path.lower().endswith(".json"):
        L = load(path)
        L = next((L[k] for k in ("items", "entries", "libraryEntries", "data", "results") if isinstance(L.get(k), list)), None) if isinstance(L, dict) else L
        if not isinstance(L, list):
            raise Bad("this JSON isn't a list of library entries")
        text = lambda x: str(x.get("text") or x.get("name") or "") if isinstance(x, dict) else "" if x is None else str(x)
        out = []
        for e in L:
            if not isinstance(e, dict):
                continue
            Q = e.get("questions") if isinstance(e.get("questions"), list) else [e.get("question")] + list(e.get("alternateQuestions") or [])
            at = e.get("location") if isinstance(e.get("location"), dict) else e
            c = next((q["complianceOption"] for q in Q if isinstance(q, dict) and q.get("complianceOption")), "")
            out.append({"id": text(e.get("id")), "q": text(Q[0]) if Q else "", "also": "\n".join(text(q) for q in Q[1:]), "a": text(e.get("answer")), "pick": text(c or e.get("compliance")), "top": text(at.get("stack")), "topic": text(at.get("category")), "sub": text(at.get("subCategory")),
                        "tags": ", ".join(map(text, e.get("tags"))) if isinstance(e.get("tags"), list) else "", "on": text(e.get("lastReviewedDate")), "edited": text(e.get("lastUpdatedDate")), "made": text(e.get("createdDate")), "until": text(e.get("expirationDate")), "by": text(e.get("lastReviewedBy")), "owner": text(e.get("libraryEntryOwner") or e.get("owner")), "note": text(e.get("alertText")), "state": text(e.get("status")), "about": text(e.get("aboutCustomer")), "doubt": text(e.get("otherAnswer")), "source": text(e.get("source"))})
        known = set("id question questions alternateQuestions answer compliance location stack category subCategory tags lastReviewedDate lastUpdatedDate createdDate expirationDate lastReviewedBy libraryEntryOwner owner alertText status aboutCustomer otherAnswer source outOfDate".split())
        return out, sorted({k for x in out for k, v in x.items() if v}), sorted({k for e in L if isinstance(e, dict) for k, v in e.items() if v and k not in known})
    if path.lower().endswith(".jsonl"):  # another Van Winkle library
        good, bad, _ = lines(path)
        got = {}
        for e in good:
            got.setdefault(e["id"], {}).update(e["set"])
        return [{"q": x["q"], "a": x["a"], "pick": x.get("pick", ""), "on": x["on"], "until": x.get("until", ""), "by": x.get("by", ""), "topic": x.get("topic", ""), "also": "\n".join(x.get("also", [])), "tags": x.get("tags", ""), "owner": x.get("owner", ""), "note": x.get("note", ""), "source": x["source"], "top": x.get("stack", ""), "about": x.get("about", ""), "doubt": x.get("doubt", ""), "state": "retired" if x.get("gone") else ""} for x in got.values()], ["a Van Winkle library"] + ([f"{len(bad)} damaged lines left out"] if bad else []), []
    if path.lower().endswith(".zip"):
        raise Bad("this is a zip. Open it first (a Loopio backup asks for its password) and give the Excel file inside")
    f = files.read(path)
    if f is None or f.kind == "word":
        raise Bad("a library export has to be .xlsx, .csv or .json. Most tools offer Excel")
    out, seen, spare = [], [], []
    for s in f.sheets:
        R, W = s.size()
        for r in range(1, min(R, 30) + 1):
            at = collections.defaultdict(list)
            for c in range(1, W + 1):
                h = " ".join(s.get(r, c).replace("_", " ").split()).strip(" *:").lower()
                k = next((k for k, p in COLS if h and re.fullmatch(p, h)), None)
                if k and (k in ("also", "tags") or k not in at):
                    at[k].append(c)
            if "q" in at and len(at) > 1:
                seen += [(s, r, dict(at))]
                took = {c for L in at.values() for c in L}
                spare += [s.get(r, c) for c in range(1, W + 1) if c not in took and s.get(r, c) and any(s.get(k, c) for k in range(r + 1, R + 1))]
                break
    for s, r0, at in seen:
        for r in range(r0 + 1, s.size()[0] + 1):
            x = {k: "\n".join(v for c in L for v in [s.get(r, c)] if v) for k, L in at.items()}
            if x.get("q") or x.get("a"):
                out.append(x)
    return out, [f'{s.name}: ' + ", ".join(f'{s.get(r, c)}' for L in at.values() for c in L) for s, r, at in seen], list(dict.fromkeys(spare))


def merge(b, path):
    """Joins a second copy of this library that a sync program left: what was done in it is done here, too. False if it is another library."""
    try:
        good, bad, _ = lines(path)
    except FileNotFoundError:
        return False
    if any(e.get("twice") for e in good):
        raise Bad("that copy has two different answers with one number itself. Nothing was changed")
    if not good or not b.log or good[0] != b.log[0]:
        return False
    key = lambda e: json.dumps(e, sort_keys=True)
    have = collections.Counter(map(key, b.log))
    there = collections.Counter(map(key, good))
    n, moved, clash_ = collections.Counter(), {}, []
    mine = {e["id"] for e in b.log if not there[key(e)] and e["set"].keys() & {"a", "pick"}}  # answered anew here since the copies parted
    for e in good:
        if have[key(e)]:
            have[key(e)] -= 1
            continue
        i, kv, before = moved.get(e["id"], e["id"]), dict(e["set"]), len(b.new)
        if kv.get("drawn"):
            kv["drawn"] = {moved.get(k, k): v for k, v in kv["drawn"].items()}
        if "q" in kv:  # an answer that was first given in the copy
            what, i, old = add_item(b, kv.pop("q"), kv.pop("a"), kv.pop("pick", ""), kv.pop("source"), kv.pop("on"), **kv)
            moved[e["id"]] = i
            if what in ("changed", "older"):
                b.write(i, doubt=old["a"] if what == "changed" else e["set"]["a"])
                clash_.append(i)
            n[what if what == "new" else "changed"] += len(b.new) > before
            continue
        x, how = b.items[i], ""
        if "a" in kv or "pick" in kv:
            theirs, how = {**x, **kv}, "changed"
            if i in mine and gist(clash_text(theirs)) != gist(clash_text(x)):  # answered anew in both: the later one, and the other for a person to see
                clash_.append(i)
                kv = {"doubt": clash_text(theirs)} if kv.get("on", "") <= x["on"] else {**kv, "doubt": clash_text(x)}
        elif "on" in kv and kv["on"] < x["on"]:
            for k in ("on", "until", "by", "source"):
                kv.pop(k, None)
        if kv.get("gone") and i in mine:  # retired there, answered anew here: a person says which
            clash_.append(i)
            kv = {"doubt": f"(retired in the other copy: {kv['gone']})"}
            how = "changed"
        for k in ("also", "fine"):
            if k in kv:
                kv[k] = list(dict.fromkeys(x.get(k, []) + kv[k]))
        how = "retired" if kv.get("gone") else how or "checked or noted"
        b.write(i, **kv)
        n[how] += len(b.new) > before
    n = +n
    b.commit()
    print("Joined the other copy" + ("" if n else ". There was nothing new in it") + "".join(f", {v} {k}" for k, v in n.items()) + (f", {len(bad)} damaged lines left out" if bad else "") + ". It can be deleted now")
    for i in dict.fromkeys(clash_):
        x = b.items[i]
        print(f"TWO ANSWERS, one from each copy. Ask which is right: {i} {short(x['q'], 80)}\n   kept: {short(x['a'])}\n   the other: {short(x.get('doubt', ''))}")
    return True


def clash_text(x):
    return f"{x['pick']}. {x['a']}" if x.get("pick") and lean("", x["a"]) != lean(x["pick"]) else x["a"]


def import_(o):
    """Takes in a whole library from another tool, with its topics, other wordings and review dates."""
    b = Book(o.dir)
    if o.file.lower().endswith(".jsonl") and not o.look and merge(b, o.file):
        return
    L, cols, spare = table(o.file)
    if not L:
        raise Bad("no table with a Question column in here. If it is one filled-in questionnaire, use: learn")
    print("Columns used: " + "; ".join(cols))
    if spare:
        print(f"NOT BROUGHT IN: {', '.join(spare)}. If something in there matters, such as the language or an attached certificate, note it on the answer or keep the export")
    more = {}
    if o.dates:
        for x in table(o.dates)[0]:
            for k in (x.get("id"), same(untagged(x.get("q", "")))):
                if k:
                    more.setdefault(k, x)
        hits = 0
        for x in L:
            y = more.get(x.get("id")) if x.get("id") else None
            y = y if y and same(untagged(y.get("q", ""))) == same(untagged(x.get("q", ""))) else more.get(same(untagged(x.get("q", ""))))
            if y:
                hits += 1
                x.update({k: v for k, v in y.items() if v and not x.get(k)})
        print(f"Dates and owners found for {hits} of {len(L)}")
    if not any(x.get("a") for x in L):
        raise Bad("there are no answers in this file, only questions. In Loopio the library report has the dates and the backup has the answers: import the backup, with --dates for the report")
    read = {k: dates([x[k] for x in L if x.get(k)]) for k in ("on", "edited", "made", "until")}
    if any(v[1] for v in read.values()):
        print("NOTE: the dates could be read two ways and were taken as month/day/year. If that is wrong, change them in the file to 2026-01-31 style first")
    given = day(o.on)
    n, odd, got = collections.Counter(), [], []
    reviews = any(read["on"][0](x.get("on", "")) for x in L)
    for x in L:
        q, a = (re.sub(r"^'(?=[=+@]|-\D)", "", untagged(x.get(k, ""))) for k in "qa")  # a quote mark that keeps Excel from taking it for a formula
        pick = untagged(x.get("pick", ""))
        if re.search(r"archiv|reject|delet|inactive|draft|obsolete|retired|^only in", x.get("state", ""), re.I) or x.get("state", "").lower() in ("false", "no") :
            n["left out, archived, retired or draft"] += 1
            continue
        if not same(q) or not (a or pick):
            n["without a question or an answer"] += 1
            continue
        a = re.sub(r"\{\{ ?(?:company|account|organi[sz]ation|buyer|recipient)[ _.]?(?:name)? ?\}\}", "{customer}", a, flags=re.I)
        a = re.sub(r"\[(?:the )?(?:customer|client|prospect|company|issuer)(?:'s)?(?: name)?\]|\{\{? ?(?:customer|client|prospect|issuer)[ _.]?(?:name)? ?\}?\}|<(?:customer|client|prospect)(?: name)?>", "{customer}", a, flags=re.I)
        seen = read["on"][0](x.get("on", "")) or "" if reviews else given
        on = seen or next((d for k in (("made", "edited") if reviews else ("edited", "made")) for d in [read[k][0](x.get(k, ""))] if d), "")
        if not on:
            on = seen = given
        if not on:
            n["undated"] += 1
            continue
        until = read["until"][0](x.get("until", ""))
        if not seen:
            n["never reviewed" if reviews else "by the day it was last edited"] += 1
            until = min(on, str(today() - timedelta(1))) if reviews else until  # an edit is not a review
        also = [y for y in (untagged(z).strip() for z in re.split(r"\n|\s*\|\s*|;\s+", x.get("also", ""))) if same(y) and same(y) != same(q)]
        top = x.get("top", "").strip()
        topic = " / ".join(dict.fromkeys(v.strip() for k in ("top", "topic", "sub") for v in [x.get(k, "")] if v.strip() and not (k == "top" and x.get("topic", "").strip().startswith(top))))
        q, a, about = masked(b, q, a, b.names())
        got.append((q, a or pick, pick, min(on, str(today())), dict(src=x.get("source", ""), topic=topic, stack=top, about=x.get("about", "") or about, doubt=x.get("doubt", ""), also=also, by=x.get("by", ""), until=until, tags=x.get("tags", "").replace("\n", ", "), owner=x.get("owner", ""), note=untagged(x.get("note", "")))))
        if re.search(r"\[[^\]]{2,40}\]|\{(?!customer\})[^}]*\}|\bTBD\b|\bXX+\b", rich.bare(a)):
            odd.append(q)
    if n["undated"]:
        raise Bad(f"{many(n['undated'], 'answer')} have no date in this file. Say when they were last known to be true with --on, such as --on 2026-01. Nothing was saved")
    late = n.pop("by the day it was last edited", 0), n.pop("never reviewed", 0)
    if late[0]:
        print(f"NOTE: {'none' if late[0] == len(got) else late[0]} of these have a review date, so the day of the last edit was taken. If nobody checked them that day, import with --on instead")
    if late[1]:
        print(f"NEVER REVIEWED: {many(late[1], 'answer')} with no review date. They come in as out of date until someone checks them")
    if o.look:
        for q, a, p, on, m in got[:o.n]:
            print(f"\nQ {short(q, 200)}\nA {('[' + p + '] ') if p else ''}{laid(a, 400)}\n  {on}" + (f", {m['topic']}" if m["topic"] else "") + (f", {many(len(m['also']), 'other wording')}" if m["also"] else ""))
        print(f"\n{many(len(got), 'answer')} would come in" + "".join(f", {v} {k}" for k, v in n.items() if v) + ". Nothing saved yet")
        return
    c, clash = collections.Counter(), []
    for q, a, p, on, m in sorted(got, key=lambda g: g[3]):  # the newest last, so that it wins
        what, i, old = add_item(b, q, a, p, m["src"] or f"From {o.source}", on, **{k: v for k, v in m.items() if k not in ("also", "src", "doubt")})
        if m["doubt"]:
            b.write(i, doubt=m["doubt"])
        c["tie" if what == "changed" and on == old["on"] else what] += 1
        if what in ("changed", "older"):
            clash.append((i, old, a, on == old["on"]))
            if on == old["on"]:
                b.write(i, doubt=old["a"])
        if m["also"]:
            have = {same(y) for y in [b.items[i]["q"]] + b.items[i].get("also", [])}
            b.write(i, also=b.items[i].get("also", []) + [y for y in dict.fromkeys(m["also"]) if same(y) not in have])
    b.commit()
    print(f"Imported {c['new']} new, {c['same']} already known, {c['changed']} replaced by a later answer to the same question, {c['older']} older than what is here and left out" + (f", {c['tie']} with a second answer from the same day" if c["tie"] else "") + "".join(f", {v} {k}" for k, v in n.items() if v))
    both = list({same(x["q"]): x for x in b.live() if x.get("stack") and not x.get("about") for y in b.twins(x["q"]) if y.get("stack") not in (None, x["stack"]) and not y.get("about") and gist(y["a"]) != gist(x["a"])}.values())
    if both:
        print(f"{many(len(both), 'question')} have a different answer for each product or stack, and all were kept: " + "; ".join(f"{short(x['q'], 50)} ({', '.join(sorted({y['stack'] for y in b.twins(x['q']) if y.get('stack')}))})" for x in both[:4]))
    named_ = [x for x in b.live() if x.get("about")]
    if named_:
        print(f"{many(len(named_), 'answer')} hold a price, count, date or reference of one customer. The name was left in them, so they can't be sent to another: {', '.join(x['id'] for x in named_[:12])}{f' and {len(named_) - 12} more' if len(named_) > 12 else ''}")
    old = sum(b.stale(x) for x in b.live())
    if old:
        print(f"{old} in the library are out of date by now. See them with: upkeep")
    if odd:
        print(f"{many(len(odd), 'answer')} still have a blank such as [name] in them, and can't be used until someone fixes them: " + "; ".join(short(q, 50) for q in odd[:4]))
    for i, y, a, tie in clash[:12]:
        print(f"TWO ANSWERS{' FROM THE SAME DAY, ask which is right,' if tie else ', the newer one kept,'} {i} {short(y['q'], 80)}\n   kept: {short(b.items[i]['a'])}\n   not kept: {short(y['a'] if same(b.items[i]['a']) != same(y['a']) else a)}")
    if len(clash) > 12:
        print(f"and {len(clash) - 12} more")


def export_library(o):
    """The whole library as one Excel, CSV or JSON file, for any other tool."""
    b = Book(o.dir)
    L, dead = b.live(), [x for x in b.items.values() if x.get("gone")]
    if not L and not dead:
        raise Bad("the library is empty")
    here, only = {x["a"] for x in b.items.values()}, []
    for J in jobs(b):  # approved for one customer, and never kept
        for (n, name), q in zip(shelf(J).items(), J["questions"]):
            a = b.mask(q.get("answer") or q.get("pick", ""), J["customer"])
            if q["state"] == "approved" and a not in here:
                only.append({"id": f"{J['name']} #{n}", "q": b.mask(name, J["customer"]), "a": a, "pick": q.get("pick", ""), "by": q.get("by", ""), "on": q["on"], "source": f"Approved for {J['customer']}", "about": J["customer"], "state": "Only in this questionnaire, not in the library"})
    here = {gist(a) for a in here} if only else ()
    only = [x for x in only if gist(x["a"]) not in here]
    state = lambda x: x.get("state") or (f"Retired: {x['gone']}" if x.get("gone") else "Active")
    L = [(x, state(x), str(b.due(x))) for x in L + only + dead]
    rows_ = [[x["id"], x["q"], x["a"], x.get("pick", ""), "\n".join(x.get("also", [])), x.get("topic", ""), x.get("tags", ""), x.get("owner", ""), x.get("by", ""), x["on"], due, x.get("note", ""), x["source"], x.get("stack", ""), x.get("about", ""), how, x.get("doubt", "")] for x, how, due in L]
    ext = o.out.lower().rpartition(".")[2]
    if ext == "json":
        put(o.out, json.dumps([{"id": x["id"], "question": x["q"], "alternateQuestions": x.get("also", []), "answer": x["a"], "compliance": x.get("pick", ""), "stack": x.get("stack", ""), "category": x.get("topic", ""), "tags": [t.strip() for t in x.get("tags", "").split(",") if t.strip()], "owner": x.get("owner", ""), "lastReviewedBy": x.get("by", ""), "lastReviewedDate": x["on"], "expirationDate": due, "alertText": x.get("note", ""), "source": x["source"], "outOfDate": b.stale(x), "aboutCustomer": x.get("about", ""), "status": how, "otherAnswer": x.get("doubt", "")} for x, how, due in L], ensure_ascii=False, indent=1) + "\n")
    elif ext == "csv":
        f = io.StringIO(newline="")
        csv.writer(f).writerows([OUT] + [[("'" + v) if re.match(r"[=+@]|-\D", v) else v for v in r] for r in rows_])
        put(o.out, f.getvalue().encode("utf-8-sig"))
    elif ext == "xlsx":
        put(o.out, files.workbook("Library", f"{b.cfg['name']}: answer library", f"{many(len(L), 'answer')}, {today()}. Retired ones are at the end", OUT, rows_, [7, 44, 70, 12, 36, 22, 18, 18, 18, 13, 13, 24, 26, 16, 20, 24, 30], (), {}))
    else:
        raise Bad("--out has to end in .xlsx, .csv or .json")
    bare = [x["id"] for x, _, _ in L if b.leaks(x["q"] + "\n" + x["a"], "")]
    print(f"Wrote {o.out}: {many(len(L) - len(only) - len(dead), 'answer')} in use" + (f", {len(only)} approved for one customer and never kept" if only else "") + (f", {len(dead)} retired, marked so in the Status column" if dead else "") + ". It names customers: every Source says who an answer was sent to" + (f", and {many(len(bare), 'answer')} name one in the words ({', '.join(bare[:6])}{f' and {len(bare) - 6} more' if len(bare) > 6 else ''})" if bare else ", and in the answers known names are written as {customer}"))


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
    text = "\n\n".join(ps) + "\n"
    was = "\n\n".join(b.passages(i)) if i in b.docs else ""
    put(b.p("sources", i + ".txt"), text)
    b._pages = {}
    new = i not in b.docs
    b.docs[i] = {k: v for k, v in dict(title=title, on=on, until=day(o.until), text=gist_id(text)).items() if v}
    save(b.p("sources", "index.json"), b.docs)
    print(f"{i} {title}: {many(len(ps), 'passage')}, {'added' if new else 'replaced'}. Good until {b.due(b.docs[i])}. In an answer, cite the passage that says it, such as {i}:{min(2, len(ps))}")
    ripple(b, {i})
    echoes(b, was, text, set())


def add(o):
    b = Book(o.dir)
    if not o.by:
        raise Bad("say who gave this answer: --by \"Priya Nair\"")
    o.by = signed(b, o.by)
    if not same(o.q) or not o.a.strip():
        raise Bad("an answer needs a question and some words")
    if day(o.on) > str(today()):
        raise Bad("--on is in the future. Give the day it became true, and --until for the day it ends")
    what, i, old = add_item(b, o.q.strip(), rich.tidy(files.clean(o.a)).strip(), o.pick, o.source or f"{o.by} said", day(o.on), by=o.by, until=day(o.until))
    if what == "older":
        raise Bad(f"{i} is newer than that. It says: {short(old['a'])}")
    b.commit()
    print(f"{i} {what}" + (f". It was: {short(old['a'])}" if old else "") + (f". Already out of date: it was good until {b.due(b.items[i])}" if b.stale(b.items[i]) else ""))
    if o.note is not None and o.note != b.items[i].get("note", ""):
        b.write(i, note=o.note)
        b.commit()
    elif what == "changed" and b.items[i].get("note"):
        print(f"It still has this note, which may be about the old answer: {short(b.items[i]['note'], 200)}. To take it off: add again with --note \"\"")
    if what != "same":
        ripple(b, {i})
    if old and what == "changed":
        echoes(b, old["a"], b.items[i]["a"], {i})


def edit(o):
    b = Book(o.dir)
    lost = [i for i in o.id if i not in b.items]
    if lost:
        raise Bad(f"there is no {', '.join(lost)}")
    if o.what == "retire" and not o.why:
        raise Bad("say why: --why \"we stopped using this data center\"")
    if o.what == "fresh" and not o.by:
        raise Bad("say who checked it: --by \"Priya Nair\"")
    if o.what == "fresh":
        o.by = signed(b, o.by)
    for i in dict.fromkeys(o.id):
        if o.what == "retire":
            b.write(i, gone=o.why)
        elif o.what == "restore":
            b.write(i, gone="")
        elif o.what == "fresh":
            fresh(b, i, o.by, day(o.until) or "")
        else:
            for _, e in b.past[i]:
                print(e["at"], json.dumps({k: list(v) if k == "drawn" else v for k, v in e["set"].items()}, ensure_ascii=False))
    b.commit()
    ids = ", ".join(dict.fromkeys(o.id))
    if o.what == "retire":
        print(f"{ids} retired. It won't be used again, and stays in the history")
        ripple(b, set(o.id))
    elif o.what == "restore":
        print(f"{ids} is back")
    elif o.what == "fresh":
        print("\n".join(f"{i} checked by {o.by}, good until {b.due(b.items[i])}" for i in dict.fromkeys(o.id)))


def fresh(b, i, by, until):
    x = b.items[i]
    now = {k: v for k, _, v in b.moved(x)}  # still true beside what the source says today: watch it from there
    drawn = {k: v for k, v in {**(x.get("drawn") or {}), **{k: now[k] for k in now if k in (x.get("drawn") or {})}}.items() if v and not v.startswith("(retired")}
    b.write(i, on=str(today()), by=by, until=until, **{k: v for k, v in (("doubt", ""), ("drawn", drawn)) if x.get(k)})


def dismiss(o):
    """Two answers that look like a contradiction and aren't."""
    b = Book(o.dir)
    if not o.by:
        raise Bad("say who says both are right: --by \"Priya Nair\"")
    o.by = signed(b, o.by)
    x = next((b.items[i] for i in o.ids if i in b.items), None)
    y = next((i for i in o.ids if not x or i != x["id"]), None)
    if not x or not y or not b.says(y):
        raise Bad("give the two numbers upkeep shows, such as A12 D1:4. At least one has to be an answer")
    b.write(x["id"], fine=x.get("fine", []) + [clash.mark(sys.modules[__name__], b.items.get(y) or {"a": b.says(y)})], fine_by=o.by)
    b.commit()
    print(f"{x['id']} and {y} won't be shown as a contradiction again, unless one of them changes")


def show_source(b, i, exact=False, q=None, room=700):
    t, where, old, x = b.source(i)
    loose, part, exact = exact == "loose", exact == "part", exact is True
    tag = ("LOOSE, may have nothing to do with it, " if loose else "SHARES SOME WORDS, " if part else "") + ("SAME QUESTION, " if exact else "") + where + (f", checked by {x['by']}" if x and x.get("by") else "") + (f", for {x['stack']}" if x and x.get("stack") and len(b.twins(x["q"])) > 1 else "") + (f", ABOUT {x['about']} ONLY" if x and x.get("about") else "") + (", OUT OF DATE" if old else "")
    print(f"  {i} ({tag})")
    if x:
        if not exact:
            print(f"     Q {short(x['q'], 220)}")
            if q:
                w = turned(q, x["q"])
                if w:
                    print(f"     CAREFUL, not the same question: {w}")
        print(f"     A {('[' + x['pick'] + '] ') if x.get('pick') else ''}{laid(x['a'], room)}")
        if x.get("doubt"):
            print(f"     DOUBT there is another answer, and nobody has said which is right: {short(x['doubt'], 260)}")
        if x.get("note"):
            print(f"     NOTE {short(x['note'], 260)}")
    else:
        d, _, n = i.partition(":")
        h = b.under(d)[int(n) - 1]
        print("     " + (f"Under \"{short(h, 80)}\": " if h else "") + short(t, room))


def flipped(q, p):
    """Two questions where a yes to one is a no to the other: kept inside the US, stored outside it; allowed, prohibited."""
    ban = r"\b(?:prohibit|forbid|forbidden|disallow|banned|not (?:allowed|permitted))"
    return "outside" in turned(q, p) or bool(re.search(ban, q, re.I)) != bool(re.search(ban, p, re.I)) and len(set(words(q)) & set(words(p))) >= 2


def turned(q, p):
    """What makes two questions that look alike ask for opposite answers."""
    r, y = (set(re.findall(r"\w+", re.sub(r"\bif not\b|\bwhether or not\b|\bnot limited to\b", "", plainly(t)))) for t in (q, p))
    f, g = set(words(q)), set(words(p))
    if not f or not g or len(f & g) / min(len(f), len(g)) < .6:
        return ""
    for a, b in (("inside", "outside"), ("in", "outside"), ("within", "outside"), ("internal", "external"), ("before", "after"), ("minimum", "maximum"), ("least", "most"), ("with", "without")):
        for a, b in ((a, b), (b, a)):
            if a in r - y and b in y - r:
                return f"this one says {a}, that one {b}"
    w = (r ^ y) & {"not", "never", "without", "outside", "except", "unless", "cannot", "neither"}
    return f"only one of them says {', '.join(sorted(w))}" if w else ""


def at_odds(b, hits, q):
    """Two of the sources shown contradict each other, in one line."""
    ids = {i for i, _ in hits}
    for x, y, why in clash.Clashes(sys.modules[__name__], b, [b.items[i] for i in ids if i in b.items], docs={i.partition(":")[0] for i in ids}).pairs():
        if {x["id"], y["id"]} <= ids:
            return f"  THESE DISAGREE: {x['id']} and {y['id']}, {why}. Use the one that is in date and about what they ask, or ask a person"
    return ""


def find(o):
    b = Book(o.dir)
    if all(re.fullmatch(r"[AD]\d+(:\d+)?,?", x) for x in o.q):
        for i in o.q:
            show_source(b, i.strip(","), room=3000)
        return
    q = " ".join(o.q)
    hits = b.find(q, o.n)
    for i, e in hits:
        show_source(b, i, e, q, 3000)
    odd = at_odds(b, hits, q)
    if odd:
        print(odd)
    if not hits:
        print("Nothing in the library or the documents mentions this")
    elif len(hits) >= o.n:
        w = " ".join(map(shlex.quote, sorted(set(re.findall(r"[^\W_]{3,}", q)) - STOP)[:6]))
        print(f"The {o.n} best only. For every answer with these words: list {w}")


def list_(o):
    """Every question the library can answer, one line each, to match by meaning when the words differ."""
    b = Book(o.dir)
    L, about = b.live(), set(words(" ".join(getattr(o, "about", None) or [])))
    topic = (getattr(o, "topic", None) or "").lower()
    if about:
        L = b.rank(" ".join(o.about))
    if topic:
        L = [x for x in L if topic in x.get("topic", "").lower()]
    if len(L) > 400 and not about and not topic and not o.all:
        n = collections.Counter(x.get("topic") or "no topic" for x in L)
        print(f"{len(L)} answers. That is a lot to read at once, so here are the topics. Then: list --topic {shlex.quote(n.most_common(1)[0][0][:40].strip())}, or list with a few words the answer might use, or list --all")
        for t, k in n.most_common(80):
            print(f"  {k:4} {short(t, 90)}")
        L = []
    after = getattr(o, "after", None)
    if after and about:
        L = L[[x["id"] for x in L].index(after) + 1:] if after in [x["id"] for x in L] else L
    elif after:
        L = [x for x in L if int(x["id"][1:]) > int(re.sub(r"\D", "", after) or 0)]
    size = 0
    for k, x in enumerate(L):
        l = f"{x['id']} {short(x['q'], 110)}" + (f" [{short(x['pick'], 14)}]" if x.get("pick") else "") + (" (OUT OF DATE)" if b.stale(x) else "")
        size += len(l) + 1
        if size > PAGE - 2500 and not o.full:
            print(f"MORE: {len(L) - k} not shown yet. Go on with: list --after {L[k - 1]['id']}" + (f" --topic {shlex.quote(o.topic)}" if topic else "") + (" " + " ".join(map(shlex.quote, o.about)) if about else ""))
            return
        print(l)
    if about or topic:
        print(f"{many(len(L), 'answer')}" + (", best match first. The whole answer: find A12 A40" if about else ""))
        return
    for i, d in b.docs.items():
        print(f"{i} document: {d['title']}, {many(len(b.passages(i)), 'passage')}" + (" (OUT OF DATE)" if b.stale(d) else ""))


def whose(x):
    return x.get("owner") or x.get("by") or "nobody"


def used(b):
    """How many questionnaires each answer went into."""
    return collections.Counter(i for J in jobs(b) for i in {i for q in J["questions"] for i in q.get("from", [])})


def upkeep(o):
    b = Book(o.dir)
    me = (getattr(o, "owner", None) or "").lower()
    his = lambda x: not me or me in whose(x).lower() or bool(x.get("doc"))
    L = [x for x in b.live() if his(x)]
    if me and not L:
        raise Bad(f"no answer belongs to {o.owner}. There is: " + ", ".join(k for k, _ in collections.Counter(whose(x) for x in b.live()).most_common(20)))
    n = used(b)
    old = sorted((x for x in L if b.stale(x)), key=lambda x: (-n[x["id"]], b.due(x)))
    soon = [x for x in L if not b.stale(x) and b.due(x) <= str(today() + timedelta(45))]
    c = [p for p in b.clashes() if any(his(x) and not x.get("doc") for x in p[:2])]
    twice = [p for p in b.clashing().twice if any(his(x) for x in p)]
    dd = [(i, d) for i, d in b.docs.items() if b.stale(d)]
    moved = [(x, m) for x in L if x.get("drawn") for m in [b.moved(x)] if m]
    print(f"{many(len(L), 'answer')}" + (f" of {o.owner}" if me else "") + f", {many(len(b.docs), 'document')}. {len(old)} out of date, {len(soon)} due within 45 days, {many(len(c) + sum(bool(x.get('doubt')) for x in L), 'pair')} found that disagree (by number, date and yes or no: other contradictions aren't found)")
    who = collections.Counter(whose(x) for x in old + soon)
    if len(who) > 1:
        print("Out of date or due soon, by person: " + ", ".join(f"{k} {v}" for k, v in who.most_common(12)) + ". One person's: upkeep --owner \"name\", and a file for them to check: sheet library \"name\"")
    if len(c) > o.n:
        print(f"Showing {o.n} of them. All: upkeep --n {len(c)}")
    for x, y, why in c[:o.n]:
        print(f"DISAGREE {why}\n  {x['id']} {x['on']} {short(x['q'], 80)}: {short(x['a'], 90)}\n  {y['id']} {y['on']} {short(y['q'], 80)}: {short(y['a'], 90)}")
    if c:
        print("  If a pair is right as it is: dismiss A1 A2 --by \"name\"")
    for x, m in moved[:o.n]:
        print(f"ITS SOURCE CHANGED {x['id']} {short(x['q'], 80)}: {short(x['a'], 90)}\n   {change(m[0])}")
    for J in jobs(b):
        k = [f"#{q['n']}" for q in J["questions"] if not J.get("sent") and shaky(b, q)]
        if k:
            print(f"OPEN QUESTIONNAIRE {J['name']} rests on something that has changed at {' '.join(k)}. See: status {shlex.quote(J['name'])}")
    for x in L:
        if x.get("doubt"):
            print(f"TWO ANSWERS {x['id']} {short(x['q'], 80)}\n   kept: {short(x['a'], 90)}\n   the other: {short(x['doubt'], 90)}\n   Settle it with: fresh {x['id']} if the kept one is right, or add")
    for x, y in twice[:o.n]:
        print(f"THE SAME TWICE {x['id']} {short(x['q'], 80)} and {y['id']} {short(y['q'], 80)}. Retire one, or it will be missed when the other changes")
    lean_ = sum(len(x["a"]) < 160 and bool(re.search(r"\b(see|refer to|described in|documented in) (section|the |our |attached|appendix|policy)", x["a"], re.I)) for x in L)
    if lean_ > 4:
        print(f"THIN: {lean_} answers mostly point to another document. Add that document with: doc, so there is something to say")
    for i, d in dd:
        print(f"OLD DOCUMENT {i} {d['title']}, {d['on']}, was good until {b.due(d)}")
    often = lambda x: f", used in {many(n[x['id']], 'questionnaire')}" if n[x["id"]] else ""
    for x in old[:o.n]:
        print(f"OUT OF DATE {x['id']} since {b.due(x)}{often(x)}: {short(x['q'], 80)}")
    for x in soon[:o.n]:
        print(f"SOON {x['id']} on {b.due(x)}{often(x)}: {short(x['q'], 80)}")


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
    J = load(os.path.join(d, "job.json"))
    b.who, b.replies = J["customer"], {f"R{q['n']}": q["reply"] for q in J["questions"] if q.get("reply")}
    return d, J


def jobs(b):
    """Every questionnaire that can be opened."""
    j = b.p("jobs")
    for x in sorted(os.listdir(j)) if os.path.isdir(j) else []:
        try:
            J = load(os.path.join(j, x, "job.json"))
        except (Bad, NotADirectoryError):
            continue
        if J:
            yield J


# --- approvals, and what happens to them when the facts change ---

def seal(q):
    """What an approval is an approval of: these very words."""
    return hashlib.sha256("\0".join([q.get("pick", ""), q.get("answer", ""), json.dumps(q.get("extra") or {}, sort_keys=True)]).encode("utf-8", "replace")).hexdigest()[:32]


def approved(b, q, by, on=None):
    q.update(state="approved", by=by, on=on or str(today()), seal=seal(q), seq=len(b.log), drawn=b.drawn(q.get("from", [])))


def change(m):
    i, was, now = m
    if now.startswith("(retired"):
        return f"{i} was {now[1:-1]}"
    return f"{i} has changed. " + (f'It said "{short(was, 160)}" ' if was else "") + (f'{"and" if was else "It"} now says "{short(now, 160)}"' if now else "and that is no longer in the document")


def shaky(b, q):
    """Why an answer can't go out as it stands, though it was drafted or approved."""
    if q["state"] not in ("draft", "check", "approved"):
        return []
    return ([f"the words are not the ones {q.get('by')} approved"] if q["state"] == "approved" and q.get("seal") not in (None, seal(q)) else []) + [change(m) for m in b.moved(q)]


def ripple(b, ids):
    """After a change: the answers and questionnaires that rest on what was changed."""
    hit = lambda x: [m for m in b.moved(x) if m[0].partition(":")[0] in ids]
    L = [(x, hit(x)) for x in b.live() if x["id"] not in ids and x.get("drawn")]
    for x, m in L:
        if m:
            print(f"RESTS ON IT {x['id']} {short(x['q'], 80)}: {short(x['a'], 110)}\n   {change(m[0])}. If it is still true: fresh {x['id']}. If not: add")
    for J in jobs(b):
        n = [f"#{q['n']}" for q in J["questions"] if q["state"] in ("draft", "check", "approved") and hit(q)]
        if n:
            print(f"{'ALREADY SENT with the old words' if J.get('sent') else 'RESTS ON IT'} {J['name']} ({J['customer']}): {' '.join(n)}" + ("" if J.get("sent") else f". See: status {shlex.quote(J['name'])}"))
    if len(b.items) > 1500:
        print("To see which other answers now say something else: upkeep")
        return
    for x, y, why in b.clashes():
        if {x["id"].partition(":")[0], y["id"].partition(":")[0]} & ids:
            print(f"DISAGREES, {why}\n   {x['id']} {short(x['q'], 70)}: {short(x['a'], 110)}\n   {y['id']} {short(y['q'], 70)}: {short(y['a'], 110)}")


def second(b, J):
    """Compares a new questionnaire with the last one from this customer, and uses again what was approved then and is still true. Returns what to say."""
    best, now = None, shelf(J)
    for K in jobs(b):
        if K["name"] != J["name"] and K["customer"].lower() == J["customer"].lower() and K["questions"]:
            old = {same(v): k for k, v in shelf(K).items()}
            hit = sum(same(v) in old for v in now.values())
            if hit * 3 >= min(len(now), len(old)) and (not best or (K.get("sent") or K["opened"]) >= (best[0].get("sent") or best[0]["opened"])):
                best = K, old
    if not best:
        return []
    K, old = best
    was, left = {q["n"]: q for q in K["questions"]}, dict(old)
    new = []
    for q in J["questions"]:
        k = left.pop(same(now[q["n"]]), None)
        if k:
            q["before"] = [K["name"], k]
        else:
            new.append(q)
    rest = [was[k] for k in left.values()]
    pairs = sorted(((len(x & y) / len(x | y), i, j) for i, j in near([set(words(q["q"])) for q in rest + new], .5) if i < len(rest) <= j for x, y in [(set(words(rest[i]["q"])), set(words(new[j - len(rest)]["q"])))]), reverse=True)
    pairs += [(0, i, len(rest) + j) for j, q in enumerate(new) if q.get("id") for i, k in enumerate(rest) if k.get("id") == q["id"] and set(words(k["q"])) & set(words(q["q"]))]
    changed, gone = {}, set()
    for _, i, j in pairs:
        if i not in gone and j not in changed:
            gone.add(i)
            changed[j] = i
            new[j - len(rest)]["before"] = [K["name"], rest[i]["n"]]
    used_, b.who = 0, J["customer"]
    for q in J["questions"]:
        k = was.get((q.get("before") or [0, 0])[1])
        if not k or q in new or k["state"] != "approved" or q["state"] != "open" or shaky(b, k):
            continue
        mine, src = [], [f"R{q['n']}" if i == f"R{k['n']}" else i for i in k["from"]]
        if k.get("reply"):
            b.replies[f"R{q['n']}"] = k["reply"]
        res = check(b, J, q, {"n": q["n"], "pick": k.get("pick", "") if q.get("choice") or J["kind"] == "list" else "", "answer": k.get("answer", ""), "from": src, "more": {c: v for o_, v in (k.get("extra") or {}).items() for c, m in (q.get("more") or {}).items() if m["head"] == ((k.get("more") or {}).get(o_) or {}).get("head")}}, mine)
        if mine:
            continue
        res["far"] = ""  # someone saw that it fits when they approved it
        q.update({x: v for x, v in res.items() if v}, drawn=b.drawn(src), **({"reply": k["reply"]} if k.get("reply") else {}))
        used_ += 1
    nums_ = lambda L: " ".join(f"#{q['n']}" for q in L[:20]) + (f" and {len(L) - 20} more" if len(L) > 20 else "")
    diff = [new[j - len(rest)] for j in sorted(changed)]
    fresh_ = [q for q in new if not q.get("before")]
    out = [f"THEY SENT ONE BEFORE, {K['name']}" + (f", answered {K['sent']}" if K.get("sent") else "") + f": {len(now) - len(new)} questions are the same, {len(diff)} changed, {len(fresh_)} new, {len(rest) - len(gone)} gone. {many(used_, 'answer')} approved then and still true {'is' if used_ == 1 else 'are'} drafted here again"]
    if fresh_:
        out.append(f"  New: {nums_(fresh_)}")
    if diff:
        out.append(f"  Changed: {nums_(diff)}")
        out += [f"    #{q['n']} was: {short(was[q['before'][1]]['q'], 120)}\n       now: {short(q['q'], 120)}" for q in diff[:8]]
    return out


def told_before(b, J):
    """Answers that say something else than this customer was told in an earlier questionnaire: [(question, which one, when, what it said)]"""
    old, out = {}, []
    if any(q.get("before") for q in J["questions"]):
        old = {K["name"]: ({q["n"]: q for q in K["questions"]}, K) for K in jobs(b)}
    for q in J["questions"]:
        if q["state"] not in ("draft", "check", "approved") or not q.get("before") or q["before"][0] not in old:
            continue
        L, K = old[q["before"][0]]
        k = L.get(q["before"][1])
        if not k or k["state"] != "approved":
            continue
        says = lambda x: lean(x.get("pick"), x.get("answer"))
        num = lambda x: {i for i in facts(x.get("answer", "")) if i[0].isdigit() or i.startswith("every ")}
        if says(q) and says(k) and says(q) != says(k) or num(q) - num(k) and num(k) - num(q):
            out.append((q, K["name"], K.get("sent") or k.get("on", ""), (f"[{k['pick']}] " if k.get("pick") else "") + short(k.get("answer", ""), 160)))
    return out


def stood(qs):
    """What was found in the answer cells, so that the form's own text isn't taken for an answer."""
    L = [q for q in qs if q.get("state") == "theirs" and not q.get("locked")]
    if L:
        print("What stood there already. If any of this is the form's own text and not an answer, use --over:")
        for q in L[:5]:
            print(f"  #{q['n']} {short(q['q'], 50)}: \"{short(q['had'], 60)}\"")
        if len(L) > 5:
            print(f"  and {len(L) - 5} more")


def not_read(f, qs):
    left = unread(f, {(q["sheet"], *q[k]) for q in qs for k in ("choice", "text") if q.get(k)}) if f else []
    if left:
        print(f"NOT READ, and still empty in their file: {'; '.join(left[:12])}{f' and {len(left) - 12} more' if len(left) > 12 else ''}. Fill these in by hand, or take them with --map")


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
            qs.append({"id": str(x.get("id", "")), "section": " ".join(str(x.get("section") or "").split()), "q": x["q"].strip(), "options": x.get("options"), "limit": x.get("limit") or limit(x["q"])})
        if any(q["limit"] and not (isinstance(q["limit"], list) and len(q["limit"]) == 2) for q in qs):
            raise Bad('a limit looks like [500, "char"] or [200, "word"]')
    else:
        plan = survey(f, o.map)
        print("Found:")
        report(f, plan)
        qs = []
        for s, m, L in plan:
            for r, num, head, q, at in L:
                x = {"id": num, "section": head or (s.name if len(f.sheets) > 1 and f.kind == "excel" else ""), "q": q, "sheet": s.name, "row": r, "options": None, "limit": limit(q)}
                taken = 0
                for k, h in extras(s, m).items():
                    if (r, files.col(k)) not in s.formulas and not s.get(r, files.col(k)) and s.home(r, files.col(k)) == (r, files.col(k)):
                        x.setdefault("more", {})[k] = {"head": h, "options": s.options(r, files.col(k))}
                shut = [k for k in at if s.home(*at[k]) in s.formulas]
                for k in ("choice", "text"):
                    if k not in at or k in shut and len(shut) < len(at):  # a formula fills one of them in: the other is still ours
                        continue
                    if k == "choice":  # there, only the boxes count
                        spot = s.home(*at[k]) if s.name != "Text" else at[k]
                        have = s.get(*spot)
                        have = files.ticked(have) if files.TICKED.search(have) or files.BOXED.search(have) else "" if files.PLACEHOLDER.fullmatch(have) else have
                    else:
                        spot, have = stands(s, at[k])
                    x[k] = list(spot)
                    if have:
                        taken += 1
                        x["had"] = have
                    full = s.get(*spot)
                    if s.name != "Text" and files.BOXED.search(full) and not s.options(*spot) and not have:
                        x["boxes"] = full
                    if k in shut:
                        x["locked"] = "the answer cell holds a formula"
                    x["limit"] = x["limit"] or limit(full if spot[1] <= files.IN else s.get(spot[0], spot[1] - files.IN)) or (limit(s.get(spot[0], spot[1] - 1)) if m.get("pairs") else None)
                    op = s.options(*spot)
                    if op is not None and k == "choice":
                        x["options"] = op
                    elif k == "choice":
                        x["hint"] = named_picks(s, m, spot[1]) or heading_picks(full)
                if x.get("locked"):
                    x.update(state="theirs", had=x.get("had") or "a formula fills this in")
                if (taken or x.get("locked")) and not (o.over and not x.get("locked")):
                    x["state"] = "theirs"
                qs.append(x)
        same_ = collections.Counter((q["section"], q["q"]) for q in qs)
        many_ = {k for k, n in same_.items() if n > 1 and len({q["sheet"] for q in qs if (q["section"], q["q"]) == k}) > 1}
        for q in qs:  # "Contact name" in each of three tables
            if (q["section"], q["q"]) in many_:
                q["section"] = f"{q['section']}, {q['sheet']}".strip(", ")
        if f.kind == "word":
            qs.sort(key=lambda x: f.place(*(["Text", x["row"], 1] if x["sheet"] == "Text" else [x["sheet"], *x[next(k for k in ("text", "choice") if k in x)]])))
        if not qs:
            raise Bad("no questions found. Look at the file with: look <file>, then say where they are with --map \"Sheet:q=B,choice=C,text=D,rows=5-80\"")
        asked = {q["q"] for q in qs}
        for t in {s.get(r, c) for s in f.sheets for r in range(1, s.size()[0] + 1) for c in range(1, s.size()[1] + 1)}:
            if t and t not in asked and limit(t) and not o.limit:
                print(f"THEIR RULE: {short(t, 240)}\n  If that is for every answer, open it with --limit \"{limit(t)[0]} {limit(t)[1]}\"")
        spots = collections.Counter((q["sheet"], *q[k]) for q in qs for k in ("choice", "text") if q.get(k))
        if any(n > 1 for n in spots.values()):
            print("NOTE: some questions share one answer cell (merged). Their answers go in it together, each with its number")
    for g in {q.get("sheet") for q in qs}:
        L = [q for q in qs if q.get("sheet") == g]
        for q, up in zip(L, parents([(q["section"], q["q"]) for q in L])):
            q["after"] = up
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
        stood([dict(q, n=n) for n, q in enumerate(qs, 1)])
        not_read(f, qs)
        print("Nothing opened yet")
        return
    name = slug(o.name or bid.waiting(b, o.customer) or f"{real(o.customer)} {today():%Y-%m}")
    d = b.p("jobs", name)
    was = load(os.path.join(d, "job.json"))
    if was and (was["questions"] or was["customer"] != o.customer):
        raise Bad(f"there is already a questionnaire called {name}. Give this one its own --name")
    os.makedirs(d, exist_ok=True)
    b.customer(o.customer, o.alias or [])
    J = {"name": name, "customer": o.customer, "due": day(o.due) or (was or {}).get("due"), "opened": str(today()), "file": os.path.basename(o.file), "kind": f.kind if f else "list", "questions": []}
    if f:
        shutil.copyfile(o.file, os.path.join(d, J["file"]))
    for n, q in enumerate(qs, 1):
        J["questions"].append({**{k: v for k, v in q.items() if v or k == "q" or k == "options" and v == []}, "n": n, "state": q.get("state", "open")})
    again = second(b, J)
    save(os.path.join(d, "job.json"), J)
    bid.line(d, J)
    had = sum(q["state"] == "theirs" for q in J["questions"])
    print(f"Opened {name}: {many(len(qs), 'question')}" + (f", {had} already filled in by them and left alone (--over to answer those too)" if had else ""))
    stood(J["questions"])
    for x in again:
        print(x)
    lim = sum(bool(q.get("limit")) for q in J["questions"])
    blind = [q["n"] for q in J["questions"] if q.get("options") == []]
    if lim:
        print(f"{many(lim, 'question')} with a length limit, which will be enforced")
    if any(q.get("boxes") for q in J["questions"]):
        print(f"NOTE: {sum(bool(q.get('boxes')) for q in J['questions'])} have boxes to tick inside the answer. Write the whole cell again, with ☒ in place of the right ☐")
    if blind:
        print(f"NOTE: the choices of {many(len(blind), 'dropdown')} can't be read from the file: {', '.join('#' + str(n) for n in blind[:12])}{' and more' if len(blind) > 12 else ''}. A pick there is not checked, so ask the user what the dropdown offers in Excel")
    not_read(f, J["questions"])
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


def fresh_same(b, q, name):
    """An answer that can be used again as it is: same question, in date, and nothing disagrees with it."""
    if follows(q["q"]) and not q.get("after"):
        return None
    for x in b.twins(name):
        if b.stale(x) or x.get("doubt"):
            continue
        pick, text = x.get("pick", ""), x["a"]
        op = q.get("options")
        if op == [] or q.get("boxes") or q.get("locked"):
            return None
        if op:
            pick = next((v for v in op if v.lower() == (pick or "").lower()), None) or next((v for v in op if lean(v) and lean(v) == lean(pick, text)), None)
            if not pick or sum(lean(v) == lean(pick) for v in op) > 1 and pick.lower() != (x.get("pick") or "").lower():
                if not no_pick(q):
                    return None
                pick = ""
        elif q.get("choice"):
            pick = pick or {"yes": "Yes", "no": "No", "na": "N/A"}.get(lean("", text), "")
            if not pick and not no_pick(q):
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


def for_a_person(b, J, x):
    """Why an answer in date can't go out again as it is."""
    end, l = passed(x["a"]), theirs_only(x)
    if end:
        return f"{x['id']} speaks of {end}, which has passed"
    if l and x["source"] != f"Sent to {J['customer']}":
        return f"{x['id']} may be true only for the customer it was written for: \"{short(b.mask_all(l), 100)}\""
    return ""


def under_another(x, q):
    """"Describe your testing process" means one thing under Hosting and another under Software."""
    a, b = x.get("topic", ""), q.get("section", "")
    n = set(words(q["q"])) - set(words("process policy procedure approach plan program method practice control standard schedule methodology"))
    if len(n) < 2 and set(words(a)) and set(words(b)) and not set(words(a)) & set(words(b)) and not n & set(words(a + " " + b)):
        return f"{x['id']} was asked under \"{short(a, 50)}\", this is under \"{short(b, 50)}\". Is it about the same thing?"
    return ""


def check(b, J, q, d, bad):
    """Checks one draft. Adds to bad what has to be fixed, returns what a person should look at."""
    n, flags = q["n"], []
    kept, pick = rich.tidy(files.clean(d.get("answer") or "")).strip(), str(d.get("pick") or "").strip()
    kept = named(kept, J["customer"])  # with its lists, bold and links
    a = rich.bare(kept)
    src = d.get("from") or []
    src = [src] if isinstance(src, str) else src
    if not a and not pick:
        bad.append(f"{n}: no answer. If nobody knows, use {{\"n\": {n}, \"ask\": \"who\", \"why\": \"what is missing\"}}")
        return None
    if not src:
        bad.append(f"{n}: no source. An answer comes from the library, a document or a person")
        return None
    texts, items, came, pages = [], [], [], []
    for i in src:
        try:
            t, where, old, x = b.source(str(i))
        except Bad as e:
            bad.append(f"{n}: {e}")
            return None
        texts.append(rich.bare(named(t, J["customer"])))
        pages += rich.links(t) + re.findall(r"(?:https?://|mailto:)[^\s()<>\"]+", t)
        if x and x.get("about") and J["customer"] not in x["about"].split(", "):
            flags.append(f"{i} is about one customer, {x['about']}, and not about this one")
        came.append(x)
        if x and str(i) != "new" and theirs_only(x) and x["source"] != f"Sent to {J['customer']}" and len(set(words(a)) & set(words(theirs_only(x)))) > len(set(words(theirs_only(x)))) / 2:
            flags.append(for_a_person(b, J, dict(x, a=theirs_only(x))))
        if x:
            items.append(x)
        if old:
            flags.append(f"{i} is out of date")
        if x and x.get("doubt"):
            flags.append(f"{i} was imported with a second answer from the same day: {short(x['doubt'], 160)}")
        if x and x.get("note"):
            flags.append(f"{i} comes with a note: {short(x['note'], 200)}")
    free = {k: rich.bare(files.clean(v)).strip() for k, v in (d.get("more") or {}).items() if not ((q.get("more") or {}).get(k) or {}).get("options")}
    chosen = any(v.lower() == pick.lower() for v in q.get("options") or q.get("hint") or [])
    ours = "\n".join(x for x in ([pick] if not chosen and pick.lower() not in MILD else []) + [a] if x)
    whose, asks = f"{b.cfg['name']} {J['customer']}", canon(q["q"])
    # a fact that only the source's question holds: "Do you hold ISO 27001?" "No."
    proof = [t if not x or lean(x.get("pick"), x["a"]) == "yes" or not re.match(VERB, x["q"].strip().lower()) else named(f"{x.get('pick', '')}\n{x['a']}", J["customer"]) for t, x in zip(texts, came)] + [whose]
    no, loose = unproven(ours, proof), []
    only = [x for x in no if x not in unproven(ours, texts + [whose])] if no else []
    near_by = lambda x: next((l for l in sentences(canon(ours)) if x.lower() in l.lower()), "")
    for x in list(no):
        l, held = near_by(x), x.lower() in asks.lower()
        # "every quarter, not monthly" may repeat what they asked for, to say it isn't so
        if held and re.search(r"\b(?:not|rather than|instead of) (?:every |within |in |the |a )?" + re.escape(x), l, re.I) and canon(ours).lower().count(x.lower()) == 1:
            no.remove(x)
        elif x in PLAIN and (held or set(words(x)) <= set(words(" ".join(texts)))):
            no.remove(x)
        elif x in only:
            no.remove(x)
            if not re.search(NOT, l, re.I) and lean(pick, ours) != "no":
                flags.append(f"{said(x)} is only in the question behind {', '.join(map(str, src))}, not in the answer to it")
        elif x in PLAIN:
            no.remove(x)
            loose.append(x)
        elif held and (lean(pick, ours) == "no" or re.search(NOT + r"|\b(?:than|beyond|exceeds?|you (?:ask|require|need)|your (?:requirement|limit))\b", l, re.I)):
            no.remove(x)
            flags.append(f"{said(x)} comes from their question, the source doesn't mention it")
        elif re.match(r"\d+ " + UNIT, x) and any(int(p) + int(r) == int(x.split()[0]) for p, r in itertools.combinations(re.findall(r"\b(\d+) " + x.split()[1] + r"s?\b", " ".join(map(canon, texts)) , re.I), 2) if {p, r} <= set(re.findall(r"\d+", ours))):
            no.remove(x)
            flags.append(f"{said(x)} was worked out, no source says it")
    if no:
        bad.append(f"{n}: not in {', '.join(map(str, src))}: {re.sub(r'(?<=[$€£])[0-9]{4,}', lambda m: f'{int(m[0]):,}', said(', '.join(no)))}")
    made = [u for v in [kept, *map(str, (d.get("more") or {}).values())] for u in rich.links(v) if u.rstrip("/.,;") not in {x.rstrip("/.,;") for x in pages} and re.sub("(?i)^mailto:", "", u) not in "\n".join(texts)]
    known_ = "\n".join([*texts, *pages, q["q"]]).lower()
    made += [u for u in rich.typed("\n".join([a, *free.values()])) if u.rstrip("/").lower() not in known_ and u not in made]
    if made:
        bad.append(f"{n}: leads to {', '.join(made[:3])}, which isn't in {', '.join(map(str, src))}")
    if rich.astray(kept):
        flags.append(f"a link shows one address and leads to another: {rich.astray(kept)[0]}")
    if "**" in a:
        flags.append("has stars that aren't bold, and the customer would see them")
    if loose:
        flags.append(f"{', '.join(loose)} isn't in the source by that name")
    if ours:
        flags += doubts(ours, texts, q["q"], whose + " " + " ".join(p["name"] for p in b.cfg.get("people", []) if p["name"] in " ".join(texts)))
    if passed(ours):
        flags.append(f"speaks of {passed(ours)}, which has passed")
    if pick and a and {lean(pick), lean("", a)} == {"yes", "no"}:
        flags.append(f"the pick says {pick}, the words say {lean('', a)}")
    if q.get("options"):
        hit = next((v for v in q["options"] if v.lower() == pick.lower()), None)
        if not hit and (pick or not a or not no_pick(q) and not d.get("ask")):
            bad.append(f"{n}: pick has to be one of: {' / '.join(q['options'])}")
        pick = hit or pick
    elif q.get("choice") and not pick and not (a and (no_pick(q) or d.get("ask"))):
        bad.append(f"{n}: this one needs a pick, such as Yes or No")
    elif pick and not q.get("choice") and J["kind"] != "list":
        bad.append(f"{n}: there is nowhere to put a pick. Say it in the answer")
    if a and not q.get("text") and J["kind"] != "list":
        bad.append(f"{n}: there is only a pick here, no room for text. Put the caveat in note")
    if q.get("text") and not a and not q.get("choice"):
        bad.append(f"{n}: no answer text")
    if q.get("limit"):
        m, u = q["limit"]
        size = rich.flat(kept) if J["kind"] in ("excel", "csv") else a
        size = len(size.split()) if u.startswith("word") else len(size)
        if size > m:
            bad.append(f"{n}: {size} {u}s, the limit is {m}")
    every = "\n".join([ours, *free.values()])
    every += "\n" + re.sub(r"\*+", "", every) if "*" in every else ""  # a name with stars in the middle is still that name
    leak = b.leaks(every, J["customer"])
    leak += sorted({c for c, L in b.names().items() if c != J["customer"] and c not in leak and c not in b.cfg.get("may_name", []) for x in L if any(leads(u, x) for u in rich.links(kept))})
    if leak:
        bad.append(f"{n}: names another customer: {', '.join(leak)}. If they agreed to be named, as a reference, add them to may_name: config may_name")
    for w in b.leaks(every, J["customer"], sure=False):
        if w not in leak:
            flags.append(f"may name another customer, {w}, unless that is just the word")
    for w in b.cfg.get("never", []):
        if re.search(r"(?<!\w)" + r"\s+".join(map(re.escape, fold(w)[0].split())) + r"(?!\w)", fold(every)[0], re.I):
            bad.append(f"{n}: says \"{w}\", which is on the never-say list")
    gap = next((m[0] for m in re.finditer(r"\[[^\]]*\]|\{[^}]*\}|\bTBD\b|\bTBC\b|\bXX+\b|lorem ipsum", a) if not re.fullmatch(r"\[\d{1,3}\]", m[0])), "")
    if gap:
        bad.append(f"{n}: still has a blank to fill in it, {short(gap, 40)}" + (". If that is no blank, use round brackets" if gap[0] == "[" else ""))
    me = lean(pick, a)
    for x in items:
        it = lean(x.get("pick"), x["a"])
        if any(same(s) == same(whole(q)) for s in [x["q"]] + x.get("also", [])):
            if me and it and me != it:
                flags.append(f"{x['id']} said {it} to this same question")
        elif me and me == it and me in ("yes", "no") and x is items[0] and flipped(q["q"], x["q"]):
            flags.append(f"{x['id']} says {it} to the opposite question, \"{short(x['q'], 100)}\", so this is probably {'no' if me == 'yes' else 'yes'}")
        elif me and it and {me, it} == {"yes", "no"} and x is items[0] and pick and x.get("pick") and not flipped(q["q"], x["q"]) and not (me == "no" and limited(f"{q['q']} {a}", [x["a"]])):
            flags.append(f"{x['id']} says {it} and this says {me}. Right only if they ask it the other way round")
        els = b.against(x) if x["id"] in b.items and x is items[0] else []
        if els:
            flags.append(f"{x['id']} is contradicted by {', '.join(els[:3])}{f' and {len(els) - 3} more' if len(els) > 3 else ''}, which answer{'s' if len(els) == 1 else ''} nearly the same question")
    if a and not all(same(a) == same(named(x["a"], J["customer"])) for x in items[:1]):
        mine, theirs = set(words(canon(a))) - {"yes", "no", "not"}, set(words(canon(" ".join([*texts, q["q"]]))))
        if len(mine) >= 6 and len(mine - theirs) / len(mine) > .6:
            flags.append("mostly words that aren't in the source")
    if POINTS.fullmatch(a) or re.search(r"\b(same as|as|see) (above|below)\b", a, re.I):
        flags.append("points at another answer that may not be next to it here")
    far = ""
    known = "new" in map(str, src) or any(same(t) == same(whole(q)) for x in items for t in [x["q"]] + x.get("also", []))
    if not known and not {i for i, e in b.find(whole(q), 6) if e in (True, False)} & set(map(str, src)):
        far = next((f"{i} answers \"{b.items[i]['q']}\"" if i in b.items else f"{i} is from {b.source(i)[1]}" for i in map(str, src) if i != "new"), "")
    more = {}
    for k, v in (d.get("more") or {}).items():
        slot = (q.get("more") or {}).get(k)
        v = files.clean(v).strip()
        if not slot:
            bad.append(f"{n}: there is no column {k} to fill here")
        elif slot["options"] and v not in slot["options"]:
            bad.append(f"{n}: {k} has to be one of: {' / '.join(slot['options'])}")
        else:
            more[k] = v
            if slot["options"]:
                continue
            v = rich.bare(v)
            known_ = "\n".join(texts + [q["q"], slot["head"], whose, *(p["name"] for p in b.cfg.get("people", []))])
            loose = unproven(v, [known_]) + strangers(v, known_)
            if loose:
                flags.append(f"column {k} says {', '.join(loose[:3])}, which isn't in the source")
            elif len(set(words(v))) >= 3 and len(set(words(v)) - set(words(known_))) > len(set(words(v))) / 2:
                flags.append(f"column {k} is mostly words that aren't in the source")
    if d.get("note"):
        flags.append(str(d["note"]))
    if d.get("ask"):
        flags.append(f"waiting for {d['ask']}: {d.get('why', '')}")
    return {"who": str(d.get("ask") or ""), "why": str(d.get("why") or "") if d.get("ask") else "", "far": far, "answer": kept, "pick": pick, "extra": more, "from": [str(i) for i in src], "flags": list(dict.fromkeys(flags)), "state": "check" if flags else "draft"}


def fill(o):
    b = Book(o.dir)
    path, J = job(b, o.job)
    Qs, left = {q["n"]: q for q in J["questions"]}, []
    if o.same:
        clash = {x["id"] for p in b.clashes() for x in p[:2]}
        L, called = [], shelf(J)
        for q in J["questions"]:
            d = fresh_same(b, q, called[q["n"]]) if q["state"] == "open" else None
            if not d or d["from"][0] in clash or b.moved(b.items[d["from"][0]]) or len({gist(b.says(x["id"])) for x in b.twins(called[q["n"]])}) > 1:
                continue
            x = b.items[d["from"][0]]
            why, other = for_a_person(b, J, x), under_another(x, q)
            if why:
                left.append(f"#{q['n']}: {why}")
            else:
                L.append(dict(d, note=other) if other else d)
    else:
        try:
            L = json.load(sys.stdin) if o.file == "-" else load(o.file)
        except (ValueError, RecursionError) as e:
            raise Bad(f"the drafts aren't good JSON: {e}")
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
        keys = ("answer", "pick", "extra", "from", "flags", "far", "own", "who", "why", "by")
        if d.get("ask") and not d.get("answer") and not d.get("pick") or "skip" in d:
            for k in keys:
                q.pop(k, None)
            if d.get("ask"):
                q.update(state="ask", who=str(d["ask"]), why=str(d.get("why", "")))
            else:
                q.update(state="skip", why=str(d["skip"]))
            done += 1
            continue
        mine, p = [], str(d.get("pick") or "").strip()
        if p and q.get("hint") and not q.get("options"):  # the heading names the picks
            hit = [v for v in q["hint"] if v.lower() == p.lower()] or [v for v in q["hint"] if lean(v) and lean(v) == lean(p) and MILD >= {v.lower(), p.lower()}]
            if len(hit) != 1:
                mine.append(f"{q['n']}: pick has to be one of: {' / '.join(q['hint'])}")
            d = dict(d, pick=hit[0] if hit else p)
        r = check(b, J, q, d, mine)
        if r and p and q.get("options") == []:
            r["flags"].append(f"the choices of this dropdown can't be read, so see in the file that it offers \"{short(p, 40)}\"")
            r["state"] = "check"
        if mine:
            if not o.same:
                bad += mine
            held += 1
            continue
        for k in keys:
            q.pop(k, None)
        q.update({k: v for k, v in r.items() if v})
        if f"R{q['n']}" in q["from"]:  # what a colleague replied to this very question
            q.pop("far", None)
        q["drawn"] = b.drawn(q["from"])
        done += 1
    save(os.path.join(path, "job.json"), J)
    if o.same:
        print(f"{many(done, 'question')} answered before in the same words, still in date, reused as it was" + (f". {held} didn't fit here and were left open" if held else ""))
        for x in left:
            print(f"LEFT FOR A PERSON {x}")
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
    return ", ".join(f"{c[k]} {name[k]}" for k in name if c[k]) or "no questions opened yet"


def said(s):
    """Spans as people write them: 24 hours."""
    return re.sub(r"\b(\d+(?:\.\d+)?) " + UNIT + r"\b(?!s)", lambda m: m[0] + "s" * (m[1] != "1"), s)


def barred(s):
    """Someone else's text of several lines, so that none of them reads as a line of ours."""
    return "\n   | ".join(x for x in re.split(r"[\r\n\v\f\x85\u2028\u2029]+", str(s)) if x.strip())


def extra(q):
    """What goes into the other columns of their form, which whoever approves has to see too."""
    return [f"{k} \"{short(((q.get('more') or {}).get(k) or {}).get('head', ''), 40)}\": {barred(v)}" for k, v in (q.get("extra") or {}).items() if v]


def next_(o):
    b = Book(o.dir)
    path, J = job(b, o.job)
    L = [q for q in J["questions"] if q["state"] == "open"]
    if o.only:
        L = [q for q in J["questions"] if q["n"] in o.only]
        o.n = len(L)
    lost = []
    for q in L[:o.n]:
        print(f"#{q['n']} {('(' + short(q['id'], 30) + ') ') if q.get('id') else ''}{('[' + short(q['section'], 50) + '] ') if q.get('section') else ''}{barred(q['q'])}")
        if q.get("after"):
            print(f"  follows: {short(q['after'], 200)}")
        if q.get("options"):
            print(f"  pick one: {' / '.join(' '.join(str(v).split()) for v in q['options'])}" + (", or leave the pick out: this isn't a yes or no question" if no_pick(q) else "" if q.get("text") else ", no room for text"))
        elif q.get("choice"):
            print("  needs a pick" + (". Its dropdown can't be read, so ask what it offers" if q.get("options") == [] else "") + (f": {' / '.join(q['hint'])}" if q.get("hint") else "") + (", or leave it out: this isn't a yes or no question" if no_pick(q) else ""))
        for k, m in (q.get("more") or {}).items():
            print(f"  also {k} \"{short(m['head'], 60)}\"" + (f": {' / '.join(m['options'])}" if m["options"] else ""))
        if q.get("limit"):
            print(f"  at most {q['limit'][0]} {q['limit'][1]}s")
        if q.get("boxes"):
            print(f"  boxes: {barred(q['boxes'])}")
        hits = b.find(whole(q), o.top)
        for i, e in hits:
            show_source(b, i, e, whole(q))
        odd = at_odds(b, hits, whole(q))
        if odd:
            print(odd)
        if not any(e in (True, False) for _, e in hits):
            lost.append(q["n"])
        if not hits:
            print("  nothing here in these words")
        print()
    long = sum(len(short(x["q"], 110)) + 6 for x in b.live()) > 12000
    if lost and b.live():
        print(f"NO GOOD MATCH IN WORDS for {', '.join('#' + str(n) for n in lost)}. Before asking anyone, look by meaning " + ("in the library with: list, then list and a few words the answer might use\n" if long else "here:"))
        if not long:
            list_(o)
            print()
    left = len([q for q in L if q["state"] == "open"]) - o.n
    print(f"MORE: {left} still to do after these" if left > 0 else "That is all of them" if L else "Nothing left to do")


# recovery time and recovery point, high and low severity: alike in words, and never the same number
ASK_APART = clash.APART + [("time", "point"), ("rest", "transit"), ("response", "resolution")]


def uneven(J, b):
    """Answers in the same questionnaire that contradict each other."""
    L = [(q, set(words(q["q"])), set(re.findall(r"\w+", plainly(q["q"])))) for q in J["questions"] if q.get("answer") or q.get("pick")]
    out = []
    for i, j in near([w for _, w, _ in L], .6):
        (q, _, r), (p, _, s) = L[i], L[j]
        why = "" if (r ^ s) & OPPOSITE or any({w, z} <= r ^ s for w, z in ASK_APART) else disagree({"a": q.get("answer", ""), "pick": q.get("pick")}, {"a": p.get("answer", ""), "pick": p.get("pick")})
        if why:
            out.append((q["n"], p["n"], why))
    seen = {x[:2] for x in out}
    for x, y, why in clash.Clashes(sys.modules[__name__], b, [{"id": f"#{q['n']}", "n": q["n"], "q": whole(q), "a": q["answer"], "pick": q.get("pick", ""), "on": str(today())} for q in J["questions"] if q.get("answer")], docs=False).pairs():
        m = tuple(sorted((x["n"], y["n"])))
        if m not in seen:
            out.append((*m, why))
    return out


def owes(q):
    """Waiting for a person: for the whole answer, or for the part a draft is missing."""
    return q.get("who") if q["state"] in ("ask", "check") else None


def status(o):
    b = Book(o.dir)
    if not o.job:
        j = b.p("jobs")
        for x in sorted(os.listdir(j)) if os.path.isdir(j) else []:
            try:
                J = load(os.path.join(j, x, "job.json"))
            except NotADirectoryError:  # .DS_Store
                continue
            except Bad as e:
                print(f"{x}: can't be opened, {e}")
                continue
            if J:
                print(f"{x}: {J['customer']}, " + (f"due {J['due']}, " if J.get("due") else "") + count(J) + (f", sent {J['sent']}" if J.get("sent") else ""))
                n = [f"#{q['n']}" for q in J["questions"] if shaky(b, q)]
                if n:
                    print("   What it rests on has changed since" + (" it was sent" if J.get("sent") else "") + f": {' '.join(n[:12])}{f' and {len(n) - 12} more' if len(n) > 12 else ''}")
        return
    path, J = job(b, o.job)
    print(f"{J['name']}, {J['customer']}" + (f", due {J['due']} ({(date.fromisoformat(J['due']) - today()).days} days)" if J.get("due") else "") + f"\n{count(J)}")
    bid.line(path, J)
    half = sum(q["state"] == "check" and bool(q.get("who")) for q in J["questions"])
    if half:
        print(f"{half} of those to look at also wait for someone, and are on their list below")
    who = collections.defaultdict(list)
    for q in J["questions"]:
        if owes(q):
            who[q["who"]].append(q)
    for w, L in who.items():
        print(f"\nWAITING FOR {w}")
        for q in L:
            print(f"  #{q['n']} {short(q['q'], 160)}" + (f"\n      {q['why']}" if q.get("why") else ""))
    L = [(q, w) for q in J["questions"] for w in [shaky(b, q)] if w]
    if L:
        print("\nCHANGED SINCE IT WAS WRITTEN" + (", and they were already sent the old words" if J.get("sent") else ". Write these again with fill --over, or, if a person says they are still right: approve <numbers> --over"))
        for q, w in L:
            print(f"  #{q['n']} {short(q['q'], 90)}\n      {('[' + q['pick'] + '] ') if q.get('pick') else ''}{short(q.get('answer', ''), 160)}\n      {'; '.join(w)}")
    L = told_before(b, J)
    if L:
        print("\nNOT WHAT THEY WERE TOLD BEFORE. Right if it changed, but they will compare")
        for q, k, on, was in L:
            print(f"  #{q['n']} {short(q['q'], 90)}\n      now: {('[' + q['pick'] + '] ') if q.get('pick') else ''}{short(q.get('answer', ''), 160)}\n      {k}, {on}: {was}")
    L = [q for q in J["questions"] if q["state"] == "check"]
    if L:
        print("\nLOOK AT")
        for q in L:
            print(f"  #{q['n']} {short(q['q'], 90)}\n      {('[' + q['pick'] + '] ') if q.get('pick') else ''}{short(q.get('answer', ''), 120)}\n      {'; '.join(q['flags'])}")
    L = [(q["n"], x) for q in J["questions"] if q["state"] in ("draft", "check") for x in extra(q)]
    if L:
        print("\nALSO GOES IN, in the other columns of their form")
        for n, x in L:
            print(f"  #{n} column {short(x, 200)}")
    L = [q for q in J["questions"] if q["state"] in ("draft", "check") and q.get("far")]
    if L:
        print("\nMATCHED BY MEANING, not by words. Does each source answer what they ask?")
        for q in L:
            print(f"  #{q['n']} {short(q['q'], 110)}\n      {short(q['far'], 130)}")
    L = [q for q in J["questions"] if q["state"] in ("draft", "check") and q.get("own")]
    if L:
        print("\nIN A COLLEAGUE'S OWN WORDS. Read each as the customer will")
        for q in L:
            print(f"  #{q['n']} {short(q['q'], 110)}\n      {q['own']}: {('[' + q['pick'] + '] ') if q.get('pick') else ''}{short(q.get('answer', ''), 300)}")
    for x, y, why in uneven(J, b):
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
            print(f"#{q['n']} {q['state'].upper()} {barred(q['q'])}\n   {('[' + q['pick'] + '] ') if q.get('pick') else ''}{barred(q.get('answer', '') or q.get('why', '') or q.get('had', ''))}")
            for x in extra(q):
                print(f"   column {x}")
            if q.get("from"):
                print("   from " + "; ".join(f"{i} ({b.source(i)[1]})" for i in q["from"] if i not in b.items or not b.items[i].get("gone")) + (f". FLAG {'; '.join(q['flags'])}" if q.get("flags") else ""))


ASK = ["No.", "Question", "What we know", "Pick", "Your answer", "True until (if it expires)"]
REVIEW = ["No.", "Question", "Pick", "Answer", "Where it comes from", "Look at", "OK?", "If changed, the right answer"]


def known(b, J, q):
    """What a colleague's sheet tells them we have already."""
    return b.mask_all((f"We would say: {q['answer']}\nPlease confirm or add: " if q.get("answer") else "") + ("" if same(q.get("why", "")) == same(q["q"]) else q.get("why", "")), J["customer"])


def library_sheet(o, b):
    """The answers of one person that are out of date or in doubt, to check without Claude."""
    disagree_ = collections.defaultdict(list)
    for x, y, why in b.clashes():
        for x, y in ((x, y), (y, x)):
            disagree_[x["id"]].append(f"{y['id']} says otherwise ({why}): {short(y['a'], 160)}")
    n, L = used(b), []
    for x in b.live():
        why = ([f"Out of date since {b.due(x)}"] if b.stale(x) else [f"Due on {b.due(x)}"] if b.due(x) <= str(today() + timedelta(45)) else []) + ([f"Another answer: {short(x['doubt'], 200)}"] if x.get("doubt") else []) + [change(m) for m in b.moved(x)] + disagree_[x["id"]]
        why += [f"Note: {short(x['note'], 200)}"] if why and x.get("note") else []
        if why and (o.who.lower() in whose(x).lower()):
            L.append((x, why))
    if not L:
        raise Bad(f"nothing of {o.who} needs checking. See who has what with: upkeep")
    L.sort(key=lambda p: (-n[p[0]["id"]], b.due(p[0])))
    lists = {(r, 7): ["Yes", "Changed", "No"] for r in range(5, 5 + len(L))}
    rows_ = [[x["id"], x["q"] + (f" ({x['stack']})" if x.get("stack") and len(b.twins(x["q"])) > 1 else ""), x.get("pick", ""), rich.flat(x["a"]), f"{x['source']}, {x['on']}" + (f"\nUsed in {many(n[x['id']], 'questionnaire')}" if n[x["id"]] else ""), "\n".join(why), "", ""] for x, why in L]
    note = (f"Needed by {day(o.by_day)}. " if o.by_day else "") + "Is it still true? Choose Yes, Changed or No in the OK column. For Changed, write the right answer next to it. Save the file and send it back."
    out = o.out or b.p(filename(f"Library for {o.who}.xlsx"))
    put(out, files.workbook("Library", f"Library: answers for {o.who} to check", note, REVIEW, rows_, [7, 42, 10, 58, 26, 30, 11, 48], (7, 8), lists))
    print(f"Wrote {out}: {many(len(L), 'answer')}. When it comes back: back library <file> --by {shlex.quote(o.who)}. It names customers, so it is for colleagues only")


def library_back(o, b, s):
    got, changed, left, bad = [], [], [], []
    for r in range(5, s.size()[0] + 1):
        i, ok, new = s.get(r, 1), s.get(r, 7).strip().lower(), s.get(r, 8).strip()
        if not i:
            continue
        x = b.items.get(i)
        if not x or x.get("gone") or not same(s.get(r, 2)).startswith(same(x["q"])):
            bad.append(f"row {r}: {i} is not that question any more")
        elif gist(s.get(r, 4)) != gist(rich.flat(x["a"])) or s.get(r, 3).strip() != x.get("pick", "").strip():
            bad.append(f"{i}: the Pick or Answer column is not what the library says. " + ("It was changed here since the sheet was made, or typed over in the sheet. " if ok or new else "A new answer belongs in the last column. ") + f"The sheet says: {short(s.get(r, 4))}")
        elif ok == "yes" and not new or not ok and AGREES.fullmatch(new):
            fresh(b, i, o.by, "")
            got.append(i)
        elif ok in ("changed", "") and new and not aside(new) and not AGREES.fullmatch(new):
            pick, new = x.get("pick", ""), rich.regain(new, x["a"])
            if {lean("", new), lean(pick)} == {"yes", "no"}:
                bad.append(f"{i}: they wrote \"{short(new)}\", but the pick is {pick}. Ask, then: add with --pick")
                continue
            add_item(b, x["q"], new, pick, f"{o.by} said", str(today()), by=o.by, about=x.get("about", ""), stack=x.get("stack", ""))
            changed.append(i)
        elif ok or new:
            b.write(i, doubt=f"{o.by} says {'no' if ok == 'no' else 'something else'}" + (f": {new}" if new else ", without saying what is right"))
            left.append(f"{i} {o.by} wrote \"{short(new) or ok}\". Marked as in doubt: find out what is right, then add or retire")
        else:
            left.append(f"{i} not looked at")
    b.commit()
    print(f"{many(len(got), 'answer')} still true{': ' + ' '.join(got) if got else ''}. {many(len(changed), 'answer')} changed{': ' + ' '.join(changed) if changed else ''}")
    for x in left:
        print("  " + x)
    if bad:
        print("NOT TAKEN IN:")
        for x in bad:
            print("  " + x)
    if changed:
        ripple(b, set(changed))
    return 1 if bad else 0


def look_at(b, J, q):
    """What an approver is shown beside a draft: its warnings, and what goes in other columns."""
    return "\n".join([b.mask_all(x, J["customer"]) for x in q.get("flags", []) + [change(m) for m in b.moved(q)]] + ["Also goes in column " + x for x in extra(q)])


def sheet(o):
    """A small Excel file one colleague can answer or approve in, without Claude."""
    b = Book(o.dir)
    if o.job == "library":
        return library_sheet(o, b)
    path, J = job(b, o.job)
    L = [q for q in J["questions"] if (q["state"] in ("draft", "check") and (not o.only or q["n"] in o.only) if o.review else (owes(q) or "").lower() == o.who.lower())]
    if not L:
        who = sorted({q["who"] for q in J["questions"] if owes(q)})
        raise Bad("nothing is drafted for a review" if o.review else f"nothing is waiting for {o.who}. " + (f"Waiting: {', '.join(who)}" if who else "Nobody owes an answer"))
    due = f"Needed by {day(o.by_day)}. " if o.by_day else ""
    lists, rows_ = {}, []
    clean_src = lambda i: b.mask_all(b.source(i)[1], J["customer"])
    if o.review:
        for r, q in enumerate(L, 5):
            lists[r, 7] = ["Yes", "Changed", "No"]
            rows_.append([str(q["n"]), q["q"], q.get("pick", ""), rich.flat(q.get("answer", "")), "\n".join([clean_src(i) for i in q["from"]] + ([b.mask_all(q["far"], J["customer"])] if q.get("far") else [])), look_at(b, J, q), "", ""])
        note = due + "Choose Yes, Changed or No in the OK column. For Changed, write the right answer next to it. Save the file and send it back."
        data = files.workbook("Review", f"{J['customer']}: answers for {o.who} to approve", note, REVIEW, rows_, [6, 42, 10, 58, 26, 30, 11, 48], (7, 8), lists)
    else:
        for r, q in enumerate(L, 5):
            if (q.get("options") or q.get("choice")) and not no_pick(q):
                lists[r, 4] = q.get("options") or q.get("hint") or ["Yes", "No", "Partial", "N/A"]
            cap = f"\n(at most {q['limit'][0]} {q['limit'][1]}s)" if q.get("limit") else ""
            rows_.append([str(q["n"]), q["q"] + (f"\n(follows: {q['after']})" if q.get("after") else "") + cap, known(b, J, q), "", "", ""])
        note = due + "Fill in the shaded cells. Write it the way the customer should read it. If you don't know, say who would. Save the file and send it back."
        data = files.workbook("Questions", f"{J['customer']}: {many(len(L), 'question')} for {o.who}", note, ASK, rows_, [6, 52, 42, 12, 62, 16], (4, 5, 6), lists)
    out = o.out or os.path.join(path, filename(f"{'Review' if o.review else 'Questions'} for {o.who}, {J['customer']}.xlsx"))
    put(out, data)
    print(f"Wrote {out}: {many(len(L), 'question')}" + ("" if o.review else ". It holds nothing from other customers"))


# "ok as is, nothing else": they agree with what we would say
AGREES = re.compile(r"(?:\W*\b(?:ok(?:ay)?|yes|yep|yeah|yup|fine|good|great|perfect|correct|right|agreed?|approved?|confirmed?|sounds|looks|it'?s|that'?s|this|is|all|as|to go|no changes?|nothing (?:else|more|to add|to change)|unchanged|lgtm|for me|from me|by me|with me|thanks?|thank you|go ahead|(?:leave|keep) (?:it|this))\b)+\W*", re.I)
# "Use the DR plan, the other number was wrong": meant for us, not for the customer
ASIDE = re.compile(r"\b(?:can|could|would|will) (?:you|someone|somebody)\b|^\W*(?:please|pls|use (?!of\b)|take (?!s\b)|copy|see (?:the|my|our|above|below|attached)|check|ask|reuse|draft (?!\w+ (?:is|are)\b)|write (?!access|permission|protect|once)|shorten|say|tell them|make it|don'?t say|do not say|remove|change (?:it|this|the)|update (?:it|this|the)|(?:sorry|busy|no time)\b)|\b(?:the|your|this|that) (?:draft|other (?:number|answer|one|figure))\b|\b(?:don'?t|do not|didn'?t|have no|haven'?t) (?:have )?(?:the )?time\b|\?\W*$", re.I)
# "as per our MSA", "the usual", "12 I think": short, and nothing a customer can use
VAGUE = re.compile(r"^\W*(?:it'?s in|(?:it'?s )?in the (?:\w+ )?(?:msa|sow|dpa|contract|agreement|handbook|manual|policy|draft|folder|drive|wiki|doc|document|file|sheet|portal|library)\b[^:;,]*$|(?:as )?per (?:our |the |my )?\w+\W*$|(?:the )?same (?:as|answer)\b(?!.*[:,]).*$|(?:the )?usual\b(?!.*(?:\b(?:is|are)\b|:))|standard (?:terms|answer|language)\W*$|already (?:answered|given|sent|said|covered|did|done|told|in)\b(?! place)|refer to (?!.*(?:\.\w{2,}\b|@))|leave (?:it|this|that|blank|empty|as)\b|skip(?:\W*$| (?:it|this|that)\b)|not in writing\W*(?:$|(?:call|ask)\b)|call me|me(?:\W*$|\W+(?:or|again|too|probably)\b)|later(?:\W*$| (?:today|this|on)\b)|as (?:discussed|before|above|usual)|whatever|depends(?:\W*$| on [^:;,]*$)|tb[cda]\b)|\b(?:i think|i guess|i'?d say|i believe|probably|maybe|not sure|no idea|call me|ask me|or so|leave (?:it )?blank|(?:as|like|from|did|said|say|sent|gave|told \w+) last (?:year|time)|see attached|as before|as usual)\b", re.I)


def aside(s):
    """A reply that is meant for us and not for the customer."""
    s = str(s).replace("’", "'")
    return bool(ASIDE.search(s) or len(s.split()) <= 14 and VAGUE.search(s))


def hold(b, q, by, pick, text, until, say):
    """Keeps a reply next to the draft it is about, for a person or Claude to make one answer of. fill can cite it as R12, with 12 the question's number."""
    was = (q.get("reply") or {}).get("text", "")
    q["reply"] = {"by": by, "on": str(today()), "pick": pick, "text": (text or pick) + (f"\nBefore that: {was}" if was and same(was) not in same(text or pick) else ""), **({"until": until} if until else {})}
    b.replies[f"R{q['n']}"] = q["reply"]
    q["flags"] = [x for x in q.get("flags", []) if not x.startswith((by, "waiting for "))] + [f"{by} wrote: \"{(f'[{pick}] ' if pick and pick != text else '') + short(text or pick, 400)}\". {say}"]
    q["state"] = "check"
    for k in ("who", "why", "by"):
        q.pop(k, None)


def otherwise(b, q, a, pick):
    """Passages of our own documents that say something else than a colleague does."""
    x = {"id": "new", "q": q["q"], "a": a, "pick": pick, "on": str(today())}
    return [f"{z['id']} ({z['q']}) says: {short(z['a'], 200)}" for y, z, _ in clash.Clashes(sys.modules[__name__], b, [x]).pairs() if y is x] if b.docs else []


def back(o):
    """Takes in a sheet a colleague filled in."""
    b = Book(o.dir)
    o.by = signed(b, o.by)
    f = files.read(o.file)
    s = next((x for x in getattr(f, "sheets", []) if x.get(4, 1) == "No."), None)
    if o.job == "library":
        if not s or not s.get(1, 1).startswith("Library:"):
            raise Bad("this isn't a sheet made by: sheet library \"name\"")
        return library_back(o, b, s)
    path, J = job(b, o.job)
    review = bool(s) and s.get(4, 7) == "OK?"
    if not s or not (review or s.get(4, 5) == ASK[4]):
        raise Bad("this isn't a sheet made by: sheet. If they answered another way, read it and use add")
    if not s.get(1, 1).startswith(J["customer"] + ":"):
        raise Bad(f"this sheet is for another questionnaire: {s.get(1, 1)}")
    Qs, called = {str(q["n"]): q for q in J["questions"]}, shelf(J)
    got, left, bad, both, ok_ = 0, [], [], [], 0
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
            if q["state"] == "approved" and ok in ("changed", "") and new and gist(new) in (gist(q.get("answer", "")), gist(rich.flat(q.get("answer", "")))):
                left.append(f"#{num} already says that, and is approved")
                continue
            if q["state"] == "approved" and (ok in ("no", "changed") or new):
                hold(b, q, o.by, "", new or "No", "", f"It was approved by {q.get('by')} before that, and isn't any more. Settle it, then approve it again")
                both.append(f"#{num} {q['flags'][-1]}")
                continue
            if q["state"] not in ("draft", "check"):
                left.append(f"#{num} is no longer a draft")
                continue
            if ok not in ("yes", "changed", "no", ""):
                bad.append(f"#{num}: the OK column says \"{short(s.get(r, 7))}\", where Yes, Changed or No goes. Not approved. Ask what they meant")
                continue
            if new and ok in ("changed", ""):
                pick, a, until = q.get("pick", ""), rich.regain(new, q.get("answer", "")), ""
                off = otherwise(b, q, a, pick)
                why = "It is not an answer for the customer" if AGREES.fullmatch(a) or aside(a) else f"But the pick says {pick}" if {lean("", a), lean(pick)} == {"yes", "no"} else f"But {off[0]}" if off else ""
                if why:
                    hold(b, q, o.by, "", a, "", f"{why}. Write it again with fill, from R{num}")
                    both.append(f"#{num} not approved. {q['flags'][-1]}")
                    continue
            elif ok == "yes" and not new:
                if (s.get(r, 4), s.get(r, 3)) != (" ".join(rich.flat(q.get("answer", "")).split(" ")).strip(), q.get("pick", "")):
                    bad.append(f"#{num}: the answer has changed since this sheet was made. Ask again")
                    continue
                if b.moved(q):
                    bad.append(f"#{num}: marked Yes, but what it came from has changed. {change(b.moved(q)[0])}")
                    continue
                if gist(s.get(r, 6)) != gist(look_at(b, J, q)):
                    bad.append(f"#{num}: marked Yes, but its warnings or what goes in other columns have changed since this sheet was made. Ask again")
                    continue
                approved(b, q, o.by)
                got += 1
                continue
            else:
                if ok == "yes":
                    hold(b, q, o.by, "", new, "", "They marked it Yes as well. Ask which one they mean, or make one answer of both with fill")
                    both.append(f"#{num} not approved. {q['flags'][-1]}")
                elif ok == "no" or ok == "changed":
                    q["flags"] = [x for x in q.get("flags", []) if not x.startswith(o.by)] + [f"{o.by} says no" + (f": {new}" if new else "")]
                    q["state"] = "check"
                    left.append(f"#{num} {o.by} says no" + (f": {short(new)}" if new else ", without saying what is right"))
                elif same(s.get(r, 4)) != same(rich.flat(q.get("answer", ""))) or s.get(r, 3) != q.get("pick", ""):
                    bad.append(f"#{num}: nothing in the OK column, but the Pick or Answer column says \"{short(s.get(r, 3) + ' ' + s.get(r, 4))}\", which is not our draft. If they typed over it, ask if that is the right answer")
                else:
                    left.append(f"#{num} not looked at")
                continue
        else:
            pick, a, until = s.get(r, 4), s.get(r, 5), s.get(r, 6)
            if not owes(q):
                left.append(f"#{num} isn't waiting for an answer any more")
                continue
            stray = next(((c, s.get(r, c)) for c in (6, 7, 8) if s.get(r, c) and (c > 6 or not re.match(r"\W*(?:\d{1,4}[-./ ]|[A-Za-z]{3,9}\.? \d|\d{1,2} [A-Za-z]{3}|none\b|n/?a\b|no expiry|never|today)", s.get(r, c), re.I))), None)
            if stray:
                bad.append(f"#{num}: \"{short(stray[1])}\" is in column {letter(stray[0])}" + (f", which is for the day an answer expires" if stray[0] == 6 else ", which isn't for anything") + ". If that is their answer, put it in column E and take the file in again")
                continue
            if not pick and not a:
                if same(s.get(r, 3)) != same(known(b, J, q)):
                    bad.append(f"#{num}: the answer column is empty, but column C says \"{short(s.get(r, 3))}\". If that is their answer, put it in column E and take the file in again")
                else:
                    left.append(f"#{num} still blank")
                continue
            if (q.get("answer") or q.get("pick")) and (AGREES.fullmatch(a or "ok") and (not pick or pick.lower() == q.get("pick", "").lower()) or gist(a) == gist(q.get("answer", "")) and pick == q.get("pick", "")):
                q["flags"] = [x for x in q.get("flags", []) if not x.startswith("waiting for ")]
                q["reply"] = {"by": o.by, "on": str(today()), "pick": pick, "text": a or pick}
                q["state"] = "check" if q["flags"] else "draft"
                for k in ("who", "why") + (() if q["flags"] else ("flags",)):
                    q.pop(k, None)
                ok_ += 1
                continue
            if re.match(r"\W*(i )?(do ?n[o']?t know|not sure|no idea|unsure|ask |check with|tbd|\?+$)", a.replace("’", "'"), re.I):
                left.append(f"#{num} {o.by} doesn't know: {short(a)}")
                continue
        try:
            until = day(until) if until and not re.match(r"\W*(none|n/?a|no expiry|never)\b", until, re.I) else ""
        except Bad:
            bad.append(f"#{num}: can't read the date '{until}'")
            continue
        if not review and (q.get("answer") or q.get("pick")):
            off = otherwise(b, q, a or pick, pick)
            hold(b, q, o.by, pick, a, until, (f"But {off[0]}. " if off else "") + f"Make one answer of this and the draft with fill, from R{num} and the draft's own source, or keep the draft")
            both.append(f"#{num} {q['flags'][-1]}")
            continue
        if not review and (aside(a) or a and AGREES.fullmatch(a) and q.get("text") and not lean(pick) and not re.match(r"\W*yes\b", a, re.I) and not re.search(r"\b(?:confirm|agree|accept|acknowledge)", q["q"], re.I)):
            left.append(f"#{num} {o.by} wrote \"{short(a, 200)}\", which is for us and not for the customer. It still waits for an answer")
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
        off = [] if review else otherwise(b, q, a or pick, pick)
        if off or not review and {lean("", a), lean(pick)} == {"yes", "no"}:  # not into the library before someone has settled it
            q.update({k: v for k, v in res.items() if v})
            hold(b, q, o.by, pick, a, until, f"But {off[0]}" if off else f"But the pick says {pick}")
            q["from"] = [f"R{num}"]
            both.append(f"#{num} {q['flags'][-1]}")
            continue
        lq, la, about = masked(b, called[q["n"]], a or pick, [J["customer"]])
        what, i, old = add_item(b, lq, la, pick, f"{o.by} said", str(today()), by=o.by, until=until, about=about)
        for k in ("answer", "pick", "from", "flags", "far", "own", "who", "why", "by"):
            q.pop(k, None)
        q.update({k: v for k, v in res.items() if v})
        q["from"], q["drawn"] = [i], b.drawn([i])
        if a and not review:
            q["own"] = o.by
        if review:
            approved(b, q, o.by)
        got += 1
        if old:
            print(f"{i} CHANGED {short(old['q'], 80)}\n   was: {short(old['a'])}\n   now: {short(a or pick)}")
    b.commit()
    save(os.path.join(path, "job.json"), J)
    print(f"{many(got, 'answer')} from {o.by} {'approved' if review else 'taken in as drafts, and kept in the library'}" + (f", {many(ok_, 'draft')} confirmed as {'it was' if ok_ == 1 else 'they were'}" if ok_ else ""))
    if both:
        print("SOMEONE HAS TO SETTLE, and nothing of it is in the library yet:")
        for x in both:
            print("  " + x)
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
    o.by = signed(b, o.by)
    want = nums(o.n) if o.n else None
    if want is None and not o.clean:
        raise Bad("give the numbers, or --clean for every draft with nothing to look at")
    done, no, off = 0, [], []
    for q in J["questions"]:
        end = passed(q.get("answer", "")) if q["state"] == "draft" else ""
        if end and want is None:
            q.update(state="check", flags=q.get("flags", []) + [f"speaks of {end}, which has passed"])
            print(f"Not approved: #{q['n']} speaks of {end}, which has passed")
        why = shaky(b, q) if want is None or q["n"] in want else []
        if want is None and q["state"] == "draft" or want is not None and q["n"] in want and (q["state"] in ("draft", "check") or why and q["state"] == "approved"):
            if b.moved(q) and (want is None or not o.over):
                off.append((q["n"], why))
                continue
            if want is None and (q.get("far") or q.get("own")):
                continue
            approved(b, q, o.by)
            done += 1
        elif want is not None and q["n"] in want and q["state"] != "approved":
            no.append(q["n"])
    save(os.path.join(path, "job.json"), J)
    print(f"{done} approved by {o.by}" + (f". Nothing to approve on {', '.join(map(str, no))}" if no else ""))
    if off:
        print("NOT APPROVED, because what they came from has changed since they were written. Write them again with fill, or if they are still right, approve those numbers with --over:")
        for n, why in off:
            print(f"  #{n} {'; '.join(why)}")
    far = [str(q["n"]) for q in J["questions"] if q["state"] == "draft" and q.get("far") and q["n"] not in dict(off)]
    if want is None and far:
        print(f"Matched by meaning and not approved: {' '.join(far)}. Once someone has seen that each source fits, approve them by number")
    own = [str(q["n"]) for q in J["questions"] if q["state"] == "draft" and q.get("own") and q["n"] not in dict(off)]
    if want is None and own:
        print(f"In a colleague's own words and not approved: {' '.join(own)}. Read each as the customer will (status shows them), then approve them by number")
    print(count(J))


def export(o):
    b = Book(o.dir)
    path, J = job(b, o.job)
    import live as page
    if page.unread(sys.modules[__name__], path):
        print(page.unread(sys.modules[__name__], path))
    ok = {"approved"} | ({"draft", "check"} if o.draft else set())
    L = [q for q in J["questions"] if q["state"] in ok]
    left = [q["n"] for q in J["questions"] if q["state"] not in ok | {"skip", "theirs"}]
    if not L:
        raise Bad("nothing is approved yet. For a look before that, use --draft")
    off = [] if o.draft else [(q["n"], w) for q in L for w in [shaky(b, q)] if w]
    if off:
        raise Bad(f"{' '.join(f'#{n}' for n, _ in off)} can't go out as {'it was' if len(off) == 1 else 'they were'} approved, so nothing was written. Write them again with fill --over, or if a person says they are still right: approve <numbers> --over --by \"name\"\n" + "\n".join(f"  #{n} {'; '.join(w)}" for n, w in off))
    for q, k, on, was in told_before(b, J):
        if q in L:
            print(f"NOT WHAT THEY WERE TOLD BEFORE #{q['n']}: {short(q.get('answer') or q.get('pick', ''))} In {k}, {on}: {was}")
    if o.draft and o.out and any(q["state"] != "approved" for q in L) and not re.search("draft", os.path.basename(o.out), re.I) and os.path.abspath(o.out) != os.path.abspath(os.path.join(path, J["file"])):
        o.out = "{} DRAFT{}".format(*os.path.splitext(o.out))  # so that nobody takes it for the one that was sent
    for q in L:
        leak = b.leaks("\n".join([q.get("answer", ""), "" if q.get("pick") in (q.get("options") or []) else q.get("pick", ""), *(q.get("extra") or {}).values()]), J["customer"])
        if leak:
            raise Bad(f"#{q['n']} names another customer: {', '.join(leak)}. Nothing was written")
        out_ = "\n".join([rich.bare(q.get("answer", "")).replace("**", ""), q.get("pick", ""), *map(rich.bare, (q.get("extra") or {}).values())])
        said_ = [w for w in b.cfg.get("never", []) if re.search(r"(?<!\w)" + r"\s+".join(map(re.escape, w.split())) + r"(?!\w)", out_, re.I)]
        if said_ and not o.draft:
            raise Bad(f"#{q['n']} says \"{said_[0]}\", which is on the never-say list. Nothing was written")
    uv = uneven({"questions": L}, b)
    if J["kind"] == "list":
        out = o.out or os.path.join(path, J["name"] + (", DRAFT" if o.draft else "") + ".docx")
        if out.endswith(".csv"):
            s = io.StringIO(newline="")
            w = csv.writer(s)
            w.writerow(["Number", "Section", "Question", "Pick", "Answer"])
            for q in L:
                w.writerow([q.get("id") or q["n"], q.get("section", ""), q["q"], q.get("pick", ""), rich.flat(q.get("answer", ""))])
            put(out, s.getvalue().encode("utf-8-sig"))
        elif out.endswith(".docx"):
            parts, sec = [], None
            for q in L:
                if q.get("section") and q["section"] != sec:
                    sec = q["section"]
                    parts.append(("h", sec))
                parts.append(("q", (q["id"] + "  " if q.get("id") else "") + q["q"]))
                a = q.get("answer", "")
                parts.append(("p", f"{q['pick']}." + ("\n" if rich.lines(a)[0][0] != "p" else " ") + a if q.get("pick") and a else q.get("pick") + "." if q.get("pick") else a))
            put(out, files.document(f"{b.cfg['name']}: response to {J['customer']}", parts))
        else:
            raise Bad("write to a .docx or a .csv")
    else:
        src = os.path.join(path, J["file"])
        ext = J["file"].rpartition(".")[2]
        out = o.out or os.path.join(path, f"{J['file'][:-len(ext) - 1]}, {'DRAFT' if o.draft else 'answered'}.{ext}")
        if os.path.abspath(out) == os.path.abspath(src):
            raise Bad("that would write over the customer's original. Give another name")
        if not out.lower().endswith("." + ext.lower()):
            raise Bad(f"their file is .{ext}, so the answer has to be too")
        f = files.read(src)
        put_in, first = {}, {}
        for q in L:
            both = q.get("choice") and q.get("text")
            for k, v in (("choice", q.get("pick")), ("text", q.get("answer"))):
                if q.get(k) and v:
                    at = (q["sheet"], *q[k])
                    if at in put_in and k == "choice":
                        raise Bad(f"#{q['n']} shares its answer cell with an earlier question. Skip one of them")
                    if at in put_in:  # one box merged over several questions
                        p = first.pop(at, None)
                        under = lambda q, v: f"{q.get('id') or '#' + str(q['n'])}:" + (" " if rich.lines(v)[0][0] == "p" else "\n") + v
                        put_in[at] = (under(p, put_in[at]) if p else put_in[at]) + "\n" + under(q, v)
                    else:
                        first[at] = q
                        put_in[at] = v
            for k, v in q.get("extra", {}).items():
                if v:
                    put_in[q["sheet"], q["row"], files.col(k)] = v
        if f.kind != "word":
            put_in = {k: rich.flat(v) for k, v in put_in.items()}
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
    still = unread(f, {(q["sheet"], *q[k]) for q in J["questions"] for k in ("choice", "text") if q.get(k)}) if J["kind"] != "list" else []
    if still:
        print(f"STILL EMPTY, and not among the questions: {'; '.join(still[:12])}{f' and {len(still) - 12} more' if len(still) > 12 else ''}. Tell the user, who has to see to these before it goes out")
    if o.draft and any(q["state"] != "approved" for q in L):
        print(f"DRAFT: {sum(q['state'] != 'approved' for q in L)} not approved by anyone. Don't send this one")
    bare = [f"#{q['n']}" for q in L if q.get("choice") and q.get("text") and not q.get("pick")]
    if bare:
        print(f"WORDS BUT NO PICK: {', '.join(bare)}. If they insist on every cell, ask the user what to put")
    if left:
        print(f"LEFT BLANK: {', '.join('#' + str(n) for n in left)}")
    for q in J["questions"]:
        if q["state"] == "skip":
            print(f"SKIPPED #{q['n']} {short(q['q'], 80)}" + (f": {short(q['why'], 120)}" if q.get("why") else ""))
    for x, y, why in uv:
        print(f"CONTRADICTION #{x} and #{y}: {why}")
    bid.line(path, J)


def verify(old, new, put_in):
    """Every answer where it belongs, and nothing else moved."""
    wrong = []
    if old.kind == "word":
        want = collections.Counter(t for _, t, _ in old.paras if t and not files.PLACEHOLDER.fullmatch(t))
        each = lambda c: collections.Counter(x for k, n in c.items() if n > 0 for l in k.split("\n") for x in [rich.seen(l)] * n if x)
        t = next((x for x in old.sheets if x.name == "Text"), None)
        for (s, r, c), v in put_in.items():
            if s == "Text" and c == 3:
                was = old.paras[t.boxes[r][v] - 1][1]
                want[was] -= was in want
                want[files.tick(was, v) if v in files.labels(was) else v] += 1
            elif s == "Text":
                how, i = t.slots[r]
                was, v = old.paras[i][1], files.clean(v)
                want[was] -= how == "in" and was in want
                for k in old.replaced(t, r):
                    want[old.paras[k][1]] -= 1
                was = files.LEAD.match(was)[0] if how == "in" and files.LEAD.match(was) else was
                want[re.sub(r"[\s_]+$", "", was) + (" " if rich.lines(v)[0][0] == "p" else "\n") + v if how == "in" else v] += 1
        have, want = each(collections.Counter(t for _, t, _ in new.paras if t)), each(want)
        wrong += [short(k, 40) for k in (want - have)]
    for s in old.sheets:
        if s.name == "Text":
            continue
        t = next((x for x in new.sheets if x.name == s.name), None)
        if not t:
            return [s.name]
        want = dict(s.cells)
        one = {(r, c): files.clean(v) for (n, r, c), v in put_in.items() if n == s.name}
        want.update({k: v for k, v in one.items() if files.marked(s, *k, v)})
        want.update(s.becomes({k: v for k, v in one.items() if not files.marked(s, *k, v)}))
        for k in set(want) | set(t.cells):
            if k in s.formulas:
                if k not in t.formulas:
                    wrong.append(f"{s.name} {letter(k[1])}{k[0]}")
                continue  # its result may follow from an answer
            x, y = (rich.seen(files.clean(z.get(k, ""))) for z in (want, t.cells))
            if x != y and not (old.kind == "csv" and y == "'" + x):
                wrong.append(f"{s.name} {letter(k[1])}{k[0]}")
    return wrong


def keep(o):
    b = Book(o.dir)
    path, J = job(b, o.job)
    n, called, off, short_ = collections.Counter(), shelf(J), [], []
    for q in J["questions"]:
        if q["state"] != "approved":
            continue
        a, pick = q.get("answer", ""), q.get("pick", "")
        lq, la, about = masked(b, called[q["n"]], a or pick, [J["customer"]])
        why = shaky(b, q)
        for x in [b.items[i] for i in sorted(b.asked.get(same(lq), ())) if b.items[i].get("about", "") == about and gist(b.items[i]["a"]) != gist(la) or b.items[i].get("gone")]:
            if not why and b.since(x["id"], q):  # never over something newer
                why = [change((x["id"], "", b.says(x["id"])))]
        if why:
            off.append((q["n"], why))
            continue
        src = [b.items[i] for i in q["from"] if i in b.items]
        if src and not src[0].get("gone") and same(named(src[0]["a"], J["customer"])) == same(a or src[0]["a"]) and lean(src[0].get("pick"), src[0]["a"]) == lean(pick, a):
            x = src[0]
            if same(lq) not in [same(s) for s in [x["q"]] + x.get("also", [])] and same(called[q["n"]]) == same(whole(q)):
                b.write(x["id"], also=x.get("also", []) + [lq])
                n["another way of asking"] += 1
            if not b.stale(x) or q.get("by"):
                b.write(x["id"], on=max(min(x["on"], str(today())), q["on"]), by=q["by"], source=f"Sent to {J['customer']}", **({"until": ""} if b.stale(x) and x.get("until") else {}))
            n["used again"] += 1
            continue
        t = next((x for x in src if x in b.twins(lq)), None)
        if t and lean(t.get("pick"), t["a"]) in (lean(pick, a), "") and len(la) < .8 * len(t["a"]) and set(words(la)) <= set(words(t["a"] + " " + t["q"])) | {"yes", "no"} and not (set(re.findall(r"\w+", plainly(la))) ^ set(re.findall(r"\w+", plainly(t["a"])))) & OPPOSITE:
            n["used again"] += 1
            short_.append(f"#{q['n']}")
            continue
        until = min([x["until"] for x in src if x.get("until")] + [b.replies[i]["until"] for i in q["from"] if i in b.replies and b.replies[i].get("until")], default="")
        what, i, old = add_item(b, lq, la, pick, f"Sent to {J['customer']}", q["on"], by=q["by"], topic=b.mask(q.get("section", ""), J["customer"]), until=until, about=about, stack=next((x["stack"] for x in src if x.get("stack")), ""), drawn={k: v for k, v in (q.get("drawn") or {}).items() if k not in {x["id"] for x in b.twins(lq)}})
        n[what] += 1
        if what == "changed":
            print(f"{i} CHANGED {short(old['q'], 80)}\n   was: {short(old['a'])}\n   now: {short(a or pick)}")
    if short_:
        print(f"A shorter form of what the library says, so the library keeps its own: {' '.join(short_)}")
    for q in J["questions"]:  # the library now says what was approved here
        if q["state"] == "approved" and q["n"] not in dict(off) and "drawn" in q:
            q["drawn"], q["seq"] = b.drawn(q["from"]), len(b.log)
    b.commit()
    save(os.path.join(path, "job.json"), J)
    print("Library: " + (", ".join(f"{v} {k}" for k, v in n.items()) or "nothing approved to keep"))
    if off:
        print("NOT KEPT, because what they came from, or the answer in the library, was changed after they were approved:")
        for k, why in off:
            print(f"  #{k} {'; '.join(why)}")


def forget(o):
    b = Book(o.dir)
    if not o.yes:
        raise Bad(f"this erases {o.job} and its files for good. The library keeps what it learned. Add --yes")
    d = job_dir(b, o.job)
    if not load(os.path.join(d, "live.json"), {"down": 1}).get("down"):
        print("NOTE: its live page is still up, with the questions and answers on it. Only deleting the page takes it down")
    for x in os.listdir(d):
        x = os.path.join(d, x)
        if os.path.isdir(x):
            shutil.rmtree(x)
        elif os.path.basename(x) != "job.json":
            os.remove(x)
    shutil.rmtree(d)
    if os.path.exists(b.p("answers.html")):  # a page made earlier may show it. view makes it again
        os.remove(b.p("answers.html"))
    print(f"Erased {os.path.basename(d)}")


def view(o):
    import page
    b = Book(o.dir)
    path, J = job(b, o.job) if o.job else (b.root, None)
    out = o.out or os.path.join(path, "answers.html")  # with the questionnaire, so that it goes when that is forgotten
    page.write(sys.modules[__name__], b, J, out)
    print(f"Wrote {out}")


def live(o):
    import live as page
    b = Book(o.dir)
    path, J = job(b, o.job)
    me = sys.modules[__name__]
    return page.out(me, b, J, path) if o.what == "out" else page.down(me, path) if o.what == "down" else page.back(me, b, J, path, o)


def repair(o):
    """Shows damaged lines in the library, and with --yes puts them aside so that the rest opens again."""
    p = os.path.join(o.dir, "library.jsonl")
    good, bad, cut = lines(p)
    twice = [e for e in good if e.get("twice")]
    if not bad and not cut and not twice:
        print(f"Nothing is damaged. {many(len(good), 'change')} read")
        return
    L = [l.decode("utf-8", "replace") for _, l in bad] + ([cut[1].decode("utf-8", "replace")] if cut else [])
    print(f"{many(len(good), 'change')} can be read, {len(L)} can't" + (":" if L else ""))
    for e in twice:
        print(f"  TWO DIFFERENT ANSWERS ARE CALLED {e['id']}. The second is: {short(e['set']['q'], 100)}: {short(e['set'].get('a', ''), 100)}. It will get a number of its own")
    for l in L[:20]:
        print("  " + short(l, 300))
    if not o.yes:
        print("If one of these retired or changed an answer, that is lost and the older answer comes back. To put them aside and open the rest: repair --yes")
        return
    top, new = max(int(e["id"][1:]) for e in good), {}
    for e in good:
        if e.pop("twice", 0):
            top += 1
            new[e["id"]] = f"A{top}"
        e["id"] = new.get(e["id"], e["id"])  # what follows a second answer was said about that one
    n = 1
    while os.path.exists(f"{p}.{n}.bak"):
        n += 1
    shutil.copyfile(p, f"{p}.{n}.bak")
    if L:
        put(os.path.join(o.dir, "library.damaged.txt"), "\n".join(L) + "\n")
    put(p, "".join(json.dumps(e, ensure_ascii=False) + "\n" for e in good))
    print(f"Repaired. The library as it was is in {os.path.basename(p)}.{n}.bak" + (", the damaged lines in library.damaged.txt" if L else "") + (f". New numbers: {', '.join(f'{k} is now {v}' for k, v in new.items())}. A questionnaire that used one of these has to be looked at again" if new else ""))


PAGE = 27000  # what Claude can read of one command before the middle goes missing


def paged(o):
    """Runs the command. A very long output stops at a line and says so, instead of being cut somewhere by whatever reads it."""
    real, sys.stdout = sys.stdout, io.StringIO()
    try:
        return o.fn(o) or 0
    finally:
        s, sys.stdout = sys.stdout.getvalue(), real
        if len(s) > PAGE and not o.full:
            at = s.rfind("\n", 0, PAGE - 2500) + 1
            tail = s.rstrip("\n").split("\n")[-3:]
            print(s[:at] + f"\nCUT HERE: {s[at:].count(chr(10))} more lines. Ask for fewer at a time (some numbers, --n, --topic), or put --full before the command and send the output to a file\n\n" + "\n".join(short(x, 500) for x in tail))
        else:
            real.write(s)
        real.flush()


READS = ("export-library", "look", "find", "list", "upkeep", "next", "status", "show", "history", "view", "sheet")


def main(argv=None):
    for s in (sys.stdout, sys.stderr):
        if hasattr(s, "reconfigure"):
            s.reconfigure(encoding="utf-8", errors="replace")
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--dir", default="answers", help="the answers folder")
    p.add_argument("--full", action="store_true", help="never cut a long output short")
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
    cmd("look", look, ("file", {}), ("--sheet", {}), ("--row", dict(type=int, default=1)), num(60))
    cmd("learn", learn, ("file", {}), ("--customer", dict(required=True)), ON, M, LK, AL, num(8))
    cmd("import", import_, ("file", {}), ("--from", dict(dest="source", required=True, help="the tool it comes from, such as Loopio")), ("--dates", dict(help="a second export of the same library that has the review dates")), ("--on", dict(help="for answers without a date of their own")), LK, num(8))
    cmd("export-library", export_library, ("--out", dict(required=True, help="a file ending in .xlsx, .csv or .json")))
    cmd("doc", doc, ("file", {}), ("--title", {}), ON, UN)
    cmd("add", add, ("--q", dict(required=True)), ("--a", dict(required=True)), ("--pick", {}), BY, ("--source", {}), ("--on", dict(default="today")), UN, ("--note", dict(help="shown to whoever uses the answer")))
    for w in ("retire", "restore", "fresh", "history"):
        cmd(w, edit, ("id", dict(nargs="+")), ("--why", {}), BY, UN)
        S.choices[w].set_defaults(what=w)
    cmd("find", find, ("q", dict(nargs="+", help="a question, or the numbers of answers to show whole: A12 A40")), num(6))
    cmd("list", list_, ("about", dict(nargs="*", help="only questions with one of these words, or a word that means the same")), ("--topic", dict(help="only this topic")), ("--all", dict(action="store_true", help="every question, however many")), ("--after", dict(help="go on after this one, such as A230")))
    cmd("dismiss", dismiss, ("ids", dict(nargs=2, help="the two numbers of a pair upkeep shows")), BY)
    cmd("upkeep", upkeep, num(20), ("--owner", dict(help="only the answers of this person")))
    cmd("open", open_job, ("file", {}), ("--customer", dict(required=True)), ("--due", {}), ("--name", dict(help="what to call this job")), M, LK, AL, OV, ("--limit", dict(help='length limit for every answer: "300 char" or "200 word"')), num(60))
    cmd("next", next_, JOB, num(8), ("--top", dict(type=int, default=4, help="sources shown per question (4)")), ("--only", dict(type=int, nargs="+")))
    cmd("fill", fill, JOB, ("file", dict(nargs="?", default="-")), ("--same", dict(action="store_true")), OV)
    cmd("status", status, ("job", dict(nargs="?")))
    cmd("show", show, JOB, ("n", dict(nargs="*")))
    cmd("sheet", sheet, JOB, ("who", {}), ("--review", dict(action="store_true", help="every draft, to approve")), ("--only", dict(type=int, nargs="+", help="with --review, just these questions")), ("--by-day", {}), ("--out", {}))
    cmd("back", back, JOB, ("file", {}), ("--by", dict(required=True)))
    cmd("approve", approve, JOB, ("n", dict(nargs="*")), BY, ("--clean", dict(action="store_true")), ("--over", dict(action="store_true", help="these numbers are still right, although what they came from has changed")))
    cmd("export", export, JOB, ("--out", {}), ("--draft", dict(action="store_true")))
    cmd("keep", keep, JOB)
    cmd("forget", forget, JOB, ("--yes", dict(action="store_true")))
    cmd("repair", repair, ("--yes", dict(action="store_true")))
    cmd("view", view, ("job", dict(nargs="?")), ("--out", {}))
    bid.commands(cmd, sys.modules[__name__])
    cmd("live", live, JOB, ("what", dict(choices=["out", "back", "down"])), ("files", dict(nargs="*", help="with back: what the page's database gave")), ("--take", dict(action="append", help='use the page\'s answer: 4, or "4:Priya Nair"')), ("--keep", dict(nargs="+", help="keep the answer here: 4 9")), ("--who", dict(action="append", help='who a sign-in is: "u_abc=Priya Nair"')))
    o = p.parse_args(argv)
    try:
        if o.cmd in READS:
            return paged(o)
        with Turn(o.dir):
            return paged(o)
    except Bad as e:
        print(f"Not done: {e}", file=sys.stderr)
        return 1
    except (IsADirectoryError, NotADirectoryError) as e:
        print(f"Not done: {e.filename} is a folder where a file was expected, or the other way round", file=sys.stderr)
        return 1
    except PermissionError as e:
        print(f"Not done: can't open or save {e.filename}. If it is open in Excel or Word, close it there first", file=sys.stderr)
        return 1
    except BrokenPipeError:  # the reader, such as head, had seen enough
        os.dup2(os.open(os.devnull, os.O_WRONLY), 1)
        return 0
    except FileNotFoundError as e:
        print(f"Not done: there is no {e.filename}", file=sys.stderr)
        return 1
    except OSError as e:
        print(f"Not done: {e.strerror or e}{': ' + str(e.filename) if e.filename else ''}. Nothing half-written was left behind", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
