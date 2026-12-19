# Number Provenance Validation: Stop Hallucinated Numbers and Fabricated Citations in Research Papers

### Every number traced to an opened source. Dual blind validation. Adversary review. Revise until accurate, never waive.

**By Raphael Malikian**, independent researcher (MBBS, BSc, family medicine residency), healthcare founder and operator who bootstrapped and ran a direct primary care clinic as CEO, now building clinical AI. ORCID [0009-0008-4326-4205](https://orcid.org/0009-0008-4326-4205) · rtmalikian@gmail.com · GitHub [@rtmalikian](https://github.com/rtmalikian) · X [@rtmalikian](https://x.com/rtmalikian)

[![License: MIT](https://img.shields.io/badge/License-MIT-yellow.svg)](LICENSE)
[![Python 3.10+](https://img.shields.io/badge/python-3.10%2B-blue.svg)](number_provenance_gate.py)

---

## Why this exists: the week the numbers failed in public

In a single week, 12 to 19 December 2026, three independent signals landed on the same problem:

- **Fabricated references survive peer review.** Topaz and Peltonen screened 20,671,897 references in 436,770 preprints and classified 27,417 references as fabricated. Of 1,083 preprints that later became journal articles, 766 (70.7%) still listed at least one flagged fabricated reference. The affected share reached 4.39% in the first half of 2026, or 1 in 23 preprints. ([Research Square preprint, 18 December 2026](https://doi.org/10.21203/rs.3.rs-12156139/v1), not yet peer-reviewed)
- **Hallucinated citations are falling, not gone.** Paperpile analysed 500,000 references in 16,000 arXiv computer science papers and measured 0.51 hallucination errors per 100 references in September 2026, down 65% from the November 2025 peak. Their check verifies that a reference exists. It does not verify that the reference supports the claim, or that the number quoted from it is right. ([Paperpile, 17 December 2026](https://paperpile.com/blog/rise-and-fall-hallucinations/), industry analysis)
- **Published quantitative data still fails after publication.** On 18 December 2026 the *Journal of Medicinal Chemistry* retracted a paper because, in the notice's words, errors identified in the underlying data compromise the reliability of the findings, including potency, selectivity, pharmacokinetics and in vivo efficacy. ([ACS retraction notice](https://pubs.acs.org/jmcmar/article/doi/10.1021/acs.jmedchem.6c03473/5496507/Retraction-of-Discovery-of-a-Quinazoline-Based))

Checking that a citation exists is necessary. It is not sufficient. The number in the sentence, the denominator behind the percentage, the confidence interval in the table and the value plotted in the figure each need their own proof.

This repository is that proof layer: an open, deterministic, agent-run validation system that traces **every numeric token** in a manuscript to an opened source, recomputes every derived value, reconciles the built PDF against the validated source, and returns the manuscript for revision until the gate passes at 100% verified. There is no waiver path.

## What it catches

| Failure | How the gate catches it |
|---|---|
| Hallucinated number (manuscript says 74%, source says 71%) | Verbatim quote must contain the value; quote mismatch fails |
| Swapped denominator (right percent, wrong n/d) | Percentages recompute from numerator and denominator; external percents state their denominator |
| Stale superseded value quoted as current | Per-paper stale-number bans fail on sight in current-claim contexts |
| Fabricated or misdescribed citation | Citation ledger verified against Crossref, PubMed or OpenAlex, including claim support |
| Inverted or impossible interval | Range ordering, estimate-inside-CI, prediction-interval width checks |
| Rounding drift between abstract, text and tables | Claim keys bind every occurrence; rounding-equivalent restatements pass, real drift fails |
| Figure plotting a different value than the table | Figure-data accounting maps every plotted value to a ledger claim |
| PDF build dropping or altering a number | PDF reconciliation compares claim numbers in source and built PDF |
| Dataset changed after validation | SHA-256 source pinning fails the gate until re-validated |
| Percent/proportion scale trick (0.194 proving 19.4%) | Scale conversions must be declared and adversary-confirmed |
| Number with no citation nearby | Citation proximity check on external values |
| Headline number nobody re-checked | Title and abstract tokens form a headline lock the adversary must clear |
| Second validator never actually traced the headlines | Gate-enforced blind Validator B headline coverage: every headline token needs B's own source quote proving the value, or a settled B disagreement; shipping checks require it (`--require-b-coverage`) |

The gate proves itself before it proves anything else: `selftest` runs fifteen seeded-error cases (hallucinated value, swapped denominator, stale value, short quote, inverted CI, source-pin mismatch, missing denominator, spelled-number equivalence in both directions, a wrong spelled count, a year-to-day date range, blind Validator B missing a headline token, B's quote disproving the headline value, B absent when coverage is required, clean control) and must pass 15/15 after any change to the validator. Field proof: a real 727-token ledger passed the previous gate on Validator A alone while B's headline traces were still pending; the current gate fails it with exactly those headline items until B lands.

## How it works

```
Manuscript (.md) + built PDF + datasets + sources
        |
  Loop 0  Deterministic extraction: every numeric token -> ledger.csv
          (counts, percents, CIs, p-values, ratios, spelled-out numbers,
           table and figure numbers, quoted values, dates that carry claims)
        |
  Loop 1  Validator A traces each distinct claim to an opened source:
          verbatim quote or dataset cell + locator (page, table, row)
  Loop 2  Validator B, blind to A's ledger, re-traces headline, abstract,
          table and figure numbers plus a systematic sample
  Loop 3  Adversary: wrong denominators, rounding drift, unit errors,
          abstract-vs-full-text mismatches, superseded values, allowlist
          smuggling, citations that exist but do not support the claim
  Loop 4  Deterministic gate: quote-contains-value, recomputation,
          claim consistency, interval integrity, denominator binding,
          citation proximity, stale bans, source pins, PDF reconciliation
        |
  PASS at 100% verified  ->  ship
  FAIL                   ->  structured revision brief (CORRECT / REPLACE /
                             RECOMPUTE / NARROW / REMOVE per item), author
                             revises, rebuilds, full re-validation from
                             Loop 0. Three open loops escalate to the human
                             author: provide a source, narrow or remove the
                             claim, or withdraw the paper from this round.
                             Accuracy is never waived.
```

Five provenance categories cover every token: `OWN_DATA` (dataset cell or analysis output, pooled values recomputed), `EXTERNAL_QUOTE` (opened source with verbatim quote and locator), `DERIVED` (formula plus traced inputs, recomputed by code), `BIBLIOGRAPHIC` (years, DOIs, pages verified against registries), and `STRUCTURAL_ALLOWLIST` (citation markers, phase labels and similar non-evidence tokens, each with a stated reason the adversary audits hardest).

## Quickstart

Requirements: Python 3.10 or later, no third-party packages. PDF reconciliation uses `pdftotext` (Poppler) when available.

```bash
# 1. Prove the validator itself works
python3 number_provenance_gate.py selftest

# 2. Extract every numeric token from a manuscript
python3 number_provenance_gate.py extract manuscript.md --out provenance/ledger.csv

# 3. Trace each token (agent workflow or manual ledger work), then pin sources
python3 number_provenance_gate.py pin-sources provenance/ledger.csv

# 4. Run the gate
python3 number_provenance_gate.py check manuscript.md provenance/ledger.csv \
  --citations provenance/citation-ledger.csv --stale provenance/stale_numbers.txt

# 5. Reconcile the built PDF against the validated source
python3 number_provenance_gate.py check-pdf manuscript.md manuscript.pdf \
  --figure-data provenance/figure-data.csv
```

Worked example with a passing ledger and a hallucination demo: [`examples/`](examples/).

For agent-run validation, [`workflow/number-provenance-validation-loop.js`](workflow/number-provenance-validation-loop.js) runs Validator A, blind Validator B, the adversary, recomputation, the gate and the revision loop in deterministic order. [`SKILL.md`](SKILL.md) is the agent instruction file. The full rules, certainty standard and escalation policy are in [`PROTOCOL.md`](PROTOCOL.md).

## Field evidence

This system runs in production on a weekly clinical AI research series (systematic reviews, meta-analyses and commentaries, archived on Zenodo):

- Extraction scale: 915 to 1,933 numeric tokens per manuscript in the current backlog; 4,681 tokens in the largest published review.
- PDF reconciliation passes on 13 published manuscript PDFs and fails loudly on a mismatched control (332 problems reported when a manuscript is checked against the wrong PDF).
- The stale-ban mechanism exists because superseded numbers outlive corrections. In the author's citation-fabrication meta-analysis, the first version pooled 36.0% for any major inaccuracy; the corrected version pools 19.4% completely fabricated (95% CI 14.9 to 24.8) and 37.0% fully accurate ([DOI 10.5281/zenodo.23585717](https://doi.org/10.5281/zenodo.23585717)). An October 2026 editorial citing the earlier version still quotes the first-version pools, 18.6% and 29.4%. Corrections do not propagate on their own. Bans and dated amendments are how a research programme stops quoting its own old numbers.
- Every published paper in the series is now under a provenance audit: published snapshot checksummed, every number re-traced, corrections issued as dated amendments, never silent overwrites.

## What this system does not do

- It does not judge whether a study was well designed. It proves the manuscript faithfully reports the evidence it cites. Pair it with risk-of-bias assessment and peer review.
- It does not verify claims with no numbers. A wrong qualitative claim still needs a human or reviewer panel.
- Abstract-only values are labelled abstract-reported or removed. Paywalled full text is retrieved by a second route or the number does not ship.
- A PASS means every number traced to an opened source under the certainty standard in [`PROTOCOL.md`](PROTOCOL.md). It is a provenance guarantee, not a truth guarantee about the underlying studies.

## Repository contents

| File | Purpose |
|---|---|
| [`number_provenance_gate.py`](number_provenance_gate.py) | Deterministic gate: extract, check, check-pdf, pin-sources, propagate, recompute, selftest |
| [`PROTOCOL.md`](PROTOCOL.md) | Full protocol: categories, certainty standard, loop discipline, escalation, stale bans |
| [`SKILL.md`](SKILL.md) | Agent skill file for running the validation loop |
| [`workflow/number-provenance-validation-loop.js`](workflow/number-provenance-validation-loop.js) | Multi-agent workflow: dual blind validators, adversary, gate, revision loops |
| [`examples/`](examples/) | Worked example manuscript, dataset, passing ledger, hallucination demo |
| [`CITATION.cff`](CITATION.cff) | Citation metadata |

Companion systems by the same author: [Multi-Agent Peer Review System](https://github.com/rtmalikian/multi-agent-peer-review-system-clinical-ai-medical-research) (pre-submission review gates; Gate 6 requires a provenance PASS from this system) and the Multi-Agent Cochrane-Level Review Process (how the reviews themselves are produced).

## How to cite

Malikian R. Number Provenance Validation: a revise-until-accurate system for tracing every number in a research paper to its source. GitHub repository, 2026. https://github.com/rtmalikian/number-provenance-validation

```bibtex
@software{malikian2026provenance,
  author  = {Malikian, Raphael},
  title   = {Number Provenance Validation: Stop Hallucinated Numbers and
             Fabricated Citations in Research Papers},
  year    = {2026},
  url     = {https://github.com/rtmalikian/number-provenance-validation},
  license = {MIT}
}
```

## License

MIT. See [LICENSE](LICENSE). Use it, fork it, wire it into your own manuscript pipeline. If it catches a number before your reviewers do, that is the point.

## Keywords

AI hallucination detection, fabricated citations, hallucinated references, research integrity, systematic review quality assurance, meta-analysis validation, citation verification, LLM evaluation, reproducible research, scientific publishing, number provenance, manuscript QA, clinical AI, evidence synthesis, preprint quality control.
