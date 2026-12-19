export const meta = { name: "number-provenance-validation-loop", description: "Dedicated number and quote provenance validation: extract every numeric token, trace each to an opened source with a blind second validator and an adversary, recompute derived values, and return failures for revision until the deterministic gate passes at 100 percent verified. Published-audit mode preserves the published snapshot and prepares dated corrections, never silent overwrites. Never waives accuracy.", phases: ["extract", "validate", "adversary", "gate", "revise"] };

const inputs = args ?? {};
const manuscriptPath = inputs.manuscriptPath;
const paperFolder = inputs.paperFolder;
const maxLoops = inputs.maxLoops ?? 4;
const sourceRoots = inputs.sourceRoots ?? paperFolder;
const publishedAudit = inputs.publishedAudit ?? false;
const doi = inputs.doi ?? "";
const protocolPath = args.protocolPath || "PROTOCOL.md";
const gatePath = args.gatePath || "number_provenance_gate.py";
const skillPath = args.skillPath || "SKILL.md";

if (!manuscriptPath || !paperFolder) {
  return { __hatchWorkflowControl: "blocked", result: { blocked_reason: "missing manuscriptPath or paperFolder", message: "Launch with args {manuscriptPath, paperFolder, maxLoops, sourceRoots, publishedAudit, doi}. Nothing was validated." } };
}

const provDir = paperFolder + "/provenance";
const publishedNote = publishedAudit
  ? " PUBLISHED AUDIT MODE: this manuscript is already published" + (doi ? " (DOI " + doi + ")" : "") + ". The published snapshot under " + provDir + "/published-snapshot/ is the record under audit and must never be edited. Corrections are dated amendments: state what changed and whether any pooled or headline number moved, log the amendment in the team/validation log, and prepare (do not execute) external correction steps: Zenodo new version, GitHub commit, journal notification if submitted. Never silently overwrite the published record and never deposit or push in this workflow."
  : "";

const extractSchema = {
  type: "object",
  properties: {
    ledgerPath: { type: "string" },
    tokenCount: { type: "number" },
    distinctValues: { type: "number" },
    summary: { type: "string" }
  },
  required: ["ledgerPath", "tokenCount", "summary"]
};

const validatorSchema = {
  type: "object",
  properties: {
    ledgerPath: { type: "string" },
    verifiedCount: { type: "number" },
    unverifiedCount: { type: "number" },
    mismatchCount: { type: "number" },
    citationLedgerPath: { type: "string" },
    summary: { type: "string" }
  },
  required: ["ledgerPath", "verifiedCount", "unverifiedCount", "summary"]
};

const adversarySchema = {
  type: "object",
  properties: {
    passed: { type: "boolean" },
    blockers: { type: "array", items: { type: "string" } },
    feedback: { type: "string" }
  },
  required: ["passed", "blockers", "feedback"]
};

const gateSchema = {
  type: "object",
  properties: {
    passed: { type: "boolean" },
    problemCount: { type: "number" },
    briefPath: { type: "string" },
    gateOutputPath: { type: "string" },
    summary: { type: "string" }
  },
  required: ["passed", "problemCount", "summary"]
};

const reviseSchema = {
  type: "object",
  properties: {
    manuscriptPath: { type: "string" },
    changes: { type: "array", items: { type: "string" } },
    rebuilt: { type: "boolean" },
    summary: { type: "string" }
  },
  required: ["manuscriptPath", "changes", "summary"]
};

let lastBrief = "";
let lastGateSummary = "";

