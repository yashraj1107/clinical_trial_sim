# TrialSim — Project Handoff Document

## What This Project Is

TrialSim is a multi-agent clinical trial design simulation engine. Given a drug + target indication, it explores thousands of possible trial designs (phase, patient count, dosage, duration, patient selection, control arm), eliminates invalid designs via FDA hard constraints, and ranks the survivors using a hybrid scoring system that combines deterministic rules, real historical evidence (ClinicalTrials.gov + ChEMBL), Monte Carlo simulation, and an LLM acting as a "Chief Medical Officer" reviewer.

The architecture is inspired by chess engines: it uses Monte Carlo Tree Search (MCTS) with UCB1 selection to explore the decision space efficiently rather than brute-forcing every combination, and uses simulation (rollouts) to evaluate branches rather than relying purely on LLM judgment.

This is a portfolio project intended to demonstrate deep agentic/architectural thinking — not a real clinical tool. The bar is "does this show genuine systems thinking" not "is this validated for real trial design."

---

## Stack

- **Backend**: Python, FastAPI, WebSocket streaming, SQLite (no ORM, raw `sqlite3`)
- **Frontend**: React (no TypeScript), D3.js for tree visualization, inline styles (no CSS framework)
- **LLM**: DeepSeek API (OpenAI-compatible chat completions endpoint) — `LLM_PROVIDER=deepseek` env var, also supports Anthropic as fallback
- **Containerization**: Podman + podman-compose, two containers (backend on :8000, frontend nginx on :3000)
- **Data sources**: ClinicalTrials.gov API v2 (real historical trials), ChEMBL REST API (drug biology/mechanism data) — both fetched manually and stored as local JSON, then loaded into SQLite via a seed script (live API calls proved unreliable, so we pivoted to "fetch once manually, cache forever")

---

## Architecture — Full Pipeline

```
User Input (drug name, condition, drug class, prior safety data, budget, sponsor type)
    ↓
MCTS Tree (500 iterations, UCB1 selection)
    — Decision dimensions: phase, n_patients, dosage_level, duration_weeks,
      patient_selection, control_arm
    — Hard constraints kill invalid branches early (e.g. Phase 1 >80 patients,
      Phase 3 <300 patients, high dose + limited safety data)
    — n_patients is phase-aware (DECISION_SPACE_BY_PHASE) so Phase 1 only
      offers 20-60 patients, Phase 3 only offers 300-500
    — Each rollout calls Monte Carlo simulation (50 sims) for fast scoring
    ↓
Diverse Candidate Selection (top ~9, attempts to include all 3 phases)
    ↓
For each candidate (full pipeline, NOT cached path):
    1. Cache check (SQLite branch_memory table, hash of design + context)
    2. Knowledge retrieval:
       - Similar historical trials (cosine similarity on feature vector encoding
         of phase/patients/duration/dosage/selection/control/drug_class/safety)
       - Drug biology (mechanism of action, target pathway, biomarker, toxicities,
         PK data) — from ChEMBL or hardcoded fallback
       - FDA regulatory guidance snippets (hardcoded by indication + phase)
    3. Monte Carlo simulation (500 sims) — stochastic trial outcome modeling
    4. Adaptive design modeling — interim analysis, sample size re-estimation,
       response-adaptive randomization potential
    5. 5 specialized evaluators (Cost, Recruitment, Safety, Regulatory, Timeline)
       — each is pure Python rule-based logic informed by retrieved evidence
    6. Negotiation — combines 5 evaluator scores with veto rules (Safety <0.35
       vetoes, Regulatory <0.30 vetoes) and dissent/compromise logic
    7. CMO synthesis — single LLM call (DeepSeek) that reads evaluator scores,
       evidence, MC results, and adaptive design info, returns a final score
       + reasoning
    8. Bayesian confidence — NOT just the final score; measures how much to
       TRUST the score, based on evidence quantity, evaluator agreement,
       MC variance
    9. Store in cache
    ↓
Rank by final_score, return top 5 with full breakdown
```

