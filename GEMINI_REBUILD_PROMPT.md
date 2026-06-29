# TrialSim Rebuild — Patient-Level Cohort Simulation Architecture

## Context

You're continuing work on TrialSim (full prior context in TRIALSIM_HANDOFF.md, which you should already have or I can re-paste). This is a MAJOR architectural rebuild of the scoring core, not an incremental patch. Read this whole document before writing any code — the design has been carefully worked through and validated, including against a real published reference on clinical trial simulation methodology (an ABPI/PSI industry paper on PBPK/PK-PD simulation), so don't second-guess the core math approach; implement it as specified.

## What's changing and why

The OLD system scored each trial design (phase, n_patients, dosage, duration, selection, control_arm) as a flat tuple using: 5 rule-based evaluators (Cost/Recruitment/Safety/Regulatory/Timeline) → a negotiation protocol between them → a single LLM "CMO" call to produce a final score → a Bayesian confidence wrapper. This is being REPLACED.

The NEW system:
1. Generates a cohort of **virtual patients** for each candidate design at each phase
2. Simulates each virtual patient's individual outcome (death / severe AE / mild AE / no AE, and responder / non-responder, and dropout) using real dose-response pharmacology equations (the Emax/Hill model — this is the actual industry-standard equation, not something we invented)
3. Aggregates the cohort into phase-level statistics (death rate, severe AE rate, response rate, dropout rate)
4. Checks those statistics against a **phase gate** (a pass/fail threshold rule specific to that phase) — pure deterministic math, no AI
5. If the gate result is clear-cut, the branch passes or dies automatically with a recorded numeric reason
6. If the gate result is borderline/ambiguous, an LLM "CMO" call reads the real simulated numbers (not vibes) and makes the judgment call
7. MCTS continues to drive which branches get explored, now informed by actual simulated outcomes, and (Level 3) starts steering away from doses/designs that have already failed safety within this same search run
8. The drug's biology data (already in our `drug_biology` SQLite table, populated from ChEMBL + manual data) now DIRECTLY PARAMETERIZES the simulation math — not just text fed to an LLM. This was previously decorative; it must now be load-bearing.

This is a genuine architecture upgrade: the simulation produces real numbers from real equations, and AI's role is correctly scoped to interpretation and judgment calls only — never pretending to "be" the random-number generator.

---

## The exact math to implement (Level 1)

### Virtual patient generation

For a cohort of N patients, sample each patient `i` independently at creation:

```
sensitivity_i ~ LogNormal(mu=0, sigma=0.3)
    # multiplicative factor, centered at 1.0, most patients in range 0.6-1.6x

baseline_severity_i ~ Beta(2, 2)
    # 0-1 scale, centered at 0.5, represents how sick this patient is at baseline

toxicity_threshold_i ~ Normal(mu=class_toxicity_mean, sigma=class_toxicity_std)
    # clamped to a positive minimum (e.g. max(0.1, sampled_value))
    # class_toxicity_mean/std come from drug_biology (see "Biology integration" below)
```

### Dose exposure

Map dosage_level to a numeric value: `low=1.0, medium=2.0, high=3.0`

```
exposure_i = dose_numeric * sensitivity_i
```

### Efficacy outcome — USE THE EMAX/HILL EQUATION (this is the real pharmacological standard, not approximated)

```
raw_effect_i = Emax * exposure_i / (ED50 + exposure_i)

response_prob_i = raw_effect_i * (1 - baseline_severity_i * SEVERITY_PENALTY_CONSTANT)
    # clamp response_prob_i to [0, 1]
    # SEVERITY_PENALTY_CONSTANT is a tunable constant, start with 0.3

# Sample whether this patient responds:
responds_i = (random.uniform(0,1) < response_prob_i)
```