for (let loop = 1; loop <= maxLoops; loop++) {
  phase("extract");
  log("Provenance loop " + loop + " of " + maxLoops + ": extracting every numeric token");
  const extracted = await agent(
    "You are the extraction step of the Number Provenance Validation loop. Read " + protocolPath + " first. " +
    "Manuscript: " + manuscriptPath + ". Paper folder: " + paperFolder + ". Source roots: " + sourceRoots + "." + publishedNote + " " +
    "Run: mkdir -p " + provDir + " and python3 " + gatePath + " extract " + manuscriptPath + " --out " + provDir + "/ledger.csv . " +
    "Also run the summarize command on that ledger and save its output to " + provDir + "/summary-loop" + loop + ".txt . " +
    "Copy ledger.csv to ledgerB.csv in the same folder for the blind validator. " +
    "If " + provDir + "/stale_numbers.txt does not exist, create it by listing superseded values you can evidence from the source roots (corrected pools, earlier census totals, pre-revision counts), each with a comment line naming what replaced it; use claim-scoped entries (value @ claim_substring) when the same digits legitimately recur as a different quantity; if none are evidenced, create it with only a comment header. " +
    "Return the ledger path, token count, distinct value count, and a short summary. Do not verify any number in this step; extraction is mechanical.",
    { key: "extract-" + loop, label: "Extract numeric tokens loop " + loop, phase: "extract", schema: extractSchema, timeoutMs: 600000 }
  );
  if (!extracted) {
    return { __hatchWorkflowControl: "blocked", result: { blocked_reason: "extraction failed on loop " + loop, message: "Extraction agent returned no result. Manuscript was not validated and must not ship." } };
  }

  phase("validate");
  log("Loop " + loop + ": dual independent provenance tracing");
  const validatorCommon =
    "Read " + protocolPath + " and " + skillPath + " in full before touching the ledger. " +
    "Manuscript: " + manuscriptPath + ". Paper folder: " + paperFolder + ". Source roots for evidence (extraction sheets, analysis code and outputs, full texts, datasets, figure data): " + sourceRoots + ". Search parent folders of the manuscript folder as needed; evidence for reviews lives in stage/extraction/analysis folders, not only beside the manuscript." + publishedNote + " " +
    "Your job: prove every number came from a source, or mark it so revision can fix it. OPEN every source yourself: full texts, dataset CSV/JSON files, analysis outputs and scripts, API snapshots, figure-data files. Never copy a quote from memory or from an extraction sheet without opening the source it points to. " +
    "For each ledger row assign claim_key (same quantity everywhere shares one key; same digits in a different context are a different claim until proven otherwise), category (OWN_DATA, EXTERNAL_QUOTE, DERIVED, BIBLIOGRAPHIC, STRUCTURAL_ALLOWLIST), source_id (DOI/PMID/URL or dataset file path), source_locator (page/table/figure/cell/row/line), verbatim_quote_or_cell with surrounding words containing the value, retrieval_date, and status VERIFIED only when the opened source literally supports the manuscript value with matching population, denominator, and timeframe. DERIVED rows need formula and inputs. STRUCTURAL_ALLOWLIST rows need a reason in notes and must truly not be evidence claims. " +
    "Claim-key conventions (gate v2): intervals use <claim>_estimate, <claim>_ci, <claim>_pi so the gate can check estimate-in-CI and PI-wider-than-CI. Percentages bind denominators: OWN_DATA percents carry formula pct(a,b) with inputs a=n;b=d (any formula row recomputes); EXTERNAL percents quote the n/d pair or state the denominator in notes (including denominator: source reports percent only). Percent/proportion rescaling (source 0.194 proving 19.4%) is declared with scale: in notes. External numbers need a citation in nearby text or a proximity: note naming where the citation sits. List every plotted value in " + provDir + "/figure-data.csv (figure,label,value,claim_key). After tracing, run python3 " + gatePath + " pin-sources <your ledger> to SHA-256 pin local sources. " +
    "Verify distinct claims once, then run: python3 " + gatePath + " propagate <your ledger> to fill every occurrence. " +
    "Also verify citations: build or update " + provDir + "/citation-ledger.csv with one row per reference (ref_id, citation_text, doi_or_pmid_or_url, verified_against, authors_match, year_match, title_match, claim_support, status, notes), checking each reference against Crossref, PubMed, OpenAlex, or the source itself, and whether the source supports the claim the manuscript attaches to it. " +
    "Check figure values against figure-data files and tables. Re-run the paper analysis scripts where they exist and confirm pooled/count outputs reproduce; record the rerun in notes for OWN_DATA rows it covers. " +
    "Anything you cannot prove stays UNVERIFIED or becomes MISMATCH with the source value in notes. Never guess a source, never invent a quote, never mark VERIFIED to make counts look better.";

  const pair = await parallel([
    () => agent(
      "You are Validator A, the dedicated provenance agent. " + validatorCommon +
      " Work on ledger " + provDir + "/ledger.csv . Set validator to ValidatorA-loop" + loop + " and loop to " + loop + " on rows you verify. Return counts and summary.",
      { key: "validator-a-" + loop, label: "Validator A loop " + loop, phase: "validate", schema: validatorSchema, timeoutMs: 1800000 }
    ),
    () => agent(
      "You are Validator B, the blind second validator. " + validatorCommon +
      " Work ONLY on ledger " + provDir + "/ledgerB.csv . Do not read ledger.csv or any Validator A output; independence is the point. Trace every headline and external number in full, plus every number in the abstract, tables, and figures, and a systematic sample of the remainder covering each section. Set validator to ValidatorB-loop" + loop + " and loop to " + loop + ". Return counts and summary.",
      { key: "validator-b-" + loop, label: "Validator B blind loop " + loop, phase: "validate", schema: validatorSchema, timeoutMs: 1800000 }
    )
  ]);
  const valA = pair[0];
  const valB = pair[1];
  if (!valA || !valB) {
    return { __hatchWorkflowControl: "blocked", result: { blocked_reason: "a validator returned no result on loop " + loop, message: "Dual validation did not complete. Manuscript must not ship; relaunch the workflow." } };
  }

  const reconciled = await agent(
    "You are the reconciliation step. Read " + protocolPath + ". Compare " + provDir + "/ledger.csv (Validator A) and " + provDir + "/ledgerB.csv (Validator B) field by field for every row B traced: category, source, locator, quote, status. Settle every disagreement by RE-OPENING the source and reading it; never average, never pick a side without reading. Write the settled result into ledger.csv (Validator A file becomes the merged ledger), record each disagreement and its settlement in " + provDir + "/discrepancies-loop" + loop + ".md with counts, and run propagate on the merged ledger. Rows B did not trace keep A's trace but note B-coverage in the discrepancy file. Return the merged ledger path, verified and unverified counts, mismatch count, citation ledger path, and summary.",
    { key: "reconcile-" + loop, label: "Reconcile dual traces loop " + loop, phase: "validate", schema: validatorSchema, timeoutMs: 1800000 }
  );
  if (!reconciled) {
    return { __hatchWorkflowControl: "blocked", result: { blocked_reason: "reconciliation failed on loop " + loop, message: "Dual traces were not reconciled. Manuscript must not ship." } };
  }

  phase("adversary");
  const adversary = await agent(
    "You are the adversary in the Number Provenance Validation loop. Read " + protocolPath + ". Manuscript: " + manuscriptPath + ". Merged ledger: " + provDir + "/ledger.csv . Citation ledger: " + provDir + "/citation-ledger.csv . Source roots: " + sourceRoots + "." + publishedNote + " " +
    "Clear every token in " + provDir + "/headline-tokens.txt explicitly (title + abstract headline lock). Audit denominator notes, scale declarations, and proximity explanations as claims to verify, not paperwork. " +
    "Try to prove numbers invented, misattributed, stale, or misread: wrong denominators, rounding drift, unit errors, abstract-vs-full-text mismatches, superseded version values, numbers with no citation nearby, claims stronger than their quoted source, mis-grouped claim_keys (same digits, different quantities sharing a trace), and STRUCTURAL_ALLOWLIST rows that are really evidence claims. Re-open sources for every suspicion; a suspicion without a re-read is feedback, a confirmed mismatch must be written back into the ledger as MISMATCH with the true source value in notes. Audit citations for existence and claim support. Check stale_numbers.txt values in current-claim contexts. " +
    "Return passed true only if you found no confirmed mismatch and no unproven headline or external number. List blockers plainly.",
    { key: "adversary-" + loop, label: "Adversary loop " + loop, phase: "adversary", schema: adversarySchema, timeoutMs: 1800000 }
  );
  if (!adversary) {
    return { __hatchWorkflowControl: "blocked", result: { blocked_reason: "adversary returned no result on loop " + loop, message: "Adversarial check did not complete. Manuscript must not ship." } };
  }

  phase("gate");
  const gate = await agent(
    "You are the deterministic gate step. First run python3 " + gatePath + " selftest and require SELFTEST PASS; a broken gate validates nothing. Then run exactly: python3 " + gatePath + " check " + manuscriptPath + " " + provDir + "/ledger.csv --citations " + provDir + "/citation-ledger.csv --stale " + provDir + "/stale_numbers.txt --require-b-coverage --brief " + provDir + "/revision-brief-loop" + loop + ".md . Then reconcile the built PDF: if a PDF with the manuscript stem exists beside the manuscript, run python3 " + gatePath + " check-pdf <manuscript> <pdf> --figure-data " + provDir + "/figure-data.csv (omit the figure-data flag if that file does not exist); a PDF GATE FAIL is a gate FAIL. Save full stdout of every command to " + provDir + "/gate-output-loop" + loop + ".txt . Also copy ledger.csv to ledger-loop" + loop + ".csv as the loop snapshot. " +
    "Adversary result this loop: passed=" + adversary.passed + "; blockers: " + adversary.blockers.join(" | ") + ". If the adversary found confirmed mismatches, the gate outcome is FAIL regardless of script output until those ledger rows are corrected and the script re-run; report that honestly. " +
    "Return passed (true only when selftest passes, the script prints GATE: PASS, PDF reconciliation passes or no PDF exists yet, and the adversary passed), problem count, brief path, gate output path, and summary. Do not edit the manuscript or ledger in this step.",
    { key: "gate-" + loop, label: "Gate check loop " + loop, phase: "gate", schema: gateSchema, timeoutMs: 600000 }
  );
  if (!gate) {
    return { __hatchWorkflowControl: "blocked", result: { blocked_reason: "gate step returned no result on loop " + loop, message: "Gate outcome unknown. Manuscript must not ship." } };
  }
  lastBrief = gate.briefPath || (provDir + "/revision-brief-loop" + loop + ".md");
  lastGateSummary = gate.summary;

  if (gate.passed) {
    const signoff = await agent(
      "Write the final validation log at " + provDir + "/validation-log.md for manuscript " + manuscriptPath + ": loops run (" + loop + "), token and claim counts from the final ledger, dual-validator discrepancy counts per loop (read discrepancies-loop files), adversary outcome, gate outputs, every revision move made across loops (read revision briefs and response notes), stale bans enforced, and a final sign-off line stating the gate printed PASS at 100 percent verified on this loop with the date." + (publishedAudit ? " PUBLISHED AUDIT: state plainly whether the published numbers verified with no changes, or a corrected version was prepared; if corrected, list what changed, whether any pooled or headline number moved, and the external correction steps still required (Zenodo new version, GitHub commit, journal notification if submitted) as NOT yet executed." : "") + " Append, never overwrite, if a log already exists from an earlier validation. Return the ledger path and counts.",
      { key: "signoff-" + loop, label: "Validation sign-off", phase: "gate", schema: validatorSchema, timeoutMs: 600000 }
    );
    return {
      passed: true,
      loops: loop,
      manuscriptPath: manuscriptPath,
      ledgerPath: provDir + "/ledger.csv",
      citationLedgerPath: provDir + "/citation-ledger.csv",
      validationLogPath: provDir + "/validation-log.md",
      message: publishedAudit
        ? "Published-paper provenance audit PASSED on loop " + loop + " for DOI " + doi + ": every numeric token traces to an opened source, dual validators agree, adversary found no confirmed mismatch, derived values recompute, citations verified. Read the validation log for whether the published text verified unchanged or a dated corrected version was prepared; any correction still needs its external steps (Zenodo new version, GitHub commit, journal notification if submitted) and must never be silently overwritten. Re-run the gate check command once yourself before reporting PASS to Raphael."
        : "Number provenance validation PASSED on loop " + loop + ": every numeric token traces to an opened source, dual validators agree, adversary found no confirmed mismatch, derived values recompute, citations verified. The manuscript is accurate on numbers and may proceed to Gate 6 sign-off and external steps. Re-run the gate check command once yourself before reporting PASS to Raphael."
    };
  }

  if (loop === maxLoops) {
    break;
  }

  phase("revise");
  log("Loop " + loop + " failed gate with " + gate.problemCount + " problems: returning manuscript for revision");
  const revised = await agent(
    "You are the author revision step. Read " + protocolPath + " and the revision brief at " + lastBrief + " in full. Manuscript: " + manuscriptPath + ". Paper folder: " + paperFolder + ". Source roots: " + sourceRoots + "." + publishedNote + " " +
    (publishedAudit ? "Before editing, confirm the published snapshot exists at " + provDir + "/published-snapshot/ (create it from the current manuscript and PDF if missing, with SHA-256 checksums recorded); never edit the snapshot. Your edits produce the dated corrected version in the working manuscript file. Add a dated correction/amendment note in the manuscript declarations or team log stating what changed and whether any pooled or headline number moved. Prepare external correction steps as a checklist in your response log; do not deposit, push, or submit anything. " : "") +
    "For EVERY brief item make exactly one move: CORRECT the number to the sourced value, REPLACE it with a sourced value, RECOMPUTE it from traced inputs (show inputs in your change log), NARROW the claim so the number is no longer needed, or REMOVE the number and its claim. Use only values the brief, ledger, datasets, or opened sources support; if a needed source is missing, narrow or remove rather than invent. Apply each change everywhere its claim appears (abstract, results, tables, figure captions and data, conclusions, cover letter and social drafts in the paper folder). Update stale_numbers.txt with any value this revision supersedes. " +
    "Write a per-item response log to " + provDir + "/revision-response-loop" + loop + ".md (item, move, old value, new value or removal, source" + (publishedAudit ? ", pooled/headline movement yes or no, external correction steps required" : "") + "). Rebuild the manuscript PDF with the paper folder build script if one exists (build.sh), and run the manuscript QA gate on the rebuilt PDF. Do not edit ledger statuses to force a pass; the next loop re-extracts and re-validates in full. " +
    "Return the manuscript path, the list of changes, whether the PDF rebuilt, and a summary.",
    { key: "revise-" + loop, label: "Revise manuscript loop " + loop, phase: "revise", schema: reviseSchema, timeoutMs: 1800000 }
  );
  if (!revised) {
    return { __hatchWorkflowControl: "blocked", result: { blocked_reason: "revision step returned no result on loop " + loop, message: "Manuscript could not be revised automatically. Brief: " + lastBrief + ". Raphael decision needed; manuscript must not ship inaccurate." } };
  }
}

return {
  __hatchWorkflowControl: "blocked",
  result: {
    blocked_reason: "provenance gate still failing after " + maxLoops + " loops",
    message: "Number provenance validation did not reach PASS after " + maxLoops + " revise-until-accurate loops. Last gate summary: " + lastGateSummary + ". Latest revision brief: " + lastBrief + ". The manuscript must not ship" + (publishedAudit ? " and the published version must not be silently overwritten; a dated correction or claim narrowing is required" : "") + ". Raphael chooses: provide the missing source, narrow or remove the unsupported claims, or withdraw the paper from this round. Accuracy is not waivable."
  }
};