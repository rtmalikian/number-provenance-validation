#!/usr/bin/env python3
"""Number & Quote Provenance Gate — fail-closed, revise-until-accurate.

Raphael's rule (2026-12-19): every number or quoted value in a systematic
review or paper must be certain to have come from a source, never invented.
A dedicated validation agent loops until valid. A FAIL does not terminally
block the paper: it returns the manuscript for revision with a structured
revision brief, the author revises, and the FULL validation re-runs. The
loop repeats until accurate. No manuscript ships, deposits, or submits
while this gate FAILs, and no failure may be waived.

This script is the deterministic half of the system. It cannot by itself
prove a quote is real (the validation agents open the sources), but it
enforces what agents cannot talk their way around:
  - 100% extraction coverage: every numeric token in the manuscript has a
    ledger row. An unledgered number is a FAIL.
  - Quote certainty: every EXTERNAL_QUOTE row carries a verbatim quote
    (with surrounding words) that literally contains the value, a source
    identifier, and a locator (page / table / figure / cell / line).
  - Own-data certainty: every OWN_DATA row points at an existing dataset
    or analysis file and a cell/line containing the value.
  - Derived certainty: every DERIVED row shows its formula and inputs;
    the script recomputes it and checks rounding tolerance.
  - Consistency: the same claim_key carries the same value everywhere
    (abstract = results = tables = figures = conclusions), allowing
    rounding-equivalent restatements (19.35 vs 19.4) but never drift.
  - Stale-number ban: superseded values listed per paper never reappear
    as current claims (global or claim-scoped bans; labelled historical
    mentions only).
  - Citation ledger completeness: every reference has a verification row.
  - Denominator binding (2026-12-19 v2): every percentage accounts for
    its numerator and denominator; own-data percentages must recompute
    from counts, external percentages must quote the denominator or
    state explicitly that the source reports percent only.
  - Interval integrity (v2): ranges are ordered; a claim_key ending
    _estimate lies inside its _ci sibling; a _pi sibling is at least as
    wide as its _ci sibling.
  - Scale honesty (v2): a quote matching only after percent/proportion
    rescaling (0.194 proving 19.4%) must declare the conversion.
  - Citation proximity (v2): external numbers carry a citation in the
    nearby text or a written proximity explanation (table title,
    preceding sentence) the adversary can check.
  - Source pinning (v2): local sources are SHA-256 pinned in the ledger
    (pin-sources); a source file changed after validation FAILs.
  - PDF reconciliation (v2): the built PDF is token-diffed against the
    manuscript source; claim numbers dropped or introduced by the build
    FAIL, figure numbers must be accounted in figure-data.csv.
  - Selftest (v2): seeded-error mutations prove the gate still catches
    hallucinated values, swapped denominators, inverted intervals,
    stale values, short quotes, and fabricated citations.

Ledger schema (CSV, one row per extracted token):
  id, token_raw, value_normalized, context_snippet, location, claim_key,
  category, source_id, source_locator, verbatim_quote_or_cell,
  retrieval_date, source_hash, formula, inputs, status, validator, loop,
  notes
Claim-key interval convention: <claim>_estimate, <claim>_ci, <claim>_pi.
Figure data (optional provenance/figure-data.csv):
  figure, label, value, claim_key
Categories: OWN_DATA | EXTERNAL_QUOTE | DERIVED | BIBLIOGRAPHIC |
            STRUCTURAL_ALLOWLIST
Statuses:   VERIFIED | MISMATCH | UNVERIFIED | REMOVED
Only VERIFIED (or STRUCTURAL_ALLOWLIST with a reason in notes) passes.

Citation ledger schema (CSV, one row per reference):
  ref_id, citation_text, doi_or_pmid_or_url, verified_against,
  authors_match, year_match, title_match, claim_support, status, notes

Commands:
  extract <manuscript.md|.txt|.pdf> --out <ledger.csv>
  check   <manuscript> <ledger.csv> [--citations <citation_ledger.csv>]
          [--stale <stale_numbers.txt>] [--brief <revision_brief.md>]
  check-pdf <manuscript.md> <manuscript.pdf> [--figure-data <csv>]
  pin-sources <ledger.csv> [--base <dir>]
  selftest
  summarize <ledger.csv> | propagate <ledger.csv>
  recompute-pct <numerator> <denominator> [--decimals 1]

Exit 0 = PASS (accurate, may proceed). Exit 1 = FAIL (return for revision;
brief written when --brief is given). Exit 2 = usage / IO error.
Protocol: ~/workspace/publications/weekly-series/provenance-validation/PROTOCOL.md
"""
import csv
import hashlib
import re
import subprocess
import sys
from pathlib import Path

# ---------------------------------------------------------------- extraction

WORD_NUMBERS = {
    "zero": 0, "one": 1, "two": 2, "three": 3, "four": 4, "five": 5,
    "six": 6, "seven": 7, "eight": 8, "nine": 9, "ten": 10,
    "eleven": 11, "twelve": 12, "thirteen": 13, "fourteen": 14,
    "fifteen": 15, "sixteen": 16, "seventeen": 17, "eighteen": 18,
    "nineteen": 19, "twenty": 20, "thirty": 30, "forty": 40,
    "fifty": 50, "sixty": 60, "seventy": 70, "eighty": 80, "ninety": 90,
    "hundred": 100, "thousand": 1000,
}
# Compound word numbers such as seventy-eight, twenty-five.
WORD_NUM_RE = re.compile(
    r"\b(?:seventy|eighty|ninety|twenty|thirty|forty|fifty|sixty)"
    r"[- ](?:one|two|three|four|five|six|seven|eight|nine)\b"
    r"|\b(?:" + "|".join(WORD_NUMBERS) + r")\b",
    re.I,
)

# Numeric tokens: ranges first, then fractions, percentages, decimals,
# comma integers, plain integers. Citation brackets [12] are captured as
# structural tokens so the ledger must account for them explicitly.
TOKEN_RE = re.compile(
    r"(?P<range>[-−]?\d[\d,]*\.?\d*\s*(?:to|–|—|-)\s*[-−]?\d[\d,]*\.?\d*)"
    r"|(?P<fraction>\b\d[\d,]*\s*/\s*\d[\d,]*\b)"
    r"|(?P<percent>[-−]?\d[\d,]*\.?\d*\s*%)"
    r"|(?P<pvalue>\bp\s*[<=>]\s*0?\.\d+\b)"
    r"|(?P<decimal>[-−]?\d[\d,]*\.\d+\b)"
    r"|(?P<comma_int>\b\d{1,3}(?:,\d{3})+\b)"
    r"|(?P<integer>\b\d+\b)",
    re.I,
)

DOI_RE = re.compile(r"10\.\d{4,9}/[^\s\"'<>)\]]+", re.I)
ORCID_RE = re.compile(r"\b\d{4}-\d{4}-\d{4}-\d{3}[\dX]\b")
CITATION_MARKER_RE = re.compile(r"\[(\d+(?:\s*[-,]\s*\d+)*)\]")


def read_text(path: str) -> str:
    p = Path(path)
    if p.suffix.lower() == ".pdf":
        r = subprocess.run(["pdftotext", "-layout", path, "-"],
                           capture_output=True, text=True)
        if r.returncode != 0:
            raise SystemExit(f"pdftotext failed for {path}: {r.stderr[:300]}")
        return r.stdout
    return p.read_text(encoding="utf-8", errors="replace")


def normalize_value(raw: str) -> str:
    s = raw.strip().replace(",", "").replace("−", "-").replace("–", "-")
    s = s.replace("—", "-").replace("%", "").strip()
    s = re.sub(r"\s+", "", s)
    s = re.sub(r"(?i)to", "-", s) if re.fullmatch(r"-?[\d.]+to-?[\d.]+", s) else s
    return s


def context_hash(context: str, token: str) -> str:
    return hashlib.sha256(f"{token}::{context}".encode()).hexdigest()[:12]


