"""How a folder name is made shorter, one gentle step at a time.

The steps, mildest first:
  1. tidy:   squeeze repeated spaces and separators, trim the ends
  2. filler: drop little words (the, and, of, for...) from the middle of the name
  3. abbrev: shorten long common words (Department -> Dept, Documents -> Docs...)
  4. trim:   cut the name back at a word boundary, keeping a date or number at its end

A name never becomes empty, never ends in a space or dot, and is never a name Windows reserves.
"""
import re

BAD = set('<>:"/\\|?*') | {chr(c) for c in range(32)}
RESERVED = {"con", "prn", "aux", "nul"} | {f"com{i}" for i in range(1, 10)} | {f"lpt{i}" for i in range(1, 10)}

FILLER = {"the", "and", "of", "for", "a", "an", "to", "in", "on", "at", "with", "from", "by", "&"}

ABBREV = {
    "account": "Acct", "accounts": "Accts", "accounting": "Acctg", "administration": "Admin", "administrative": "Admin",
    "agreement": "Agmt", "agreements": "Agmts", "analysis": "Anlys", "application": "App", "applications": "Apps",
    "approved": "Apprvd", "archive": "Arch", "archived": "Arch", "assessment": "Assmt", "assessments": "Assmts",
    "associates": "Assoc", "association": "Assoc", "attachments": "Attach", "background": "Bkgd", "backup": "Bkp",
    "building": "Bldg", "business": "Bus", "certificate": "Cert", "certificates": "Certs", "committee": "Cttee",
    "communication": "Comms", "communications": "Comms", "company": "Co", "completed": "Done", "compliance": "Compl",
    "confidential": "Conf", "construction": "Constr", "contract": "Contr", "contracts": "Contrs", "correspondence": "Corresp",
    "customer": "Cust", "customers": "Custs", "department": "Dept", "departments": "Depts", "description": "Desc",
    "design": "Dsgn", "development": "Dev", "document": "Doc", "documents": "Docs", "documentation": "Docs",
    "drawing": "Dwg", "drawings": "Dwgs", "education": "Educ", "electrical": "Elec", "engineering": "Eng",
    "environment": "Env", "environmental": "Env", "equipment": "Equip", "estimate": "Est", "estimates": "Ests",
    "executive": "Exec", "external": "Ext", "finance": "Fin", "financial": "Fin", "government": "Govt",
    "information": "Info", "infrastructure": "Infra", "inspection": "Insp", "inspections": "Insps", "installation": "Install",
    "insurance": "Ins", "internal": "Int", "international": "Intl", "invoice": "Inv", "invoices": "Invs",
    "maintenance": "Maint", "management": "Mgmt", "manager": "Mgr", "manufacturing": "Mfg", "marketing": "Mktg",
    "mechanical": "Mech", "meeting": "Mtg", "meetings": "Mtgs", "minutes": "Mins", "miscellaneous": "Misc",
    "number": "No", "operations": "Ops", "organisation": "Org", "organization": "Org", "original": "Orig",
    "payroll": "Pay", "personal": "Pers", "personnel": "Pers", "photographs": "Photos", "pictures": "Pics",
    "planning": "Plan", "presentation": "Pres", "presentations": "Pres", "procedure": "Proc", "procedures": "Procs",
    "procurement": "Procure", "production": "Prod", "programme": "Prog", "program": "Prog", "project": "Proj",
    "projects": "Projs", "property": "Prop", "proposal": "Prop", "proposals": "Props", "purchase": "Purch",
    "purchasing": "Purch", "quality": "QA", "quotation": "Quote", "quotations": "Quotes", "received": "Recd",
    "records": "Recs", "reference": "Ref", "references": "Refs", "regulations": "Regs", "report": "Rpt",
    "reports": "Rpts", "requirements": "Reqs", "research": "Rsch", "resources": "Res", "review": "Rev",
    "revision": "Rev", "safety": "Sfty", "schedule": "Sched", "schedules": "Scheds", "section": "Sect",
    "service": "Svc", "services": "Svcs", "specification": "Spec", "specifications": "Specs", "standard": "Std",
    "standards": "Stds", "statement": "Stmt", "statements": "Stmts", "submission": "Sub", "submissions": "Subs",
    "supplier": "Supp", "suppliers": "Supps", "technical": "Tech", "technology": "Tech", "template": "Tmpl",
    "templates": "Tmpls", "temporary": "Temp", "training": "Trng", "transport": "Trans", "version": "Ver",
    "january": "Jan", "february": "Feb", "march": "Mar", "april": "Apr", "june": "Jun", "july": "Jul",
    "august": "Aug", "september": "Sep", "october": "Oct", "november": "Nov", "december": "Dec",
    "monday": "Mon", "tuesday": "Tue", "wednesday": "Wed", "thursday": "Thu", "friday": "Fri",
    "saturday": "Sat", "sunday": "Sun",
}