All of this streams live to the frontend via WebSocket events (`mcts_progress`, `branch_killed`, `agent_start`, `agent_scored`, `cache_hit`, `tree_data`, `results`, etc.) so the UI shows the simulation happening in real time.

---

## File Structure

```
clinical-trial-sim/
├── compose.yaml                  — podman-compose, 2 services (backend, frontend)
├── .env                          — ANTHROPIC_API_KEY, DEEPSEEK_API_KEY, LLM_PROVIDER, MCTS_ITERATIONS
├── backend/
│   ├── Dockerfile
│   ├── main.py                   — FastAPI app, WebSocket endpoint, /health, /logs/* REST endpoints
│   ├── seed.py                   — loads local JSON files + hardcoded biology into SQLite (run once manually)
│   ├── requirements.txt
│   ├── data/                     — manually downloaded JSON from ClinicalTrials.gov + ChEMBL
│   │   ├── trials_nsclc.json
│   │   ├── trials_depression.json
│   │   ├── trials_sma.json
│   │   ├── bio_pembrolizumab.json
│   │   ├── bio_osimertinib.json
│   │   └── bio_ketamine.json
│   ├── models/
│   │   └── schemas.py            — Pydantic TrialInput model
│   ├── knowledge/
│   │   ├── db.py                 — SQLite schema (historical_trials, drug_biology,
│   │   │                           branch_memory, regulatory_guidance, simulation_runs,
│   │   │                           simulation_events, evaluator_logs, llm_calls, retrieval_logs)
│   │   ├── retrieval.py          — similarity search (cosine sim on feature vectors),
│   │   │                           evidence context builder for LLM prompts, includes
│   │   │                           hardcoded indication PREVALENCE map (NSCLC=common,
│   │   │                           SMA=rare, etc.) to prevent LLM hallucinating rarity
│   │   ├── regulatory.py         — hardcoded FDA guidance snippets by indication+phase
│   │   └── fetcher.py            — ORIGINAL live-fetch approach (now unused/unreliable,
│   │                                kept for reference; ClinicalTrials.gov v2 API
│   │                                rejected the `fields` param and `filter.phase`
│   │                                param in our testing — just omit them)
│   └── engine/
│       ├── constraints.py        — DECISION_SPACE (full dims), DECISION_SPACE_BY_PHASE
│       │                           (phase-aware n_patients), check_hard_constraints()
│       ├── mcts.py                — MCTSNode class, UCB1, expand_one() (phase-aware),
│       │                           rollout() (now calls Monte Carlo), heuristic_score()
│       │                           (legacy, being phased out in favor of MC)
│       ├── monte_carlo.py        — NEW (Phase 3). Stochastic single-trial simulator +
│       │                           full distribution (500 sims). Models recruitment,
│       │                           dropout, adverse events, endpoint achievement,
│       │                           cost overrun. Returns SimulationResult dataclass.
│       │                           STATUS: scores are currently too low/pessimistic
│       │                           (Phase 2 designs scoring 0.25-0.45 mean success
│       │                           rate when they should be 0.45-0.65). Needs
│       │                           recalibration — see "Known Issues" below.
│       ├── adaptive.py           — NEW (Phase 3). Interim analysis modeling,
│       │                           sample-size re-estimation, response-adaptive
│       │                           randomization. Uses normal CDF approximation
│       │                           for power calculations. Largely untested in
│       │                           production runs yet.
│       ├── bayes_confidence.py   — NEW (Phase 3). Replaces old confidence.py.
│       │                           Beta-Bayesian posterior updating from similar
│       │                           trials + evaluator agreement + MC variance.
│       │                           STATUS: was returning near-identical confidence
│       │                           regardless of score (~36-39% always) — partially
│       │                           fixed by adding score-extremity bonus to
│       │                           interval_confidence, not fully verified yet.
│       ├── confidence.py         — OLD non-Bayesian confidence engine (Phase 2,
│       │                           superseded by bayes_confidence.py but file
│       │                           still present)
│       ├── evaluators.py         — 5 evaluator functions: evaluate_cost,
│       │                           evaluate_recruitment, evaluate_safety,
│       │                           evaluate_regulatory, evaluate_timeline.
│       │                           Each takes (branch, trial_input, similar_trials,
│       │                           drug_biology[, regulatory_guidance for regulatory
│       │                           only]) and returns (score 0-1, notes list).
│       │                           Has INDICATION_PREVALENCE tiers (common/moderate/
│       │                           rare) used by evaluate_recruitment so NSCLC isn't
│       │                           treated as a rare disease.
│       ├── memory.py              — branch cache: hash design+context, get_cached(),
│       │                           store_cache(). SQLite branch_memory table.
│       ├── scorer.py              — orchestrates the full per-branch pipeline
│       │                           (retrieval → MC → adaptive → evaluators →
│       │                           negotiate → CMO LLM call → Bayesian confidence
│       │                           → cache store). negotiate_evaluators() has the
│       │                           veto/dissent logic.
│       ├── simulator.py           — MCTS loop orchestrator: select(), expand,
│       │                           rollout, backpropagate, diverse candidate
│       │                           selection across phases, then scores top
│       │                           candidates via scorer.py. Streams all
│       │                           WebSocket events.
│       └── logger.py              — SimulationLogger class. Writes structured
│                                    logs to SQLite tables (simulation_runs,
│                                    simulation_events, evaluator_logs, llm_calls,
│                                    retrieval_logs) so /logs/* REST endpoints
│                                    can be queried for debugging without
│                                    needing console access.
└── frontend/
    ├── Dockerfile                 — multi-stage build, node:18-alpine → nginx:alpine
    │                                (NOTE: had to use docker.io/library/ prefix for
    │                                both node and nginx images — bare "nginx:alpine"
    │                                failed short-name resolution in this Podman setup)
    ├── nginx.conf                 — proxies /ws/ to backend:8000 for WebSocket
    ├── package.json
    ├── public/index.html
    └── src/
        ├── index.js
        ├── App.jsx                — main layout, sim header bar (sim_id, nodes,
        │                            killed, scored, cache_hits live), preset
        │                            selector, form, run/stop button, progress bar,
        │                            clickable-node detail panel, links to
        │                            /logs/simulations and /logs/simulation/{id}
        └── components/
            ├── TreeViz.jsx         — D3 hierarchy tree, live-animates as MCTS
            │                        runs, clickable nodes (onNodeClick prop bubbles
            │                        to App.jsx), color-coded by score/killed status
            ├── AgentFeed.jsx       — grouped/collapsible event feed (MCTS phase,
            │                        Scoring phase), shows per-evaluator mini bars
            │                        per scored branch, highlights negotiation
            │                        conflicts in red
            └── ResultsPanel.jsx    — progressive card reveal (staggered animation),
                                     4 tabs per result (Evaluators / Evidence /
                                     Confidence / CMO), confidence ring SVG,
                                     evaluator bar charts

```