`Emax` and `ED50` are NOT generic constants — they come from the drug's biology (see below). This is the single most important fix versus a naive sigmoid: Emax/ED50 is the actual named pharmacological model used in real dose-ranging trial simulation (reference: the dose-response section of the provided industry paper, which explicitly names this as the standard "model-based approach" for dose selection, citing functions that "increase to a plateau" — that IS the Emax/Hill form).

### Toxicity outcome

```
if exposure_i > toxicity_threshold_i * 1.5:
    outcome = "death"
elif exposure_i > toxicity_threshold_i * 1.1:
    outcome = "severe_AE"
elif exposure_i > toxicity_threshold_i:
    outcome = "mild_AE"
else:
    outcome = "none"
```

### Dropout

```
base_dropout_rate = 0.10  # tune by phase if needed
duration_scaling = duration_weeks / 52  # longer trials = more cumulative dropout risk
ae_multiplier = 2.0 if outcome in ("severe_AE", "death") else 1.0
    # note: dead patients don't "drop out", handle that as a separate accounting case —
    # death is terminal, dropout only applies to patients who didn't die

dropout_prob_i = min(0.95, base_dropout_rate * duration_scaling * ae_multiplier)
drops_out_i = (random.uniform(0,1) < dropout_prob_i)  # only check for non-deceased patients
```

### Cohort aggregation

After simulating all N patients, compute:
```
death_rate = count(death) / N
severe_AE_rate = count(severe_AE) / N
response_rate = count(responds AND not dropped_out AND not dead) / N
dropout_rate = count(drops_out) / N
```

---

## Biology integration — drug_biology fields must parameterize the math, not just inform LLM prose

Pull these from the existing `drug_biology` SQLite table for the input drug (fallback to drug_class defaults if no exact match, same pattern as the current `retrieve_drug_biology()` function — but FIX the bug where it can cross-contaminate: the fallback-by-drug_class match MUST also filter by indication/condition similarity, not match purely on `drug_class`, because we found a real bug where an NSCLC EGFR-inhibitor biology record was getting attached to an unrelated TRD/CNS drug just because both happened to be `small_molecule` class).