STEPS = ("tidy", "filler", "abbrev")
_WORD = re.compile(r"[A-Za-zÀ-ɏ']+")
_TAIL = re.compile(r"[\s_\-.]*(\(?\d{1,4}(?:[\s_\-.]\d{1,4}){0,2}\)?)$")      # a year, date or number at the end


def safe(name: str) -> str:
    """Strip what Windows refuses at the end of a name; never empty, never reserved."""
    n = name.rstrip(" .").lstrip(" ")
    if not n:
        n = "_"
    if n.split(".")[0].lower() in RESERVED:
        n = "_" + n
    return n


def valid(name: str) -> str:
    """'' when the name is fine, else why not."""
    if not name or name != name.strip() or name.endswith("."):
        return "a folder name can't be empty, or start or end with a space, or end with a dot"
    if any(c in BAD for c in name):
        return "that name has a character Windows can't use ( < > : \" / \\ | ? * )"
    if name.split(".")[0].lower() in RESERVED:
        return f"Windows reserves the name {name.split('.')[0].upper()}"
    return ""


def tidy(name: str) -> str:
    n = re.sub(r"\s+", " ", name)
    n = re.sub(r"([_\-.])\1+", r"\1", n)              # __ -> _, -- -> -
    n = re.sub(r"\s*([_\-])\s*(?=[_\-])", "", n)      # " - _" runs collapse
    n = re.sub(r"\s+-\s+", " - ", n)
    return safe(n.strip(" _-"))


def drop_filler(name: str) -> str:
    words = name.split(" ")
    if len(words) < 3:
        return name
    keep = [words[0]] + [w for w in words[1:-1] if w.lower() not in FILLER] + [words[-1]]
    return safe(" ".join(keep))


def _case_like(src: str, short: str) -> str:
    if src.isupper() and len(src) > 1:
        return short.upper()
    if src.islower():
        return short.lower()
    return short


def abbreviate(name: str) -> str:
    def sub(m):
        w = m.group(0)
        s = ABBREV.get(w.lower())
        return _case_like(w, s) if s and len(s) < len(w) else w
    return safe(_WORD.sub(sub, name))


def step(name: str, which: str) -> str:
    return {"tidy": tidy, "filler": drop_filler, "abbrev": abbreviate}[which](name)


def ladder(original: str, level: int) -> str:
    """The original name after the first `level` steps (0 = unchanged)."""
    n = original
    for s in STEPS[:level]:
        n = step(n, s)
    return n


def trim(name: str, maxlen: int, minlen: int = 8) -> str:
    """Cut the name back to at most maxlen (never below minlen), at a word boundary where it can,
    keeping a year, date or number at its end."""
    maxlen = max(maxlen, minlen)
    if len(name) <= maxlen:
        return name
    head, tail = name, ""
    m = _TAIL.search(name)
    if m and m.start() > 0 and len(m.group(1)) + 4 <= maxlen:
        head, tail = name[:m.start()], " " + m.group(1)
    room = max(maxlen - len(tail), 1)
    cut = head[:room]
    if len(head) > room:
        sp = max(cut.rfind(" "), cut.rfind("_"), cut.rfind("-"))
        if sp >= room * 0.6:
            cut = cut[:sp]
    cut = cut.rstrip(" _-.,;")
    return safe((cut + tail) if cut else name[:maxlen])