---

## Database Schema (SQLite, `/data/trialsim.db` inside backend container, persisted via Podman named volume `trialsim_data`)

```sql
historical_trials   — real trials from ClinicalTrials.gov (nct_id, condition, phase,
                       n_patients, duration_weeks, dosage_level, patient_selection,
                       control_arm, sponsor_type, outcome, dropout_rate, success_rate, etc.)
drug_biology         — mechanism_of_action, target_pathway, biomarker, pk_half_life_hours,
                       known_toxicities (JSON), approval_status, black_box_warning
branch_memory        — cache: branch_hash (sha256 of design+context) → all scores +
                       confidence_breakdown (JSON) + cmo_reasoning + evidence_used (JSON)
regulatory_guidance  — indication_area, phase, guidance_type, guidance_text, source, year
simulation_runs       — one row per full simulation (drug, condition, status, timing,
                       node/kill/score counts, top result summary)
simulation_events     — generic event log (mcts_progress, branch_killed snapshots)
evaluator_logs        — one row per branch scored: all 5 evaluator scores, negotiated_score,
                       cmo_score, final_score, confidence_pct, n_similar_trials, etc.
llm_calls              — every CMO LLM call: prompt_length, response_length, score_returned,
                       latency_ms, success, error
retrieval_logs         — every retrieval: n_trials_found, similarity stats, has_drug_biology,
                       has_regulatory
```