| drug_biology field | How it parameterizes the simulation |
|---|---|
| `mechanism_of_action` / `target_pathway` | Used to pick a baseline `(Emax, ED50)` pair from a small lookup table keyed by pathway type. E.g. checkpoint-inhibitor/immune pathways → lower ED50 (saturates at lower relative dose), small-molecule kinase inhibitors → higher ED50 (needs more dose to reach plateau). Build a simple dict: `{"PD-1/PD-L1 checkpoint pathway": (Emax=0.75, ED50=1.2), "EGFR signaling pathway": (Emax=0.70, ED50=1.8), "NMDA glutamate receptor pathway": (Emax=0.65, ED50=1.0), ...}` with a sensible default for unmatched pathways. |
| `biomarker` (if present) | IF the trial design's `patient_selection == "ultra_targeted"` (i.e. assume they're selecting for the biomarker), boost `Emax` by a multiplier (e.g. ×1.25) for that cohort's simulation — biomarker-selected patients genuinely respond better. If `patient_selection == "broad"`, do NOT apply this boost (and optionally apply a small penalty, since broad selection dilutes a biomarker-driven drug's signal). |
| `pk_half_life_hours` | Used in Level 2 (see below) to determine time-to-steady-state. For Level 1 (no time dimension yet), you can ignore this field, but make sure it's plumbed through so Level 2 can use it later without re-fetching. |
| `known_toxicities` (JSON list) + `black_box_warning` | Used to compute `class_toxicity_mean` / `class_toxicity_std` for the patient sampling step above. If `black_box_warning == 1`, lower `class_toxicity_mean` by ~20% and tighten `class_toxicity_std` (more patients clustered near a lower danger threshold = more fragile population). If `known_toxicities` contains severity-indicating keywords (e.g. "fatal", "black box", "severe", "cytokine") matching the existing keyword logic already used in `evaluate_safety()` in the old `evaluators.py`, apply a similar toxicity_mean reduction. |
| `approval_status` | NOT used in the math. Keep as LLM-facing context only (already-approved drugs are a more trustworthy prior for the CMO's judgment calls). |

---

## Phase gates — deterministic pass/fail logic

```python
def check_phase_gate(phase: str, cohort_stats: dict) -> tuple[str, str]:
    """
    Returns (result, reason) where result is "pass" / "fail" / "borderline"
    """
    death_rate = cohort_stats["death_rate"]
    severe_ae_rate = cohort_stats["severe_AE_rate"]
    response_rate = cohort_stats["response_rate"]

    if phase == "phase_1":
        if death_rate > 0.10:
            return "fail", f"Death rate {death_rate:.1%} exceeds 10% Phase 1 safety threshold"
        if severe_ae_rate > 0.25:
            return "fail", f"Severe AE rate {severe_ae_rate:.1%} exceeds 25% Phase 1 safety threshold"
        if death_rate > 0.07 or severe_ae_rate > 0.20:
            return "borderline", f"Death rate {death_rate:.1%} / severe AE rate {severe_ae_rate:.1%} near safety threshold — needs judgment"
        return "pass", f"Death rate {death_rate:.1%}, severe AE rate {severe_ae_rate:.1%} — within safety bounds"

    if phase == "phase_2":
        if response_rate < 0.20:
            return "fail", f"Response rate {response_rate:.1%} below 20% — no efficacy signal"
        if death_rate > 0.08 or severe_ae_rate > 0.20:
            return "fail", f"Safety concern carried into Phase 2: death rate {death_rate:.1%}, severe AE {severe_ae_rate:.1%}"
        if response_rate < 0.30:
            return "borderline", f"Response rate {response_rate:.1%} is marginal — needs judgment"
        return "pass", f"Response rate {response_rate:.1%} — efficacy signal present"

    if phase == "phase_3":
        # Phase 3 needs a control arm comparison — simulate control arm separately
        # (see "Control arm simulation" section below)
        control_response_rate = cohort_stats.get("control_response_rate", 0.0)
        margin = response_rate - control_response_rate
        if margin < 0.05:
            return "fail", f"Treatment arm ({response_rate:.1%}) did not beat control ({control_response_rate:.1%}) by required margin"
        if death_rate > 0.06 or severe_ae_rate > 0.15:
            return "fail", f"Phase 3 safety concern: death rate {death_rate:.1%}, severe AE {severe_ae_rate:.1%}"
        if margin < 0.10:
            return "borderline", f"Margin over control ({margin:.1%}) is positive but modest — needs judgment"
        return "pass", f"Beat control by {margin:.1%} margin with acceptable safety"

    return "fail", "Unknown phase"
```

(Tune exact thresholds as needed once you see real output, but implement this structure.)

### Control arm simulation for Phase 3

If `control_arm in ("placebo", "active_comparator")`, simulate a SEPARATE cohort of the same size with `dose_numeric = 0` (for placebo) or a reference drug's typical `(Emax, ED50)` (for active_comparator — use a generic moderate-effect default, e.g. Emax=0.4, ED50=1.5, representing "standard of care"). Compute that cohort's `response_rate` the same way, store as `control_response_rate` in the stats dict for the gate check above. If `control_arm == "none"`, set `control_response_rate = 0` and flag in the reason text that there's no real comparator (this should usually push toward "fail" or at least "borderline" per FDA norms, consistent with what the old `evaluate_regulatory()` used to penalize).

---

## CMO LLM call — new role: interpreter + borderline tie-breaker, NOT scorer

The LLM is called in exactly two situations now:
1. **The phase gate result is "borderline"** — LLM reads the real cohort stats + retrieved historical evidence + drug biology, and decides pass or fail, with reasoning. This REPLACES the old per-branch scoring call.
2. **At the very end**, for the single best surviving path only, one final narration call that walks through the whole journey (every phase it passed, with real numbers from each) and explains it in plain English for the UI.

Drop the old `negotiate_evaluators()` function and the 5 evaluator calls entirely — replace with the phase gate + cohort stats above. Keep `knowledge/retrieval.py` (similar historical trials, regulatory guidance) as context fed into the LLM calls above; that machinery is still useful and doesn't need to change, just remember to FIX the drug_biology cross-contamination bug mentioned earlier while you're in there.

Example borderline-call prompt structure:
```
You are a Chief Medical Officer reviewing a simulated trial result.
A virtual cohort of {n} patients was simulated for this design:
- Death rate: {death_rate:.1%}
- Severe AE rate: {severe_ae_rate:.1%}
- Response rate: {response_rate:.1%}
- Dropout rate: {dropout_rate:.1%}

This result is BORDERLINE against the Phase {phase} gate: {borderline_reason}

Relevant historical trial evidence: {evidence_context}
Drug biology: {mechanism_of_action}, known toxicities: {known_toxicities}

Should this design ADVANCE to the next phase or be REJECTED?
Respond ONLY with valid JSON: {{"decision": "advance"|"reject", "reasoning": "<2-3 sentences>"}}
```

---

## MCTS / tree structure changes

The tree now branches BETWEEN phases, with each node representing "a design + its simulated cohort outcome at that phase," not a flat design tuple scored once.

- Root → children are candidate Phase 1 designs (dose, n_patients within phase-appropriate range, selection, control_arm — duration becomes more meaningful once you reach Level 2)
- Each Phase 1 child gets its cohort simulated immediately upon creation (not lazily) since the gate check determines if it can have children at all
- A Phase 1 node that PASSES becomes eligible to have Phase 2 children generated (MCTS can try MULTIPLE different Phase 2 designs as children of the same surviving Phase 1 parent — e.g. same dose carried forward, but different n_patients or selection strategy)
- A Phase 1 node that FAILS has no children — dead branch, but its failure reason + dose level gets recorded (see Level 3)
- Same pattern Phase 2 → Phase 3
- UCB1 selection logic stays structurally the same (explore vs exploit tradeoff) but the score being optimized is now the simulated `response_rate` (or a composite of response_rate weighted by safety margin) instead of the old heuristic/LLM score

## Level 3 — search-informed dose memory (implement after Level 1 is solid and tested)

Maintain a simple in-memory record during a single simulation run: `failed_doses_by_phase = {"phase_1": [], "phase_2": [], ...}`. When a branch fails specifically due to a SAFETY gate failure (not efficacy failure), record `(dose_numeric, death_rate, severe_ae_rate)` to this list for that phase. When MCTS is selecting which NEW design to try next at that phase, apply a UCB1 score penalty proportional to how close the candidate's dose is to previously-failed unsafe doses at that phase (e.g. if dose=3.0/high already failed safety, penalize exploring dose=3.0 again more than dose=1.0, but don't forbid it outright — UCB1's exploration term should still allow occasional re-confirmation). This should be visibly different in the tree: later Phase 1 branches in the same run should cluster toward lower/safer doses if early high-dose attempts failed.

## Level 2 — time-resolved simulation (implement after Level 1 + Level 3 are both working and tested — this is the most complex piece, don't rush it)

Instead of computing `exposure_i` once, simulate in discrete weekly steps across `duration_weeks`:
- Use `pk_half_life_hours` (convert to weeks) to compute what fraction of steady-state concentration has been reached by week `t`: `fraction_of_steady_state(t) = 1 - 0.5^(t / half_life_weeks)` (standard PK accumulation approximation — after ~5 half-lives you're essentially at steady state, this formula captures that)
- `exposure_i(t) = dose_numeric * sensitivity_i * fraction_of_steady_state(t)`
- Recompute `raw_effect_i(t)` using Emax/ED50 against this time-varying exposure
- A patient's final response classification is based on their exposure trajectory integrated/averaged over the LAST portion of the trial (e.g. average effect over weeks reaching ≥80% steady state) — if the trial is too short relative to half-life, most patients never reach meaningful exposure, and `response_rate` organically comes out low WITHOUT any artificial "timeline penalty" being bolted on
- Dropout can also now be sampled per-week (cumulative risk increases with AE severity experienced at that point), giving genuinely time-varying attrition instead of one flat sampled rate

This explicitly REPLACES the old `evaluate_timeline()` evaluator's job — duration now has a real mechanistic consequence instead of a hand-tuned rule comparing to "historical benchmark weeks."

---

## File-by-file scope

**New files:**
- `engine/patient_cohort.py` — virtual patient generation + Level 1 (and later Level 2) per-patient simulation logic, cohort aggregation
- `engine/phase_gate.py` — the `check_phase_gate()` function and control-arm simulation logic
- `engine/dose_memory.py` — Level 3's failed-dose tracking and UCB1 bias adjustment helper

**Heavily rewritten:**
- `engine/mcts.py` — node now carries cohort simulation results, not just design params; phase-gated child generation
- `engine/simulator.py` — orchestration loop rewritten around phase-gate pass/fail/borderline instead of the old rollout-then-score pattern; borderline triggers the new CMO call
- `engine/scorer.py` — drastically simplified: this file's job shrinks to "call patient_cohort + phase_gate, and if borderline, call the new CMO interpreter prompt." DELETE `negotiate_evaluators()` and the old `cmo_synthesis()` scoring prompt (replace with the new borderline-decision prompt above).
- `knowledge/retrieval.py` — FIX the drug_biology cross-contamination bug (filter fallback match by indication, not just drug_class); otherwise keep retrieval logic, it's still useful as LLM context

**Deleted (no longer needed):**
- `engine/evaluators.py` (all 5 evaluator functions + the PREVALENCE table logic — note: keep the prevalence/indication-tier CONCEPT, but it should now inform `n_patients` realism / recruitment feasibility commentary in the final narration, not feed a scoring formula)
- `engine/confidence.py` (the old non-Bayesian one, already superseded)
- `engine/bayes_confidence.py` — needs a rewrite, not deletion: confidence should now be computed from cohort simulation variance (run each cohort simulation multiple times — e.g. 50 repetitions of the same design — and look at how much `response_rate`/`death_rate` vary across repetitions; tight variance = high confidence, wide variance = low confidence) rather than from evaluator agreement, which no longer exists

**Frontend changes (after backend is solid — don't start this until backend round-trips correctly):**
- `TreeViz.jsx` — node click detail panel should show real cohort stats (death/severe AE/response/dropout rates) and the gate decision reason, not design-tuple evaluator scores
- `ResultsPanel.jsx` — the 4-tab structure (Evaluators/Evidence/Confidence/CMO) needs the "Evaluators" tab replaced with a "Cohort Results" tab showing the simulated patient outcome breakdown per phase the surviving path went through
- `AgentFeed.jsx` — kill events now show the real gate-failure reason with real numbers

---

## Testing / verification approach (same discipline as before — use the logging system, not console prints)

After implementing Level 1, before touching Level 2 or 3: run a real simulation through the UI, then pull `GET /logs/simulation/{id}` and verify:
1. Different doses produce meaningfully different death/severe-AE/response rates (sanity check the Emax math isn't flat)
2. A drug with `black_box_warning=1` produces visibly worse safety outcomes than one without, all else equal
3. `ultra_targeted` selection with a drug that HAS a `biomarker` field produces better response rates than `broad` selection
4. Phase gates actually kill some branches with sensible reasons, and at least some branches survive to Phase 2/3
5. The final single best surviving path tells a coherent story when narrated

Do not move to Level 2/3 until Level 1 passes all five of these checks with real simulation output you've personally reviewed.