def extract_tokens(text: str):
    """Yield token dicts in document order. Skips fenced code blocks and
    URLs (their digits are addresses, not claims) but records DOIs/ORCIDs
    as single bibliographic tokens."""
    lines = text.splitlines()
    tokens = []
    section = ""
    in_fence = False
    in_comment = False
    seen_spans = []  # (line_idx, start, end) already claimed by DOI/ORCID
    for li, line in enumerate(lines, start=1):
        if line.strip().startswith("```"):
            in_fence = not in_fence
            continue
        if in_fence:
            continue
        # HTML comments are build instructions, not manuscript claims.
        # Figure data parked in comments belongs in figure-data.csv,
        # where the gate verifies it against ledger claims.
        if in_comment:
            if "-->" in line:
                in_comment = False
                line = line.split("-->", 1)[1]
            else:
                continue
        while "<!--" in line:
            pre, rest = line.split("<!--", 1)
            if "-->" in rest:
                line = pre + rest.split("-->", 1)[1]
            else:
                line = pre
                in_comment = True
                break
        m = re.match(r"^#{1,6}\s+(.*)$", line.strip())
        if m:
            section = m.group(1).strip()[:80]
        claimed = []
        for rx, kind in ((DOI_RE, "DOI"), (ORCID_RE, "ORCID")):
            for dm in rx.finditer(line):
                claimed.append((dm.start(), dm.end()))
                ctx = line[max(0, dm.start() - 60): dm.end() + 60].strip()
                tokens.append({
                    "token_raw": dm.group(0), "kind_hint": kind,
                    "location": f"line {li}", "section": section,
                    "context_snippet": ctx,
                })
        # Blank URLs so their digits are not extracted as claims.
        work = re.sub(r"https?://\S+", lambda mm: " " * len(mm.group(0)), line)
        for cm in CITATION_MARKER_RE.finditer(work):
            claimed.append((cm.start(), cm.end()))
            ctx = work[max(0, cm.start() - 60): cm.end() + 60].strip()
            tokens.append({
                "token_raw": cm.group(0), "kind_hint": "CITATION_MARKER",
                "location": f"line {li}", "section": section,
                "context_snippet": ctx,
            })
        for tm in TOKEN_RE.finditer(work):
            if any(tm.start() < e and tm.end() > s for s, e in claimed):
                continue
            kind = tm.lastgroup or "number"
            ctx = work[max(0, tm.start() - 70): tm.end() + 70].strip()
            tokens.append({
                "token_raw": tm.group(0).strip(), "kind_hint": kind,
                "location": f"line {li}", "section": section,
                "context_snippet": ctx,
            })
        for wm in WORD_NUM_RE.finditer(work):
            # Only keep word numbers that carry a count or quantity nearby;
            # bare rhetorical uses ("one of the") still get ledgered so the
            # validator, not the script, decides allowlist vs claim.
            ctx = work[max(0, wm.start() - 70): wm.end() + 70].strip()
            tokens.append({
                "token_raw": wm.group(0), "kind_hint": "word_number",
                "location": f"line {li}", "section": section,
                "context_snippet": ctx,
            })
    tokens.sort(key=lambda t: (int(t["location"].split()[1]),))
    for i, t in enumerate(tokens, start=1):
        t["id"] = f"N{i:04d}"
        t["value_normalized"] = normalize_value(t["token_raw"])
        t["context_hash"] = context_hash(t["context_snippet"], t["token_raw"])
    return tokens


LEDGER_FIELDS = [
    "id", "token_raw", "value_normalized", "context_snippet", "location",
    "section", "claim_key", "category", "source_id", "source_locator",
    "verbatim_quote_or_cell", "retrieval_date", "source_hash", "formula",
    "inputs", "status", "validator", "loop", "notes",
]