REST endpoints to inspect these without console access:
- `GET /health` — knowledge base counts
- `GET /logs/simulations?limit=20` — list recent runs
- `GET /logs/simulation/{sim_id}` — full detail: run + evaluator_results + llm_calls + retrievals + events
- `GET /logs/latest` — redirects to most recent sim detail
- `GET /logs/stats` — aggregate stats across all runs

---

## How To Run

```bash
cd clinical-trial-sim
echo "ANTHROPIC_API_KEY=" > .env
echo "DEEPSEEK_API_KEY=sk-..." >> .env
echo "LLM_PROVIDER=deepseek" >> .env
echo "MCTS_ITERATIONS=500" >> .env

podman-compose up --build
# wait for both containers up
podman exec -it trialsim-backend python seed.py   # one-time, loads knowledge base
```

Open `http://localhost:3000`. Three presets available: Oncology Biologic (NSCLC + pembrolizumab-like), Rare Disease Gene Therapy (SMA), CNS Small Molecule (TRD/ketamine-like).

**IMPORTANT DEPLOYMENT GOTCHAS** (cost us a lot of time, don't repeat):
1. Podman on this machine does NOT resolve short image names — must use `docker.io/library/nginx:alpine` and `docker.io/library/node:18-alpine` explicitly in Dockerfiles, or builds fail with "short-name did not resolve to an alias."
2. `podman-compose build` aggressively caches layers — after editing backend Python files, sometimes the old image gets reused. When in doubt: `podman cp <local_file> trialsim-backend:/app/<path>` to hot-patch a running container (uvicorn has `--reload` so it picks up changes), rather than rebuilding. Faster iteration loop.
3. Python's `sqlite3.Connection` does NOT have a `.changes()` method — use `cursor.rowcount` or just `+= 1` per successful insert, not `conn.changes()`.
4. ClinicalTrials.gov API v2: omit the `fields` parameter entirely (passing it causes HTTP 400) and don't bother with `filter.phase` (also caused 400s in testing) — just fetch default fields and filter phase client-side from `protocolSection.designModule.phases`.
5. When LLM_PROVIDER env var is read at module import time (top-level constant), it can get baked in stale if the module was imported before env vars were fully set — fixed by reading `os.environ.get("LLM_PROVIDER", ...)` dynamically INSIDE the function that needs it, not as a module-level constant.

---

## Evolution / What Changed and Why (chronological)

**V1 (initial build)**: Brute-force generated all ~972 branch combinations, ran hard constraints, then called the LLM (originally Anthropic, switched to DeepSeek) on EVERY surviving branch. Took 3-8 minutes per simulation. Worked but slow and not "advanced."

**V2 (MCTS introduced)**: Replaced brute force with proper MCTS (UCB1 selection, lazy expansion, heuristic rollout scoring). Got simulation time down to seconds. But initial heuristic_score() function had a bug that always favored Phase 1 regardless of sponsor/safety profile, so all results were Phase 1. Also `killed_nodes` was stuck at 0 because constraint-checking only fired on fully-expanded leaf nodes, which MCTS rarely reached in 500 iterations across a 6-dimension, ~1944-leaf tree.

**Phase 2 (Knowledge base + evaluators)**: Added real ClinicalTrials.gov + ChEMBL data (fetched manually after live API calls proved unreliable — 400 errors on `fields`/`filter.phase` params), SQLite storage, cosine-similarity retrieval, replaced the single LLM scorer with 5 specialized rule-based evaluators (Cost/Recruitment/Safety/Regulatory/Timeline) that each read retrieved evidence, added a negotiation protocol between evaluators (veto rules, dissent/compromise), and a confidence engine that measures evidence-quality rather than just echoing the score. Fixed the Phase-1-bias bug by making `n_patients` phase-aware (`DECISION_SPACE_BY_PHASE`) so MCTS can't even generate Phase 3 designs with <300 patients, and tuned heuristic_score's "phase ambition" term so Big Pharma + moderate/strong safety data properly rewards Phase 2/3 over Phase 1. Fixed `killed_nodes` by adding early partial-constraint checking (`check_partial_constraints`) during expansion AND by making the rollout in `simulator.py` always attempt to complete+score a full branch (instead of giving up with a placeholder 0.5), which surfaces constraint failures that were previously invisible.

**Logging added**: Built the full SimulationLogger + SQLite log tables + REST endpoints described above, specifically so structured debugging could happen via `curl` without needing to re-run with print statements. This was extremely valuable for diagnosing the MCTS/evaluator bugs above.

**Frontend rebuild**: Original TreeViz was a static scatter-plot rendered once after MCTS completed. Rebuilt as a live-animating D3 hierarchy tree with clickable nodes (shows decisions/kill-reason/visit-count in a detail panel). AgentFeed rebuilt from a flat scrolling log into collapsible grouped sections (MCTS phase vs Scoring phase) with mini evaluator bar charts per scored branch and red highlighting when evaluators disagree. ResultsPanel rebuilt with staggered "cards animate in one at a time" reveal and 4 tabs per result (Evaluators/Evidence/Confidence/CMO). App.jsx got a persistent sim-metadata header bar and direct links to the logging REST endpoints.

**Phase 3 (current, IN PROGRESS / NOT FULLY WORKING)**: Started replacing the heuristic MCTS rollout scorer with a proper Monte Carlo simulation engine (500 stochastic sims per design scoring final candidates, 50 for MCTS rollouts) that models recruitment efficiency, dropout, adverse events, endpoint achievement probability, and cost overrun as sampled Beta distributions per drug-class. Added an adaptive trial design modeler (interim analysis / sample-size re-estimation / response-adaptive randomization, using a hand-rolled normal-CDF approximation for power calculations since no scipy). Replaced the confidence engine with a proper Bayesian Beta-posterior version that updates from similarity-weighted historical trial outcomes plus evaluator agreement plus MC variance, outputting a credible interval instead of just a percentage.

---

## Known Issues / Where We Got Stuck (THIS IS THE IMPORTANT PART FOR YOU)

### Issue 1: Monte Carlo scores are systematically too low/pessimistic

In the most recent test run, Phase 2 NSCLC designs (which should reasonably score 45-65% mean success rate for a well-funded Big Pharma sponsor with an approved drug class) were coming back at 23-45%. Phase 3 designs were scoring even lower (~23%), and almost all simulations were hitting `endpoint_failure` as the primary failure mode.

Root causes identified so far:
1. The `run_single_trial()` function in `monte_carlo.py` applies multiple multiplicative/subtractive penalties in sequence (recruitment penalty, safety penalty, cost penalty, power-ratio penalty on `ep_mean`) and they compound too aggressively.
2. Specifically, there's a "power ratio" penalty: if `completers / n_patients_planned < 0.8`, it halves `ep_mean` via `ep_mean * (0.5 + power_ratio * 0.5)`. Since recruitment_efficiency priors are ~0.68-0.72 (i.e., NOT 100%), a huge fraction of simulated trials naturally fall below the 0.8 threshold purely from sampling noise, so this penalty fires constantly and tanks scores even for objectively reasonable designs.
3. We already tried: flooring `ep_mean` at 0.25 before sampling, loosening the recruitment-failure kill threshold from 0.6→0.5 and the penalty from 0.3→0.15, loosening the severe-AE kill threshold from 0.35→0.45, and raising the budget-overrun kill threshold from 80%→400% (Phase 3 biologics legitimately cost 3-5x a $80M budget in our cost model, so 80% was killing nearly all Phase 3 designs outright). These helped somewhat but mean scores are still too low as of the last untested edit.
4. **What's NOT yet fixed**: the power-ratio penalty logic itself needs revisiting — it's likely double-penalizing alongside the separate `recruitment_penalty` and `dropout` mechanics that already account for under-enrollment. Recommend either removing the power-ratio penalty on `ep_mean` entirely (since recruitment_penalty already captures this) or making it much gentler (e.g. only kick in below 0.6 ratio, and scale less harshly).
5. We were unable to actually re-run and verify the fix in this environment due to a `ModuleNotFoundError: No module named 'engine'` when trying to test `monte_carlo.py` in isolation — this is just a `sys.path` / working-directory issue when running ad-hoc test scripts outside the container (the actual backend container has `/app` on its path and works fine via `podman exec`), not a real bug in the shipped code. Whoever picks this up should test by hot-patching the running container and re-running a real simulation through the UI/WebSocket, then checking `GET /logs/simulation/{id}` — not by trying to `import engine.monte_carlo` from an arbitrary shell.

### Issue 2: `avg_similarity` showing as `0.0` in evaluator_logs despite retrieval_logs showing `1.0`

In `/logs/simulation/{id}` output, the `retrievals` array correctly shows `avg_similarity: 1.0` (retrieval is working), but the `evaluator_results` array shows `avg_similarity: 0.0` for the same branch. This means `SimulationLogger.log_evaluator_result()` in `logger.py` is reading the similarity value from the wrong place — it currently does:
```python
avg_sim = scored.get("confidence_breakdown", {}).get("avg_similarity", 0)
```
But after the Bayesian confidence rewrite, `confidence_breakdown` (now actually the dict returned by `compute_bayesian_confidence()`) no longer has a top-level `avg_similarity` key — that field doesn't exist in the new Bayesian confidence dict structure (it has `evidence_weight`, `n_effective_trials`, `credible_interval`, `breakdown: {evaluator_std, mc_std, ...}` instead). This is a straightforward field-name mismatch from the Phase 2 → Phase 3 confidence engine swap that needs to be patched in `logger.py`'s `log_evaluator_result()` method — either pull `n_effective_trials` instead, or pass the actual similar_trials list separately so it can compute avg similarity directly.

### Issue 3: MCTS still favors Phase 1 in some runs

Even after the phase-ambition heuristic fix in `mcts.py`, some simulation runs still return mostly/all Phase 1 candidates in the top 9. This is likely now DOWNSTREAM of Issue 1 — if Monte Carlo rollout scores for Phase 2/3 are artificially low (because of the power-ratio over-penalty), MCTS's UCB1 selection will naturally avoid exploring those branches deeply, regardless of how well-tuned the phase-ambition bonus is. **Fixing Issue 1 will likely substantially fix Issue 3 as a side effect** — recommend re-testing Phase diversity only after Monte Carlo calibration is fixed, not in parallel.

### Issue 4: Bayesian confidence was returning near-identical values regardless of score

Initial implementation of `compute_bayesian_confidence()` in `bayes_confidence.py` returned ~36-39% confidence almost regardless of whether the final_score was 0.87 or 0.45. We patched this by adding a "score extremity" bonus to `interval_confidence` (scores far from 0.5 get a confidence boost, since they're "less borderline"), and rebalanced the weighted average across the four confidence components (evidence/agreement/interval/MC). This was NOT verified with a real end-to-end run before we had to stop — needs re-testing.

---

## What To Do Next (recommended order)

1. **Fix Monte Carlo calibration (Issue 1)** — this is the highest-priority blocker. Specifically look hard at the power-ratio penalty on `ep_mean` inside `run_single_trial()` in `monte_carlo.py`. Consider removing it or making it much gentler, since it's likely double-counting with the separate recruitment/dropout penalties already applied. Target: a well-designed Phase 2 NSCLC trial (150-200 patients, medium dose, 52-96wk, targeted selection, placebo control, Big Pharma sponsor, moderate safety data) should produce a Monte Carlo mean_success_rate somewhere in the 0.45-0.65 range, not 0.20-0.35.

2. **Fix the avg_similarity field mismatch in logger.py (Issue 2)** — quick fix, just needs the right field name pulled from the new Bayesian confidence dict structure (or pass similar_trials directly to the logger call).

3. **Re-verify Phase diversity (Issue 3)** — re-run a full simulation through the actual UI after #1 is fixed, check `/logs/simulation/{id}` to confirm Phase 1/2/3 are all represented in the top candidates again (this worked correctly back in the Phase 2 milestone, before Monte Carlo was introduced — see the "Phase 2" section above, where we have confirmed-good example output with proper phase diversity and sensible scores).

4. **Re-verify Bayesian confidence varies meaningfully with final_score (Issue 4)** — after #1-3 are stable, run a few simulations and sanity check that confidence_pct values aren't all clustering around the same number, and that the credible_interval narrows when there's more historical evidence (n_similar_trials=5, high avg_similarity) vs widens when there's little/no evidence.

5. Only after the above four are solid: consider whether `adaptive.py` (interim analysis / SSR / RAR modeling) is producing sensible numbers — it was wired into the CMO prompt context but has not been carefully scrutinized yet since the team's attention was on Monte Carlo calibration.

**Testing method recommendation**: Don't try to unit-test these modules in isolation via ad-hoc python shells (path issues, and isolated testing won't catch issues that only show up in the full pipeline with real retrieved evidence). Instead: hot-patch the running container with `podman cp`, run a real simulation through the web UI (or trigger the WebSocket directly), then pull `GET http://localhost:8000/logs/simulation/{sim_id}` and inspect the JSON. This was by far the most effective debugging loop we found — treat the structured logging system as the primary instrument, not console prints.

---

## Design Philosophy / Things to Preserve

- **Hard constraints are non-negotiable Python logic, never LLM judgment** (`constraints.py`). This is intentional — FDA minimums (Phase 1 ≤80 patients, Phase 3 ≥300 patients, minimum durations, etc.) should never be "argued around" by an LLM.
- **The LLM (CMO) is explicitly instructed to defer to the evaluator consensus unless it has a CONCRETE reason to deviate** — earlier versions had the CMO chronically over-penalizing trial duration vs ad-hoc "historical benchmarks" it was citing, producing systematically low scores. The current prompt includes explicit calibration rules ("stay within 0.10 of negotiated score unless you identify something evaluators missed") — preserve this discipline when iterating on the Monte Carlo fix, don't let the LLM compensate for miscalibrated MC scores by just overriding them; fix the MC math itself.
- **Indication prevalence must be explicit context**, not left to LLM world-knowledge — the system was repeatedly hallucinating that NSCLC (2.2M cases/year, NOT rare) was a "rare disease" requiring small trials, until we added an explicit `PREVALENCE` lookup table injected into both the evidence context (for the LLM) and the recruitment evaluator (rule-based) logic. Any new evaluator or LLM-facing logic touching patient population size should consult/extend this table rather than re-deriving prevalence assumptions.
- **Everything must be loggable and queryable without re-running** — the SimulationLogger + REST endpoints pattern proved essential for diagnosing subtle bugs (e.g., the Phase-1-bias bug, the killed_nodes=0 bug) that would have been very hard to find by reading code alone. Any new component (Monte Carlo, Adaptive, Bayesian confidence) should have its key intermediate values logged somewhere queryable, not just its final output.

---

## Contact / Continuity Note

This project was built interactively in a chat session with heavy iterate-test-fix cycles using real simulation logs as the feedback signal (not unit tests). The person driving this (Yashraj) has ~2 years of backend engineering experience (Python/FastAPI/PostgreSQL/Redis/Celery/Docker/AWS) and is comfortable with Podman/containers, SQL, and reading structured logs, but prefers being given clear direction + structure rather than being handed finished code to read passively — when proposing fixes, explain the reasoning and the specific lines/logic to change, and let him apply/verify them via the container hot-patch workflow described above.
