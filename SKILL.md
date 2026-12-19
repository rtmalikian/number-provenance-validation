# Number Provenance Validation — Revise-Until-Accurate

Agent skill: guarantee that no number or quoted value in a systematic
review or research paper is hallucinated. A dedicated validation agent
traces every numeric token to an opened source, a blind second agent
re-traces it, an adversary tries to break it, code recomputes it, and
any failure returns the manuscript for revision. Loops repeat until the
deterministic gate prints PASS at 100% verified. Nothing ships
inaccurate; nothing is waived.

Full protocol: `PROTOCOL.md` · Gate script: `number_provenance_gate.py` ·
Workflow: `workflow/number-provenance-validation-loop.js`

## When to run

- Every new systematic review, meta-analysis, and research paper, after
  peer review and before any external step (preprint deposit, journal
  submission, conference upload).
- Any manuscript revision that changes a number, table, figure, or
  citation (full re-run, never a spot check).
- Retrofits and audits of published papers, with dated corrections if a
  number fails. Snapshot the published manuscript and PDF with SHA-256
  checksums before auditing; never edit the snapshot.
- Public copy (cover letter, conference abstract, social post, video
  script) that introduces a number not already in the verified ledger.

## How to run (per paper)

1. Create `<paper-folder>/provenance/`. Run extraction:
   `python3 number_provenance_gate.py extract <manuscript.md> --out <paper-folder>/provenance/ledger.csv`
   Extraction also writes `headline-tokens.txt`.
2. Run the multi-agent workflow `number-provenance-validation-loop`
   (Validator A, blind Validator B, adversary, recomputation, gate
   check including PDF reconciliation and source pinning, revision
   loops) or perform the same roles sequentially with separate agents.
   Do not hand-simulate the loop in a single pass; the loop discipline
   is the point.
3. Read the handback. PASS means file the validation log and proceed.
   Blocked means the human author decides: provide a source,
   narrow/remove the claim, or withdraw from this round.
4. Verify yourself before reporting: re-run gate `check` and
   `check-pdf` on the final manuscript, ledger and PDF and confirm both
   PASS. A workflow report alone is not proof. After any gate script
   change, `selftest` must pass 11/11 before the gate is trusted.
   Spelled-out counts trace exactly like digits (the gate equates
   'seventy-four' with 74 in both directions); rhetorical 'one'
   tokens are allowlisted with a reason or proven by a count.

## Validator rules (non-negotiable)

- Open the source. A quote copied from an extraction sheet, an abstract
  aggregator, or memory proves nothing. Full text, dataset file,
  analysis output, or API snapshot, opened in this run.
- Quote with surrounding words. The verbatim field must let a reader see
  what the number counts, in whom, over what period. A bare number in
  the quote field fails the gate by design.
- Locator or it did not happen: page, table, figure, cell, row, or line.
- Denominators travel with percentages. A percentage whose source
  denominator differs from the manuscript's implied denominator is a
  MISMATCH, even when the digits match. Own-data percents carry
  pct(n,d) inputs; external percents quote n/d or state the
  denominator in notes. Percent/proportion rescaling is declared with
  "scale:" in notes.
- Rounding is declared, not improvised: manuscript value must be the
  source value rounded half-up at the printed precision, or the ledger
  states the exact rounding the analysis code applied.
- Not retrieved means not quoted. Paywalled or missing full text: quote
  only what the abstract states and label it abstract-reported, retrieve
  by a second route, or remove the number. Never reconstruct a value
  from a citation's reputation.
- Citations are numbers too: verify authors, year, title, venue, and
  claim support against Crossref/PubMed/OpenAlex or the source itself.
  A reference that cannot be verified does not ship, and neither does a
  claim resting on it.
- Figures are manuscripts: every plotted value is listed in
  `provenance/figure-data.csv` (figure, label, value, claim_key) and
  traces to the figure-data file; the rendered figure is inspected
  against the table values.
- Intervals use claim keys `<claim>_estimate`, `<claim>_ci`,
  `<claim>_pi`; the gate checks estimate-in-CI and PI-wider-than-CI.
- External numbers sit near their citation, or notes carry a
  "proximity:" explanation the adversary can verify.
- Pin local sources with `pin-sources` after tracing so later dataset
  changes fail the gate instead of silently invalidating the audit.
- The adversary clears every token in `headline-tokens.txt` explicitly.
- Stale values are banned values: maintain `stale_numbers.txt` per
  paper; corrected numbers replace superseded ones everywhere,
  including abstract, tables, figures, cover letter and social drafts.

## Revision rules (author agent)

For each brief item, exactly one move: CORRECT to the sourced value,
REPLACE with a sourced value, RECOMPUTE from traced inputs, NARROW the
claim so the number is unneeded, or REMOVE number plus claim. Record
the move per item in the response log, rebuild the PDF, re-run
manuscript QA, then full provenance re-validation from Loop 0.
Changing a number in one place means changing it everywhere its
claim_key appears; the consistency check will catch a missed occurrence.

## Escalation

Three revision loops with an item open -> escalate to the human author:
the open point, the source problem, and the options (source provided /
narrow-remove / withdraw this round). Never ask the author to waive
accuracy; ask them to choose how the paper becomes accurate.
