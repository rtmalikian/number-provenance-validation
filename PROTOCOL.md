# Number & Quote Provenance Validation — Revise-Until-Accurate Loop

Raphael's rule (2026-12-19): our systematic reviews and papers carry a
dedicated validation agent whose only job is to ensure no number or quoted
value is hallucinated. It runs through multiple loops until valid. Every
quoted value must be certain to have come from a source, never invented.
A failure does not terminally block the manuscript: it returns the
manuscript for revision, the revision fixes the numbers, and validation
re-runs in full. The loop repeats until accurate. Nothing ships while
inaccurate, and no failure is ever waived.

This protocol is the provenance half of research integrity. The peer-review
system (Gates 0-6) judges design, claims, and tone. This system proves
numbers. Gate 6 now requires this gate's PASS as a precondition.

## What counts as a number

Every numeric token in the manuscript source and the built PDF: counts,
percentages, effect sizes, confidence intervals, p-values, ratios,
fractions, ranges, sample sizes, dates that carry a claim, PRISMA counts,
kappa / I-squared / tau-squared values, spelled-out counts ("Seventy-eight
of 110"), numbers in tables, figure captions, and figure data, and every
number quoted from another paper. Citation markers, section numbers,
phase labels, and methodological constants (the 95 in 95% CI) are also
extracted; the validator must explicitly allowlist them with a reason
rather than ignore them. Ignored is how hallucinations hide.

## The five provenance categories

1. **OWN_DATA** — computed from this paper's dataset snapshot or analysis
   output. Trace: dataset/analysis file (must exist), cell/row/line
   locator, verbatim cell text. Pooled meta-analysis numbers trace to the
   analysis output AND are recomputed by re-running the analysis code.
2. **EXTERNAL_QUOTE** — a value attributed to a cited source. Trace: DOI /
   PMID / URL, locator (page, table, figure, paragraph), and the verbatim
   source sentence or table row containing the value, copied from the
   opened source — never from memory, never from a secondary summary
   unless the manuscript attributes it to that summary. If the full text
   was not retrieved, the manuscript may only quote what the abstract
   itself states, labelled as abstract-reported, or the number comes out.
3. **DERIVED** — arithmetic on traced inputs (percentages, differences,
   ratios, sums). Trace: formula plus inputs, each input itself traced to
   OWN_DATA or EXTERNAL_QUOTE. The gate script recomputes every derived
   value and checks rounding tolerance.
4. **BIBLIOGRAPHIC** — years, volumes, pages, DOIs, ORCIDs, dates of
   extraction/search. Trace: Crossref / PubMed / OpenAlex / the API
   response or log that fixes the date. A fabricated or mismatched
   reference is a Blocker.
5. **STRUCTURAL_ALLOWLIST** — tokens that are not evidence claims
   (section cross-references, citation markers, phase labels, figure/table
   numbers, the 95% CI label). Each needs a stated reason. The adversary
   audits allowlists hardest: misclassifying a claim as structural is the
   classic smuggling route.

## The loop (revise until accurate)

**Loop 0 — Extract (deterministic).** `number_provenance_gate.py extract`
pulls every token into `provenance/ledger.csv`, all UNVERIFIED. No agent
judgement at this step; coverage is mechanical so nothing can be skipped.

**Loop 1 — Validator A traces.** The dedicated provenance agent opens
every source: full texts in the paper's folder, dataset CSVs, analysis
JSON/output, API snapshots. It assigns each token a claim_key (the same
quantity in abstract, results, and tables shares one key), classifies it,
and fills source, locator, and verbatim quote or cell. Distinct claims
are verified once and propagated to every occurrence with
`propagate`; the same digits in a different context are a different claim
until proven otherwise.

**Loop 2 — Validator B, blind.** A second agent in a fresh session gets
the manuscript and sources but not Validator A's ledger. It builds its
own trace for every headline and external number, plus a random audit
sample of the rest, then the two ledgers are diffed field by field.
Disagreements are settled by re-opening the source, never by averaging.
This mirrors the Cochrane v2 dual-extraction rule, applied to the
manuscript's own numbers.

**Loop 3 — Adversary.** A sceptic agent tries to prove each number
invented, misattributed, stale, or misread: wrong denominator, rounding
drift, unit error, abstract-vs-full-text mismatch, superseded version
values (Review 2 v1's 36.0% is the standing example), numbers with no
citation nearby, claims stronger than the quoted source. It also audits
every STRUCTURAL_ALLOWLIST row and every citation: does the reference
exist, do authors/year/title match, does it say what the manuscript
claims it says?

**Loop 4 — Recompute and consistency (deterministic + agent).** The gate
script recomputes all DERIVED values, checks quote-contains-value, checks
claim_key consistency across abstract/results/tables/figures/conclusions,
checks the stale-number ban list, and checks citation-ledger completeness.
The statistician agent re-runs the paper's analysis code and confirms
pooled estimates, intervals, and PRISMA counts reproduce.

**Gate — PASS or return for revision.** `number_provenance_gate.py check`
prints PASS only at 100% verified. On FAIL it writes
`provenance/revision-brief-loopN.md`: every failing token with its
required fix. The manuscript returns to the author agent, which must for
each item CORRECT to the sourced value, REPLACE with a sourced value,
RECOMPUTE from traced inputs, NARROW the claim, or REMOVE the number and
its claim. "Explained" without a trace closes nothing. The author rebuilds
the PDF, and Loops 0-4 re-run in full on the revised manuscript — fixes
introduce new numbers, so spot checks never count.

**Escalation.** After three revision loops with an item still open, the
system escalates to Raphael with the open point stated plainly and three
honest options: fix it with a source he provides, narrow/remove the
claim, or withdraw the paper from this round. There is no waiver path and
no silent fourth loop that ships anyway. Escalation is a request for a
human decision, not permission to ship inaccurate numbers.

## Certainty standard for quoted values

A quoted value is certain only when all of these hold: the source was
opened in this validation run; the verbatim quote contains the value (or
the numerator and denominator that recompute to it); the locator lets any
reader find it in under a minute; the manuscript's wording matches the
source's population, denominator, and timeframe; and Validator B
independently found the same value in the same source. Anything less is
UNVERIFIED and returns for revision.

## Files per paper

Saved in the paper's own folder under `provenance/` before any external
step: `ledger.csv`, `citation-ledger.csv`, `stale_numbers.txt`,
`headline-tokens.txt`, `figure-data.csv` when the paper has figures,
`revision-brief-loopN.md` per loop, `gate-output-loopN.txt` per loop,
`validation-log.md` (agents, loops, discrepancy counts, fixes, final
sign-off). A paper with no provenance folder is treated as unvalidated.

## Where this sits

- Manuscript QA gate (`manuscript_qa_gate.py`): runs this gate when a
  provenance ledger exists beside the manuscript; overall PASS requires
  both. New papers must create the ledger; the QA gate fails closed with
  "provenance ledger missing -> run validation loop" rather than passing.
- Peer-review Gate 6: requires provenance PASS; Gate 6's numbers check
  becomes this system's log instead of an ad-hoc headline trace.
- Cochrane v2: dual extraction already proves study-level data; this
  system proves the manuscript faithfully reports that data and every
  background number it quotes.
- Social posts, cover letters, abstracts, and video scripts that reuse
  headline numbers inherit the ledger's verified values verbatim; a new
  number in public copy re-enters validation before posting.

## Gate v2 hardening (2026-12-19, same-day improvement round)

The deterministic gate now also enforces, each returning the manuscript
for revision on failure:

1. **PDF reconciliation** (`check-pdf`): claim-grade numbers (percent,
   decimal, range endpoints, fractions, p-values) in the manuscript
   source must survive into the built PDF, and PDF claim numbers must
   come from the source or from `provenance/figure-data.csv`. The
   manuscript QA gate runs it after every ledger PASS. Figure labels
   repeating known claim values warn; unknown values fail. HTML
   comments are build instructions, never claims: figure data parked
   in comments moves to `figure-data.csv`.
2. **Denominator binding**: own-data percentages recompute from
   numerator/denominator inputs or a quoted count row; external
   percentages quote the n/d pair or state the denominator (including
   "source reports percent only") in notes for adversary confirmation.
   Any row carrying a formula recomputes, whatever its category, so a
   swapped denominator cannot hide behind OWN_DATA.
3. **Interval integrity**: range endpoints run low to high; claim keys
   follow `<claim>_estimate`, `<claim>_ci`, `<claim>_pi` — the estimate
   lies inside its CI and the prediction interval is at least as wide
   as the CI. Claim consistency allows rounding-equivalent restatements
   (19.35 vs 19.4) and fails real drift (19.4 vs 19.5).
4. **Scale honesty**: a quote matching only after percent/proportion
   rescaling (0.194 proving 19.4%) must declare the conversion in notes.
5. **Citation proximity**: external numbers carry a citation in the
   nearby text or a `proximity:` note naming where the citation sits.
6. **Source pinning** (`pin-sources`): local dataset/analysis sources
   are SHA-256 pinned in the ledger (`source_hash`); a source changed
   after validation fails the gate until re-validated and re-pinned.
7. **Headline lock**: extraction writes `headline-tokens.txt` (title +
   abstract); the adversary clears every headline token explicitly.
8. **Figure-data accounting**: `provenance/figure-data.csv`
   (figure, label, value, claim_key) maps every plotted value to a
   ledger claim; unmapped or disagreeing plotted values fail.
9. **Selftest**: `number_provenance_gate.py selftest` runs seeded-error
   mutations (hallucinated value, swapped denominator, stale value,
   short quote, inverted CI, pin mismatch, missing denominator) and
   must pass 11/11 after any gate change (the 11 cases include
   spelled-number equivalence in both directions, a wrong spelled
   count, and a year-to-day date range that must not read as an
   inverted interval); a broken selftest means the
   validator itself is broken and nothing ships.
10. **Blind Validator B headline coverage (v2.2, 2026-12-19)**: dual
    validation is enforced by the gate, not just promised by protocol.
    Every headline token in `headline-tokens.txt` must carry a blind
    Validator B trace in `provenance/ledgerB.csv`: B's source quote
    must prove the value (or its recomputing inputs), or B flagged it
    MISMATCH and a `discrepancies*.md` record settles the disagreement.
    Shipping checks pass `--require-b-coverage` (the manuscript QA
    gate always does), so no PASS can rest on Validator A alone.
    Selftest grows to 15 mutations, including B missing a headline
    token, B's quote disproving the headline value, and B absent
    under `--require-b-coverage`. Field proof on day one: Review 2's
    loop-3 ledger passed the old gate 727/727 on Validator A while
    B's loop-3 headline traces were still UNVERIFIED; v2.2 fails it
    with exactly those 55 headline items until B lands.

## Standing stale-number bans

Each paper keeps `provenance/stale_numbers.txt` listing superseded values
that must never reappear (corrected pools, pre-revision counts, earlier
census totals quoted as current). Series-wide examples: Review 2 v1
36.0% fabricated (corrected pool 19.4%); Week 9 census 275 quoted as the
Week 10 total (285). The gate fails on sight of a banned value in a
current-claim context; historical mentions must be labelled as superseded
in the same sentence and allowlisted with that reason.