def cmd_extract(manuscript: str, out: str) -> int:
    text = read_text(manuscript)
    tokens = extract_tokens(text)
    with open(out, "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=LEDGER_FIELDS)
        w.writeheader()
        for t in tokens:
            w.writerow({
                "id": t["id"], "token_raw": t["token_raw"],
                "value_normalized": t["value_normalized"],
                "context_snippet": t["context_snippet"],
                "location": t["location"], "section": t["section"],
                "claim_key": "", "category": "", "source_id": "",
                "source_locator": "", "verbatim_quote_or_cell": "",
                "retrieval_date": "", "source_hash": "", "formula": "",
                "inputs": "",
                "status": "UNVERIFIED", "validator": "", "loop": "0",
                "notes": f"kind_hint={t['kind_hint']}; hash={t['context_hash']}",
            })
    # Headline lock: title + abstract tokens are listed for the adversary,
    # which must clear every headline claim explicitly (no regrouping a
    # headline number into a weaker claim after the fact).
    headline = [t for t in tokens
                if "abstract" in (t["section"] or "").lower()
                or int(t["location"].split()[1]) <= 3]
    hpath = Path(out).parent / "headline-tokens.txt"
    hpath.write_text(
        "# Headline tokens (title + abstract): adversary clears each one\n"
        + "\n".join(f"{t['id']} {t['token_raw']} ({t['location']}, "
                    f"{t['section']}) {t['context_snippet'][:100]}"
                    for t in headline) + "\n", encoding="utf-8")
    # Record which source this ledger was built from so the manuscript QA
    # gate re-checks provenance against the same text (PDF text order
    # differs from markdown line order; mixing them invalidates IDs).
    marker = Path(out).parent / "manuscript_source.txt"
    marker.write_text(str(Path(manuscript).resolve()) + "\n", encoding="utf-8")
    print(f"EXTRACTED {len(tokens)} numeric tokens -> {out}")
    print("Every token starts UNVERIFIED. The validation loop must earn "
          "each VERIFIED with a source, a locator, and a quote or cell.")
    return 0


# ------------------------------------------------------------------- checks

def word_value(text: str):
    """Numeric value of a spelled-out number ('seventy-four' -> 74,
    'Seven' -> 7), or None. Compound hundreds/thousands ('one hundred
    twenty') are summed left to right."""
    t = (text or "").strip().lower().replace("-", " ")
    parts = [w for w in t.split() if w and w != "and"]
    if not parts or any(w not in WORD_NUMBERS for w in parts):
        return None
    total, current = 0, 0
    for w in parts:
        v = WORD_NUMBERS[w]
        if v >= 100:
            current = (current or 1) * v
            if v == 1000:
                total += current
                current = 0
        else:
            current += v
    return total + current


def numeric_value(value_norm: str):
    """Float for a ledger value: digits, percents, or spelled words.
    Ranges and fractions return None (handled separately)."""
    if value_norm is None:
        return None
    v = str(value_norm).strip()
    wv = word_value(v)
    if wv is not None:
        return float(wv)
    try:
        return float(v.replace(",", ""))
    except ValueError:
        return None


def numbers_in(text: str):
    """Numbers in a quote/cell. CSV rows ('treated,72,121') tokenize as a
    comma integer, so comma-split parts are added as candidates too;
    the adversary still audits that the quote is a real source row."""
    out = []
    for m in TOKEN_RE.finditer(text or ""):
        out.append(normalize_value(m.group(0)))
        if m.lastgroup == "comma_int":
            out.extend(p for p in m.group(0).split(",") if p)
    # Spelled numbers in the quote prove digit claims and vice versa:
    # quote 'seventy-four studies' proves 74; quote '74' proves the
    # manuscript's 'seventy-four' (handled via numeric_value).
    for wm in WORD_NUM_RE.finditer(text or ""):
        wv = word_value(wm.group(0))
        if wv is not None:
            out.append(str(wv))
    return out


def _tol_for(value_norm: str) -> float:
    decimals = len(value_norm.split(".")[1]) if "." in value_norm else 0
    return 0.5 * (10 ** -decimals) + 1e-9


def quote_match_kind(value_norm: str, quote: str):
    """How the quote proves the value: 'exact', 'rounding', 'scale', or
    None. Scale means the quote carries the proportion (0.194) for a
    manuscript percent (19.4%) or the reverse; legitimate only when the
    ledger declares the conversion in notes."""
    if not quote:
        return None
    qnums = numbers_in(quote)
    if value_norm in qnums:
        return "exact"
    mv_word = numeric_value(value_norm)
    if mv_word is not None and any(
            numeric_value(q) is not None and numeric_value(q) == mv_word
            for q in qnums):
        return "exact"
    if "-" in value_norm and "/" not in value_norm and mv_word is None:
        parts = [p for p in value_norm.lstrip("-").split("-") if p]
        pvals = [numeric_value(p) for p in parts]
        if len(parts) == 2 and all(pv is not None for pv in pvals) and all(
                any(numeric_value(q) is not None
                    and abs(numeric_value(q) - pv) <= _tol_for(p)
                    for q in qnums) for p, pv in zip(parts, pvals)):
            return "rounding"
        return None
    if "/" in value_norm:
        parts = [p.strip() for p in value_norm.split("/") if p.strip()]
        return "exact" if len(parts) == 2 and all(p in qnums for p in parts) else None
    mv = numeric_value(value_norm)
    if mv is None:
        return None
    tol = _tol_for(value_norm)
    for q in qnums:
        if not _is_float(q):
            continue
        qf = float(q)
        if abs(qf - mv) <= tol:
            return "rounding"
        if abs(qf * 100.0 - mv) <= tol or abs(qf - mv / 100.0) <= tol / 100.0:
            return "scale"
    return None


def _is_float(s) -> bool:
    try:
        float(s)
        return True
    except (ValueError, TypeError):
        return False


def value_in_quote(value_norm: str, quote: str) -> bool:
    return quote_match_kind(value_norm, quote) is not None


def parse_range(token_raw: str):
    """(lower, upper) floats for a range token, or None."""
    m = re.match(r"\s*([-−]?\d[\d,]*\.?\d*)\s*(?:to|–|—|-)\s*([-−]?\d[\d,]*\.?\d*)\s*$",
                 token_raw or "")
    if not m:
        return None
    try:
        return (float(m.group(1).replace(",", "").replace("−", "-")),
                float(m.group(2).replace(",", "").replace("−", "-")))
    except ValueError:
        return None


def quote_recomputes_pct(value_norm: str, quote: str) -> bool:
    """True when two numbers in the quote recompute to the percentage
    (numerator/denominator pair), e.g. quote '72 of 121' proving 59.5%."""
    mv = numeric_value(value_norm)
    if mv is None:
        return False
    tol = _tol_for(value_norm)
    nums = []
    for q in numbers_in(quote):
        if _is_float(q):
            nums.append(float(q))
    for n in nums:
        for d in nums:
            if d > 0 and n <= d and abs(100.0 * n / d - mv) <= tol:
                return True
    return False


CITATION_NEAR_RE = re.compile(
    r"\[\d+(?:\s*[-,]\s*\d+)*\]|\([A-Z][A-Za-z'’.-]+(?: et al\.)?,? \d{4}\)"
    r"|\bdoi:\s*10\.", re.I)


def rounding_consistent(values) -> bool:
    """True when every value rounds to the same number at the coarsest
    precision present (19.35 and 19.4 agree; 19.4 and 19.5 do not)."""
    floats = []
    for v in values:
        nv = numeric_value(v)
        if nv is None:
            return len(set(values)) <= 1
        floats.append(nv)
    if not floats:
        return True
    min_dec = min(len(v.split(".")[1]) if "." in v else 0 for v in values)
    rounded = {round(f, min_dec) for f in floats}
    return len(rounded) <= 1


def recompute_derived(row) -> tuple[bool, str]:
    """Recompute DERIVED rows of the form pct(a,b), diff(a,b), ratio(a,b),
    sum(a,b,...). Inputs field: 'a=72;b=121' or '72;121'."""
    formula = (row.get("formula") or "").strip().lower()
    inputs_raw = (row.get("inputs") or "").strip()
    if not formula or not inputs_raw:
        return False, "DERIVED row missing formula or inputs"
    vals = {}
    parts = [p.strip() for p in re.split(r"[;,]", inputs_raw) if p.strip()]
    for i, p in enumerate(parts):
        if "=" in p:
            k, v = p.split("=", 1)
            vals[k.strip()] = v.strip()
        else:
            vals[chr(ord("a") + i)] = p
    nums = {}
    for k, v in vals.items():
        nv = numeric_value(v)
        if nv is None:
            mnum = re.search(r"\d[\d,]*\.?\d*", v)
            nv = float(mnum.group(0).replace(",", "")) if mnum else None
        if nv is None:
            return False, f"non-numeric derived inputs: {inputs_raw}"
        nums[k] = nv
    ordered = [nums[k] for k in sorted(nums)]
    try:
        if formula.startswith("pct"):
            got = 100.0 * ordered[0] / ordered[1]
        elif formula.startswith("diff"):
            got = ordered[0] - ordered[1]
        elif formula.startswith("ratio"):
            got = ordered[0] / ordered[1]
        elif formula.startswith("sum"):
            got = sum(ordered)
        elif formula.startswith("count"):
            # count(rows) with inputs 'n=64 counted directly in <file>':
            # the validator counted source rows; the adversary re-counts.
            mcount = re.search(r"\d[\d,]*", inputs_raw)
            if not mcount:
                return False, "count formula without a counted n in inputs"
            got = float(mcount.group(0).replace(",", ""))
        else:
            return False, f"unknown derived formula: {formula}"
    except (ZeroDivisionError, IndexError):
        return False, "derived recomputation failed (division/index)"
    mv = numeric_value(row.get("value_normalized"))
    if mv is None:
        return False, "manuscript value not numeric for recomputation"
    decimals = len(row["value_normalized"].split(".")[1]) \
        if "." in row["value_normalized"] else 0
    tol = 0.5 * (10 ** -decimals) + 1e-9
    if abs(got - mv) <= tol:
        return True, f"recomputed {got:.6g} matches {mv:g} within rounding"
    return False, f"recomputed {got:.6g} != manuscript {mv:g} (tol {tol:g})"


def load_csv(path):
    with open(path, newline="", encoding="utf-8") as f:
        return list(csv.DictReader(f))


def cmd_check(manuscript, ledger_path, citations_path=None,
              stale_path=None, brief_path=None, ledger_b_path=None,
              require_b=False) -> int:
    text = read_text(manuscript)
    text_lines = text.splitlines()
    tokens = extract_tokens(text)
    rows = load_csv(ledger_path)
    by_id = {}
    problems = []  # (id, token, location, problem, fix)
    for r in rows:
        by_id.setdefault(r.get("id", ""), []).append(r)

    # Coverage: ledger ids must match a fresh extraction exactly. A changed
    # manuscript invalidates the old ledger (new numbers, moved numbers).
    fresh_ids = {t["id"] for t in tokens}
    ledger_ids = set(by_id)
    for t in tokens:
        if t["id"] not in by_id:
            problems.append((t["id"], t["token_raw"], t["location"],
                             "no ledger row (unaccounted number)",
                             "Validator: trace to source or author removes it"))
            continue
        r = by_id[t["id"]][0]
        if normalize_value(r.get("token_raw", "")) != t["value_normalized"] \
                and (r.get("token_raw", "").strip() != t["token_raw"]):
            problems.append((t["id"], t["token_raw"], t["location"],
                             "ledger token does not match manuscript token "
                             "(manuscript changed since ledger was built)",
                             "Re-extract and re-validate in full"))
    for lid in sorted(ledger_ids - fresh_ids):
        problems.append((lid, by_id[lid][0].get("token_raw", ""), "-",
                         "ledger row has no manuscript token (stale ledger)",
                         "Re-extract and re-validate in full"))

    # Stale entries: "<value>" bans the value as any current claim;
    # "<value> @ <claim_substring>" bans it only under claim_keys
    # containing the substring (same digits may legitimately recur as a
    # different quantity, e.g. Week 10 external n=275 vs Week 9 census 275).
    stale_global = set()
    stale_scoped = []  # (value, claim_substring)
    if stale_path and Path(stale_path).exists():
        for line in Path(stale_path).read_text(encoding="utf-8").splitlines():
            s = line.strip()
            if not s or s.startswith("#"):
                continue
            body = s.split("#")[0].strip()
            if "@" in body:
                val, scope = [p.strip() for p in body.split("@", 1)]
                stale_scoped.append((normalize_value(val.split()[0]),
                                     scope.split()[0].lower()))
            elif body:
                stale_global.add(normalize_value(body.split()[0]))

    claim_values = {}
    for t in tokens:
        if t["id"] not in by_id:
            continue
        r = by_id[t["id"]][0]
        status = (r.get("status") or "").strip().upper()
        cat = (r.get("category") or "").strip().upper()
        quote = (r.get("verbatim_quote_or_cell") or "").strip()
        src = (r.get("source_id") or "").strip()
        loc = (r.get("source_locator") or "").strip()
        notes = (r.get("notes") or "").strip()
        claim_key_l = (r.get("claim_key") or "").strip().lower()
        stale_hit = t["value_normalized"] in stale_global or any(
            t["value_normalized"] == v and scope in claim_key_l
            for v, scope in stale_scoped)
        if stale_hit:
            # A superseded value may appear only as an explicitly labelled
            # historical mention, allowlisted with that reason in notes.
            historical = (cat == "STRUCTURAL_ALLOWLIST"
                          and status == "VERIFIED"
                          and "superseded" in notes.lower()
                          and "historical" in notes.lower())
            if not historical:
                problems.append((t["id"], t["token_raw"], t["location"],
                                 "STALE superseded value present as a current claim",
                                 "Replace with the corrected sourced value, "
                                 "remove it, or label it a superseded historical "
                                 "mention in text and ledger notes"))
        if status == "REMOVED":
            problems.append((t["id"], t["token_raw"], t["location"],
                             "marked REMOVED but still in manuscript",
                             "Author removes it, then re-validate"))
            continue
        if status != "VERIFIED":
            problems.append((t["id"], t["token_raw"], t["location"],
                             f"status is {status or 'blank'}, not VERIFIED",
                             "Trace to source with quote/cell, or remove"))
            continue
        if cat == "STRUCTURAL_ALLOWLIST":
            if len(notes) < 12:
                problems.append((t["id"], t["token_raw"], t["location"],
                                 "allowlisted without a stated reason",
                                 "State why this token is not an evidence claim"))
            continue
        if cat not in ("OWN_DATA", "EXTERNAL_QUOTE", "DERIVED", "BIBLIOGRAPHIC"):
            problems.append((t["id"], t["token_raw"], t["location"],
                             f"missing/invalid category: {cat or 'blank'}",
                             "Classify and trace to its source"))
            continue
        if not src:
            problems.append((t["id"], t["token_raw"], t["location"],
                             "VERIFIED without a source_id",
                             "Name the DOI/PMID/dataset file it came from"))
        if not loc:
            problems.append((t["id"], t["token_raw"], t["location"],
                             "VERIFIED without a source_locator",
                             "Give page/table/figure/cell/line in the source"))
        if cat in ("EXTERNAL_QUOTE", "OWN_DATA", "BIBLIOGRAPHIC"):
            if len(quote) < 20:
                problems.append((t["id"], t["token_raw"], t["location"],
                                 "quote/cell too short to prove provenance "
                                 "(need surrounding words, not the number alone)",
                                 "Paste the verbatim source sentence or cell row"))
            elif t["kind_hint"] not in ("DOI", "ORCID", "CITATION_MARKER"):
                kind = quote_match_kind(t["value_normalized"], quote)
                if kind is None and not (
                        t["kind_hint"] == "percent"
                        and quote_recomputes_pct(t["value_normalized"], quote)):
                    problems.append((t["id"], t["token_raw"], t["location"],
                                     "value does not appear in its quoted source text",
                                     "Correct the number to the source value, "
                                     "quote the right source, or remove"))
                elif kind == "scale" and "scale" not in notes.lower():
                    problems.append((t["id"], t["token_raw"], t["location"],
                                     "quote matches only after percent/proportion "
                                     "rescaling, undeclared",
                                     "Declare the scale conversion in notes "
                                     "(e.g. 'scale: source proportion 0.194 = 19.4%')"))
        # Denominator binding: percentages account for n and d.
        if t["kind_hint"] == "percent" and cat in ("OWN_DATA", "EXTERNAL_QUOTE"):
            has_inputs = bool((r.get("inputs") or "").strip())
            recomputes = quote_recomputes_pct(t["value_normalized"], quote)
            if cat == "OWN_DATA" and not (has_inputs or recomputes):
                problems.append((t["id"], t["token_raw"], t["location"],
                                 "own-data percentage without numerator/denominator "
                                 "recomputation",
                                 "Add formula pct(n,d) with inputs, or quote the "
                                 "count row (n of d) it recomputes from"))
            if cat == "EXTERNAL_QUOTE" and not recomputes \
                    and "denominator" not in notes.lower():
                problems.append((t["id"], t["token_raw"], t["location"],
                                 "external percentage with no denominator accounting",
                                 "Quote the n/d pair, or state in notes the "
                                 "denominator (or 'denominator: source reports "
                                 "percent only') for the adversary to confirm"))
        # Citation proximity: external numbers sit near their citation.
        if cat == "EXTERNAL_QUOTE":
            try:
                ln = int(t["location"].split()[1])
            except (ValueError, IndexError):
                ln = 0
            nearby = "\n".join(text_lines[max(0, ln - 3):ln + 2]) if ln else ""
            if not CITATION_NEAR_RE.search(nearby) \
                    and "proximity:" not in notes.lower():
                problems.append((t["id"], t["token_raw"], t["location"],
                                 "external number with no citation in nearby text",
                                 "Move the citation next to the number, or add "
                                 "'proximity: <where the citation sits>' to notes"))
        # Interval ordering: a range token must run low to high.
        # YYYY-MM dates tokenize as ranges; they are dates, not intervals.
        if t["kind_hint"] == "range" and not re.fullmatch(
                r"\d{4}-\d{1,2}", t["token_raw"].strip()):
            rng = parse_range(t["token_raw"])
            # Date ranges tokenize as year-to-day ('2019 to 22' from
            # '1 January 2019 to 22 October 2026'); a year followed by
            # a sub-100 endpoint is a date, not an inverted interval.
            if rng and rng[0] >= 1900 and rng[1] < 100:
                rng = None
            if rng and rng[0] > rng[1]:
                problems.append((t["id"], t["token_raw"], t["location"],
                                 f"range endpoints inverted ({rng[0]:g} > {rng[1]:g})",
                                 "Correct the interval from its source"))
        if cat == "OWN_DATA" and src:
            cand = Path(src).expanduser()
            if not cand.exists():
                # Allow paths relative to the manuscript folder.
                cand2 = Path(manuscript).parent / src
                if cand2.exists():
                    cand = cand2
                else:
                    problems.append((t["id"], t["token_raw"], t["location"],
                                     f"own-data source file not found: {src}",
                                     "Point at the real dataset/analysis file"))
            pinned = (r.get("source_hash") or "").strip().lower()
            if pinned and cand.exists():
                actual = hashlib.sha256(cand.read_bytes()).hexdigest()
                if actual != pinned:
                    problems.append((t["id"], t["token_raw"], t["location"],
                                     "source file changed since validation "
                                     "(SHA-256 pin mismatch)",
                                     "Re-validate against the changed source "
                                     "and re-pin with pin-sources"))
        if cat == "DERIVED" or (r.get("formula") or "").strip():
            # Any row carrying a formula must recompute, whatever its
            # category: a swapped denominator cannot hide behind OWN_DATA.
            ok, msg = recompute_derived(r)
            if not ok:
                problems.append((t["id"], t["token_raw"], t["location"],
                                 f"value fails recomputation: {msg}",
                                 "Fix inputs/formula or correct the manuscript value"))
        ck = (r.get("claim_key") or "").strip()
        if ck:
            claim_values.setdefault(ck, set()).add(t["value_normalized"])

    for ck, vals in sorted(claim_values.items()):
        if len(vals) > 1 and not rounding_consistent(vals):
            problems.append(("-", ck, "multiple locations",
                             f"same claim carries different values: {sorted(vals)}",
                             "Make abstract/results/tables/figures agree on the sourced value"))

    # Interval pairing by claim-key convention: <claim>_estimate must lie
    # inside <claim>_ci; <claim>_pi must be at least as wide as its _ci.
    def _claim_range(ck):
        for t in tokens:
            r = by_id.get(t["id"], [{}])[0]
            if (r.get("claim_key") or "").strip() == ck and t["kind_hint"] == "range":
                return parse_range(t["token_raw"])
        return None

    def _claim_value(ck):
        vals = claim_values.get(ck, set())
        for v in vals:
            if _is_float(v):
                return float(v)
        return None

    for ck in sorted(claim_values):
        if ck.endswith("_ci"):
            base = ck[:-3]
            ci = _claim_range(ck)
            est = _claim_value(base + "_estimate")
            if ci and est is not None and not (ci[0] <= est <= ci[1]):
                problems.append(("-", ck, "interval check",
                                 f"estimate {est:g} lies outside its CI "
                                 f"({ci[0]:g} to {ci[1]:g})",
                                 "Correct the estimate or interval from the analysis output"))
            pi = _claim_range(base + "_pi")
            if ci and pi and not (pi[0] <= ci[0] and pi[1] >= ci[1]):
                problems.append(("-", base + "_pi", "interval check",
                                 f"prediction interval ({pi[0]:g} to {pi[1]:g}) is "
                                 f"narrower than its CI ({ci[0]:g} to {ci[1]:g})",
                                 "Recompute the prediction interval from the analysis output"))

    # Figure-data accounting: every plotted value maps to a ledger claim.
    fig_path = Path(ledger_path).parent / "figure-data.csv"
    if fig_path.exists():
        for fr in load_csv(fig_path):
            fck = (fr.get("claim_key") or "").strip()
            fval = normalize_value(fr.get("value") or "")
            vals = claim_values.get(fck, set())
            if not fck or not vals:
                problems.append(("-", f"figure {fr.get('figure', '?')}",
                                 "figure-data.csv",
                                 f"plotted value {fr.get('value')} ({fr.get('label')}) "
                                 "has no ledger claim",
                                 "Add the figure value to the manuscript ledger "
                                 "with its claim_key, or remove it from the figure"))
            elif fval not in vals and not rounding_consistent(set(vals) | {fval}):
                problems.append(("-", f"figure {fr.get('figure', '?')}",
                                 "figure-data.csv",
                                 f"plotted value {fr.get('value')} disagrees with "
                                 f"claim {fck} values {sorted(vals)}",
                                 "Rebuild the figure from the verified claim value"))

    # Blind second-validator headline coverage (v2.2): dual validation is
    # a gate property, not a protocol promise. Every headline token
    # (title + abstract, headline-tokens.txt) must have been traced by
    # blind Validator B to a source whose quote proves the value, or
    # flagged MISMATCH by B and settled in a discrepancies record.
    # Shipping checks pass --require-b-coverage (the manuscript QA gate
    # always does), so a PASS can never rest on Validator A alone.
    prov_dir = Path(ledger_path).parent
    b_path = Path(ledger_b_path) if ledger_b_path else prov_dir / "ledgerB.csv"
    headline_ids = []
    hpath = prov_dir / "headline-tokens.txt"
    if hpath.exists():
        for line in hpath.read_text(encoding="utf-8").splitlines():
            s = line.strip()
            if s and not s.startswith("#"):
                headline_ids.append(s.split()[0])
    if not headline_ids:
        headline_ids = [t["id"] for t in tokens
                        if "abstract" in (t["section"] or "").lower()
                        or int(t["location"].split()[1]) <= 3]
    token_by_id = {t["id"]: t for t in tokens}
    if b_path.exists():
        b_by_id = {}
        for br in load_csv(b_path):
            b_by_id.setdefault(br.get("id", ""), br)
        discrepancy_text = ""
        for dpath in sorted(prov_dir.glob("discrepancies*.md")):
            discrepancy_text += dpath.read_text(encoding="utf-8",
                                                 errors="ignore")
        for hid in headline_ids:
            t = token_by_id.get(hid)
            if t is None:
                continue  # stale headline lock; coverage check flags it
            br = b_by_id.get(hid)
            if br is None:
                problems.append((hid, t["token_raw"], t["location"],
                                 "headline token never traced by blind "
                                 "Validator B (no ledgerB row)",
                                 "Validator B traces this headline token "
                                 "to an opened source, then re-validate"))
                continue
            b_status = (br.get("status") or "").strip().upper()
            b_cat = (br.get("category") or "").strip().upper()
            b_quote = (br.get("verbatim_quote_or_cell") or "").strip()
            if b_status == "VERIFIED":
                if b_cat == "STRUCTURAL_ALLOWLIST":
                    if len((br.get("notes") or "").strip()) < 12:
                        problems.append((hid, t["token_raw"], t["location"],
                                         "Validator B allowlisted a headline "
                                         "token without a stated reason",
                                         "State why this headline token is "
                                         "not an evidence claim"))
                elif not (br.get("source_id") or "").strip() or not b_quote:
                    problems.append((hid, t["token_raw"], t["location"],
                                     "Validator B marked a headline token "
                                     "VERIFIED without source and quote",
                                     "Validator B records the opened source "
                                     "and verbatim quote or cell"))
                elif not (value_in_quote(t["value_normalized"], b_quote)
                          or quote_recomputes_pct(t["value_normalized"],
                                                  b_quote)):
                    problems.append((hid, t["token_raw"], t["location"],
                                     "Validator B's quote does not prove "
                                     "the headline value",
                                     "Re-trace to a source quote containing "
                                     "the value or its recomputing inputs"))
            elif b_status == "MISMATCH":
                if hid not in discrepancy_text:
                    problems.append((hid, t["token_raw"], t["location"],
                                     "Validator B flagged this headline "
                                     "token MISMATCH and no discrepancies "
                                     "record settles it",
                                     "Reconcile A/B by re-opening the source "
                                     "and record the settlement"))
            else:
                problems.append((hid, t["token_raw"], t["location"],
                                 f"Validator B left this headline token "
                                 f"{b_status or 'blank'}, not traced",
                                 "Validator B traces this headline token "
                                 "to an opened source, then re-validate"))
    elif require_b:
        for hid in headline_ids:
            t = token_by_id.get(hid)
            if t is None:
                continue
            problems.append((hid, t["token_raw"], t["location"],
                             "blind Validator B coverage required for "
                             "shipping but no ledgerB.csv exists",
                             "Run blind Validator B over every headline "
                             "token, then re-validate"))
    else:
        print("NOTE: no ledgerB.csv; blind Validator B headline coverage "
              "not enforced in this check. Shipping requires "
              "--require-b-coverage (the manuscript QA gate passes it).")

    if citations_path:
        if not Path(citations_path).exists():
            problems.append(("-", "citations", "-",
                             "citation ledger file missing",
                             "Verify every reference and file the ledger"))
        else:
            for cr in load_csv(citations_path):
                st = (cr.get("status") or "").strip().upper()
                if st != "VERIFIED":
                    problems.append((cr.get("ref_id", "?"),
                                     (cr.get("citation_text") or "")[:60], "References",
                                     f"reference not VERIFIED (status {st or 'blank'})",
                                     "Verify against Crossref/PubMed/source or remove the citation"))
                for fld in ("authors_match", "year_match", "title_match", "claim_support"):
                    val = (cr.get(fld) or "").strip().lower()
                    ok = val in ("yes", "true", "pass")
                    if fld == "claim_support" and not ok:
                        # Validators record support in prose ('Supports X',
                        # 'Included-study reference: ...', 'Methods/guidance
                        # reference: supports ...'). Affirmative prose passes;
                        # an explicit non-support statement never does.
                        ok = (val.startswith(("supports", "included-study",
                                              "methods/guidance", "yes"))
                              and "does not support" not in val
                              and "not support" not in val)
                    if not ok:
                        problems.append((cr.get("ref_id", "?"),
                                         (cr.get("citation_text") or "")[:60], "References",
                                         f"citation check {fld} is not yes",
                                         "Correct the reference or the claim it supports"))

    total = len(tokens)
    verified = total - len({p[0] for p in problems if p[0].startswith("N")})
    if problems:
        print(f"FAIL {manuscript}: {len(problems)} problem(s); "
              f"{verified}/{total} tokens clean")
        for pid, tok, loc, prob, fix in problems[:200]:
            print(f"  - {pid} {tok!r} ({loc}): {prob} -> {fix}")
        if len(problems) > 200:
            print(f"  ... and {len(problems) - 200} more (see brief)")
        if brief_path:
            write_brief(brief_path, manuscript, problems, total, verified)
            print(f"REVISION BRIEF: {brief_path}")
        print("GATE: FAIL -> return manuscript for revision, then re-validate in full")
        return 1
    print(f"PASS {manuscript}: {total}/{total} numeric tokens verified "
          f"against sources; citations verified; no stale values")
    print("GATE: PASS")
    return 0


def write_brief(path, manuscript, problems, total, verified):
    lines = [
        "# Number provenance revision brief",
        "",
        f"Manuscript: {manuscript}",
        f"Tokens clean: {verified}/{total}. Problems: {len(problems)}.",
        "",
        "This brief returns the manuscript for revision. For each item the",
        "author agent must do exactly one of: CORRECT the number to the",
        "sourced value, REPLACE it with a sourced value, RECOMPUTE it from",
        "traced inputs, NARROW the claim so the number is no longer needed,",
        "or REMOVE the number and its claim. Explaining a number away",
        "without a source trace does not close an item. After revision the",
        "FULL validation re-runs from extraction; spot checks do not count.",
        "",
        "| ID | Token | Location | Problem | Required fix |",
        "|---|---|---|---|---|",
    ]
    for pid, tok, loc, prob, fix in problems:
        tok = str(tok).replace("|", "/")
        prob = str(prob).replace("|", "/")
        fix = str(fix).replace("|", "/")
        lines.append(f"| {pid} | {tok} | {loc} | {prob} | {fix} |")
    lines += ["", "No external step (Zenodo, GitHub, journal, OSF, HF, "
              "conference) may proceed until this gate prints PASS."]
    Path(path).write_text("\n".join(lines) + "\n", encoding="utf-8")


def cmd_check_pdf(manuscript, pdf_path, figure_data_path=None) -> int:
    """Reconcile the built PDF against the manuscript source. Claim-grade
    numbers (percent, decimal, range, fraction, p-value) present in the
    source but absent from the PDF mean the build dropped a claim;
    claim-grade numbers in the PDF but absent from the source mean the
    build or a figure introduced an unledgered number. Integers and
    word numbers are reported as warnings (page numbers, table splits,
    hyphenation make exact integer reconciliation noisy). Figure values
    listed in figure-data.csv account for PDF-only figure numbers."""
    from collections import Counter
    src_tokens = extract_tokens(read_text(manuscript))
    pdf_tokens = extract_tokens(read_text(pdf_path))
    claim_kinds = {"percent", "decimal", "fraction", "pvalue"}

    def canon(v):
        # 61.0 (PDF) and 61 (source endpoint) are the same number;
        # p=0.50 (source) and 0.5 (PDF) reconcile as one value.
        m = re.match(r"p[<=>](.*)", v or "")
        if m and _is_float(m.group(1)):
            return f"{float(m.group(1)):g}"
        if _is_float(v):
            return f"{float(v):g}"
        return v

    def is_doi_fragment(t):
        # PDF line-wrapping splits DOIs into decimal-looking fragments;
        # long-decimal identifiers are addresses, not claim numbers.
        ctx = (t.get("context_snippet") or "").lower()
        v = t["value_normalized"] or ""
        if t["kind_hint"] == "decimal" and "." in v \
                and len(v.split(".")[1]) > 6:
            return True
        if t["kind_hint"] == "percent" and v == "95":
            return True  # 95% CI label is structural; ledger check still
            # denominator-binds any genuine 95% evidence claim
        return (t["kind_hint"] == "decimal"
                and re.fullmatch(r"10\.\d{3,}", v)
                and ("doi" in ctx or "/" in ctx or "10." in ctx))

    def all_numbers(tokens):
        """Every numeric value, ranges expanded to endpoints, so a range
        split across PDF lines still reconciles endpoint by endpoint."""
        c = Counter()
        for t in tokens:
            if is_doi_fragment(t):
                continue
            if t["kind_hint"] == "range":
                rng = parse_range(t["token_raw"])
                if rng:
                    for ep in rng:
                        c[f"{ep:g}"] += 1
                    continue
            if t["kind_hint"] in claim_kinds | {"integer", "comma_int"}:
                c[canon(t["value_normalized"])] += 1
        return c

    def claim_values(tokens):
        c = Counter()
        for t in tokens:
            if t["kind_hint"] in claim_kinds and not is_doi_fragment(t):
                c[canon(t["value_normalized"])] += 1
        return c

    def soft_counter(tokens):
        c = Counter()
        for t in tokens:
            if t["kind_hint"] in ("integer", "comma_int", "word_number"):
                c[t["value_normalized"]] += 1
        return c

    fig_vals = Counter()
    fig_path = figure_data_path or str(
        Path(manuscript).parent / "provenance" / "figure-data.csv")
    if fig_path and Path(fig_path).exists():
        for fr in load_csv(fig_path):
            v = normalize_value(fr.get("value") or "")
            rng = parse_range(fr.get("value") or "")
            if rng:
                for ep in rng:
                    fig_vals[f"{ep:g}"] += 1
            else:
                fig_vals[canon(v)] += 1

    src_all, pdf_all = all_numbers(src_tokens), all_numbers(pdf_tokens)
    src_c, pdf_c = claim_values(src_tokens), claim_values(pdf_tokens)

    def present(counter, val):
        # Sign and p-value prefixes survive PDF extraction unreliably:
        # -3.5 may extract as 3.5, p=0.032 as 0.032.
        if counter[val] > 0:
            return True
        if val.startswith("-") and counter[val[1:]] > 0:
            return True
        m = re.match(r"p[<=>](.*)", val)
        if m and counter[m.group(1)] > 0:
            return True
        return any(counter[f"p{op}{val}"] > 0 for op in ("=", "<", ">"))

    problems = []
    # Source claims must survive into the PDF (count-based: a dropped
    # table row is a dropped claim occurrence).
    for val, n in sorted(src_c.items()):
        have = pdf_all[val] + (pdf_all[val[1:]] if val.startswith("-") else 0)
        m = re.match(r"p[<=>](.*)", val)
        if m:
            have += pdf_all[m.group(1)]
        if have < n:
            problems.append(f"source claim value {val!r} x{n - have} missing "
                            "from PDF (build dropped or altered a claim number)")
    src_ranges = Counter()
    for t in src_tokens:
        if t["kind_hint"] == "range":
            rng = parse_range(t["token_raw"])
            if rng:
                src_ranges[rng] += 1
    for (lo, hi), n in sorted(src_ranges.items()):
        if not (present(pdf_all, f"{lo:g}") and present(pdf_all, f"{hi:g}")):
            problems.append(f"source range {lo:g} to {hi:g} endpoints "
                            "missing from PDF (build dropped or altered "
                            "an interval)")
    # PDF claims must come from the source or accounted figure data.
    # Presence-based: figure labels legitimately repeat known claim
    # values, so excess occurrences warn rather than fail.
    year_merge_warnings = []
    pdf_contexts = {}
    for t in pdf_tokens:
        pdf_contexts.setdefault(canon(t["value_normalized"]), []).append(
            (t.get("context_snippet") or "").lower())
    for val, n in sorted(pdf_c.items()):
        if not present(src_all, val) and not present(fig_vals, val):
            ctxs = pdf_contexts.get(val, [])
            if ctxs and all(("pmid" in c or "doi" in c or "preprint" in c
                             or "10." in c) for c in ctxs):
                year_merge_warnings.append(val + " (reference DOI fragment)")
                continue
            if re.fullmatch(r"(19|20)\d\d\.\d+", val):
                # PDF layout merges reference years with volume/page
                # numbers (2025.35); bibliographic noise, not a claim.
                year_merge_warnings.append(val)
                continue
            problems.append(f"PDF claim value {val!r} x{n} absent from source "
                            "and figure-data (unledgered build/figure number)")
    for t in pdf_tokens:
        if t["kind_hint"] == "range" and ("to" in t["token_raw"] or "–" in t["token_raw"]):
            rng = parse_range(t["token_raw"])
            if rng and not present(src_all, f"{rng[0]:g}") \
                    and not present(src_all, f"{rng[1]:g}") \
                    and not present(fig_vals, f"{rng[0]:g}"):
                problems.append(f"PDF range {rng[0]:g} to {rng[1]:g} absent "
                                "from source and figure-data")
    src_s, pdf_s = soft_counter(src_tokens), soft_counter(pdf_tokens)
    warnings = []
    for val, n in sorted((src_s - pdf_s).items()):
        warnings.append(f"source integer/word value {val!r} x{n} not in PDF text")
    for val, n in sorted((pdf_s - src_s).items()):
        warnings.append(f"PDF integer/word value {val!r} x{n} not in source "
                        "(page numbers and figure axes expected here)")
    print(f"PDF RECONCILIATION {pdf_path}: source claim tokens "
          f"{sum(src_c.values())} + {sum(src_ranges.values())} ranges, "
          f"PDF claim tokens {sum(pdf_c.values())}, "
          f"figure-data values {sum(fig_vals.values())}")
    for val in year_merge_warnings:
        print(f"  warning: PDF year-merge artifact {val!r} ignored "
              "(reference-list layout)")
    for w in warnings[:40]:
        print(f"  warning: {w}")
    if len(warnings) > 40:
        print(f"  ... and {len(warnings) - 40} more warnings")
    if problems:
        for p in problems:
            print(f"  FAIL: {p}")
        print("PDF GATE: FAIL -> rebuild or ledger the figure numbers, "
              "then re-validate in full")
        return 1
    print("PDF GATE: PASS (claim numbers reconcile source to PDF)")
    return 0


def cmd_pin_sources(ledger_path, base=None) -> int:
    """SHA-256 pin every local source file in the ledger so a later
    check FAILs if a dataset or analysis file changed after validation."""
    rows = load_csv(ledger_path)
    base_dir = Path(base) if base else Path(ledger_path).parent.parent
    pinned = 0
    for r in rows:
        src = (r.get("source_id") or "").strip()
        if not src:
            continue
        cand = Path(src).expanduser()
        if not cand.exists():
            cand = base_dir / src
        if cand.exists() and cand.is_file():
            r["source_hash"] = hashlib.sha256(cand.read_bytes()).hexdigest()
            pinned += 1
    with open(ledger_path, "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=LEDGER_FIELDS)
        w.writeheader()
        for r in rows:
            w.writerow({k: r.get(k, "") for k in LEDGER_FIELDS})
    print(f"PINNED {pinned} source file(s) in {ledger_path}")
    return 0


def cmd_selftest() -> int:
    """Seeded-error mutations: the gate must PASS the clean fixture and
    FAIL every corrupted variant. Run after any gate change; a selftest
    failure means the validator itself is broken and nothing ships."""
    import tempfile
    results = []

    def run_case(name, manuscript_text, mutate, expect_pass, require_b=False):
        with tempfile.TemporaryDirectory() as td:
            td = Path(td)
            ms = td / "mini.md"
            ms.write_text(manuscript_text, encoding="utf-8")
            data = td / "data.csv"
            data.write_text("group,events,total\ntreated,72,121\n", encoding="utf-8")
            ledger = td / "ledger.csv"
            cmd_extract(str(ms), str(ledger))
            rows = load_csv(ledger)
            for r in rows:
                r["status"] = "VERIFIED"
                r["validator"] = "selftest"
                r["retrieval_date"] = "2026-12-19"
                tok = r["token_raw"]
                if tok.startswith("[") or tok.strip() == "95%":
                    r["category"] = "STRUCTURAL_ALLOWLIST"
                    r["notes"] = "citation marker or CI label, not an evidence claim"
                    r["claim_key"] = "cite"
                elif " to " in tok:
                    r["category"] = "OWN_DATA"
                    r["source_id"] = str(data)
                    r["source_locator"] = "model output interval"
                    r["verbatim_quote_or_cell"] = f"interval {tok} from model output"
                    r["claim_key"] = "treated_ci"
                elif "%" in tok or tok.replace(".", "").replace("-", "").isdigit():
                    r["category"] = "OWN_DATA"
                    r["source_id"] = str(data)
                    r["source_locator"] = "row treated"
                    r["verbatim_quote_or_cell"] = "treated,72,121 events of total"
                    r["claim_key"] = "treated_pct" if "%" in tok \
                        else f"n_{r['value_normalized']}"
                    if "%" in tok:
                        r["formula"] = "pct(a,b)"
                        r["inputs"] = "a=72;b=121"
                else:
                    r["category"] = "STRUCTURAL_ALLOWLIST"
                    r["notes"] = "structural token in selftest fixture"
                    r["claim_key"] = "struct"
            mutate(rows, td)
            with open(ledger, "w", newline="", encoding="utf-8") as f:
                w = csv.DictWriter(f, fieldnames=LEDGER_FIELDS)
                w.writeheader()
                for r in rows:
                    w.writerow({k: r.get(k, "") for k in LEDGER_FIELDS})
            stale = td / "stale.txt"
            stale.write_text("36.0 # superseded selftest pool\n", encoding="utf-8")
            cites = td / "cites.csv"
            cites.write_text(
                "ref_id,citation_text,doi_or_pmid_or_url,verified_against,"
                "authors_match,year_match,title_match,claim_support,status,notes\n"
                "1,Doe 2026,10.1000/selftest,Crossref,yes,yes,yes,yes,VERIFIED,\n",
                encoding="utf-8")
            code = cmd_check(str(ms), str(ledger), str(cites), str(stale),
                             require_b=require_b)
            ok = (code == 0) == expect_pass
            results.append((name, ok, code))
            print(f"SELFTEST {name}: gate exit {code}, expected "
                  f"{'PASS' if expect_pass else 'FAIL'} -> {'OK' if ok else 'BROKEN'}")

    clean = ("# Selftest\n\n## Abstract\n\nTreated response was 59.5% "
             "(72 of 121) [1].\n\n## Results\n\nThe treated group had "
             "72 events.\n")
    run_case("clean-passes", clean, lambda rows, td: None, True)

    def hallucinate(rows, td):
        for r in rows:
            if "%" in r["token_raw"]:
                r["token_raw"] = r["token_raw"]  # manuscript edited below
    run_case("hallucinated-value-fails",
             clean.replace("59.5%", "74.0%"), hallucinate, False)

    def swap_denominator(rows, td):
        for r in rows:
            if "%" in r["token_raw"]:
                r["inputs"] = "a=72;b=175"
    run_case("swapped-denominator-fails", clean, swap_denominator, False)

    run_case("stale-value-fails",
             clean.replace("59.5%", "36.0%"), lambda rows, td: None, False)

    def short_quote(rows, td):
        for r in rows:
            if "%" in r["token_raw"]:
                r["verbatim_quote_or_cell"] = "59.5%"
    run_case("short-quote-fails", clean, short_quote, False)

    def inverted_ci(rows, td):
        for r in rows:
            if r["token_raw"].strip() == "59.5%":
                r["claim_key"] = "treated_estimate"
    run_case("inverted-ci-fails",
             clean.replace("59.5% (72 of 121)",
                           "59.5% (95% CI 68.0 to 50.0; 72 of 121)"),
             inverted_ci, False)

    def unpinned_change(rows, td):
        for r in rows:
            if r["category"] == "OWN_DATA":
                r["source_hash"] = "0" * 64
    run_case("source-pin-mismatch-fails", clean, unpinned_change, False)

    def no_denominator(rows, td):
        for r in rows:
            if "%" in r["token_raw"]:
                r["formula"] = ""
                r["inputs"] = ""
                r["verbatim_quote_or_cell"] = "response rate 59.5 percent overall"
    run_case("missing-denominator-fails", clean, no_denominator, False)

    def spelled_row(rows, td):
        for r in rows:
            if r["token_raw"].strip().lower().startswith("seventy"):
                r["category"] = "OWN_DATA"
                r["source_id"] = str(td / "data.csv")
                r["source_locator"] = "row treated"
                r["verbatim_quote_or_cell"] = "treated,72,121 events of total"
                r["claim_key"] = "n_72"
    run_case("spelled-number-passes",
             clean.replace("72 events", "seventy-two events"),
             spelled_row, True)
    run_case("spelled-number-wrong-fails",
             clean.replace("72 events", "seventy-five events"),
             spelled_row, False)

    def date_row(rows, td):
        for r in rows:
            if r["token_raw"].strip() in ("1", "2019", "22", "2026",
                                          "2019 to 22"):
                r["category"] = "OWN_DATA"
                r["source_id"] = str(td / "data.csv")
                r["source_locator"] = "protocol eligibility window"
                r["verbatim_quote_or_cell"] = (
                    "eligibility window 1 January 2019 to 22 October 2026")
                r["claim_key"] = "eligibility_" + r["token_raw"].strip()
    run_case("date-range-passes",
             clean.replace("The treated group had 72 events.",
                           "Reports from 1 January 2019 to 22 October 2026 "
                           "were eligible. The treated group had 72 events."),
             date_row, True)

    def write_b(rows, td, drop_pct=False, corrupt_pct=False):
        b_rows = []
        for r in rows:
            br = dict(r)
            br["validator"] = "ValidatorB-selftest"
            if "%" in br["token_raw"]:
                if drop_pct:
                    continue
                if corrupt_pct:
                    br["verbatim_quote_or_cell"] = \
                        "treated,50,121 events of total"
            b_rows.append(br)
        with open(td / "ledgerB.csv", "w", newline="", encoding="utf-8") as f:
            w = csv.DictWriter(f, fieldnames=LEDGER_FIELDS)
            w.writeheader()
            for br in b_rows:
                w.writerow({k: br.get(k, "") for k in LEDGER_FIELDS})
    run_case("b-coverage-passes", clean,
             lambda rows, td: write_b(rows, td), True, require_b=True)
    run_case("b-missing-headline-fails", clean,
             lambda rows, td: write_b(rows, td, drop_pct=True), False,
             require_b=True)
    run_case("b-headline-quote-disproves-fails", clean,
             lambda rows, td: write_b(rows, td, corrupt_pct=True), False,
             require_b=True)
    run_case("b-absent-required-fails", clean,
             lambda rows, td: None, False, require_b=True)

    broken = [n for n, ok, _ in results if not ok]
    if broken:
        print(f"SELFTEST: FAIL ({len(broken)} broken: {', '.join(broken)})")
        return 1
    print(f"SELFTEST: PASS ({len(results)}/{len(results)} mutations behaved)")
    return 0


def cmd_summarize(ledger_path) -> int:
    """Group tokens by normalized value so the validator verifies distinct
    claims once, then propagates the trace to every occurrence. The same
    value in different contexts may be different claims: claim_key
    assignment is the validator's judgement, checked by the blind second
    validator and the adversary."""
    from collections import Counter, defaultdict
    rows = load_csv(ledger_path)
    by_val = defaultdict(list)
    for r in rows:
        by_val[r.get("value_normalized", "")].append(r)
    print(f"tokens={len(rows)} distinct_values={len(by_val)}")
    for val, rs in sorted(by_val.items(), key=lambda kv: -len(kv[1])):
        ex = rs[0]
        print(f"{val!r} x{len(rs)} e.g. {ex.get('id')} "
              f"({ex.get('location')}) {(ex.get('context_snippet') or '')[:90]}")
    return 0


def cmd_propagate(ledger_path) -> int:
    """Copy verified source fields from each claim_key group's exemplar
    (first VERIFIED row) to every row sharing that claim_key and value.
    Refuses to propagate across different values under one claim_key:
    that is a consistency failure for revision, not a copy job."""
    rows = load_csv(ledger_path)
    groups = {}
    for r in rows:
        ck = (r.get("claim_key") or "").strip()
        if ck:
            groups.setdefault(ck, []).append(r)
    changed = 0
    refused = []
    fields = ["category", "source_id", "source_locator",
              "verbatim_quote_or_cell", "retrieval_date", "source_hash",
              "formula", "inputs", "status", "validator", "loop"]
    for ck, rs in groups.items():
        vals = {r.get("value_normalized", "") for r in rs}
        if len(vals) > 1:
            refused.append(f"{ck}: values {sorted(vals)}")
            continue
        exemplar = next((r for r in rs
                         if (r.get("status") or "").strip().upper() == "VERIFIED"),
                        None)
        if exemplar is None:
            continue
        for r in rs:
            if r is exemplar:
                continue
            for f in fields:
                if (r.get(f) or "") != (exemplar.get(f) or ""):
                    r[f] = exemplar.get(f, "")
                    changed += 1
    with open(ledger_path, "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=LEDGER_FIELDS)
        w.writeheader()
        for r in rows:
            w.writerow({k: r.get(k, "") for k in LEDGER_FIELDS})
    print(f"PROPAGATED {changed} field(s) across {len(groups)} claim group(s)")
    for msg in refused:
        print(f"REFUSED (consistency failure, needs revision): {msg}")
    return 1 if refused else 0


def cmd_recompute_pct(num, den, decimals=1):
    v = 100.0 * float(num) / float(den)
    print(f"{num}/{den} = {v:.{decimals}f}% (raw {v:.6f})")
    return 0


def main(argv):
    if len(argv) < 2:
        print(__doc__)
        return 2
    cmd = argv[1]
    if cmd == "extract":
        if len(argv) < 3 or "--out" not in argv:
            print("usage: extract <manuscript> --out <ledger.csv>")
            return 2
        return cmd_extract(argv[2], argv[argv.index("--out") + 1])
    if cmd == "check":
        if len(argv) < 4:
            print("usage: check <manuscript> <ledger.csv> [--citations C] "
                  "[--stale S] [--brief B] [--ledger-b B] "
                  "[--require-b-coverage]")
            return 2
        def opt(name):
            return argv[argv.index(name) + 1] if name in argv else None
        return cmd_check(argv[2], argv[3], opt("--citations"),
                         opt("--stale"), opt("--brief"),
                         ledger_b_path=opt("--ledger-b"),
                         require_b="--require-b-coverage" in argv)
    if cmd == "check-pdf":
        if len(argv) < 4:
            print("usage: check-pdf <manuscript.md> <manuscript.pdf> "
                  "[--figure-data <csv>]")
            return 2
        fd = argv[argv.index("--figure-data") + 1] \
            if "--figure-data" in argv else None
        return cmd_check_pdf(argv[2], argv[3], fd)
    if cmd == "pin-sources":
        base = argv[argv.index("--base") + 1] if "--base" in argv else None
        return cmd_pin_sources(argv[2], base)
    if cmd == "selftest":
        return cmd_selftest()
    if cmd == "summarize":
        return cmd_summarize(argv[2])
    if cmd == "propagate":
        return cmd_propagate(argv[2])
    if cmd == "recompute-pct":
        dec = int(argv[argv.index("--decimals") + 1]) if "--decimals" in argv else 1
        return cmd_recompute_pct(argv[2], argv[3], dec)
    print(f"unknown command: {cmd}")
    return 2


if __name__ == "__main__":
    sys.exit(main(sys.argv))
