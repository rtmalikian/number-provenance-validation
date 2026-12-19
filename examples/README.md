# Worked example

A nine-token manuscript (`manuscript.md`), a three-row dataset
(`sources/data.csv`), and a completed provenance ledger
(`provenance/ledger.csv`) that passes the gate.

Run from the repository root:

```bash
# The validator proves itself first
python3 number_provenance_gate.py selftest

# The example passes at 9/9 verified
python3 number_provenance_gate.py check examples/manuscript.md examples/provenance/ledger.csv

# Change 71% to 74% in a copy and watch the hallucination fail:
# the quoted source text does not contain 74, so the gate returns
# the manuscript for revision instead of shipping the invented number.
sed 's/71%/74%/' examples/manuscript.md > /tmp/bad-example.md
python3 number_provenance_gate.py check /tmp/bad-example.md examples/provenance/ledger.csv
```

What the ledger shows, one row per token:

- `200`, `50`, `10` — OWN_DATA, traced to dataset rows with the row text quoted.
- `25.0%` — DERIVED, formula `pct(a,b)` with inputs `a=50;b=200`, recomputed by the gate.
- `71%` — EXTERNAL_QUOTE, verbatim quote containing the value, with the
  denominator stated in notes for adversary confirmation.
- `[2]`, `1`, `seven` — STRUCTURAL_ALLOWLIST with stated reasons
  (citation marker, phase label, example token count).
- `source_hash` — SHA-256 pins on the dataset, so editing `data.csv`
  after validation fails the gate until the audit is re-run.

In real use the external quote comes from opening the actual paper.
The fictional reference here exists only so the example runs offline.
