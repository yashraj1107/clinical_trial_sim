"""
Scorer Module
Orchestrates candidate scoring for surviving Phase 3 paths, resolves borderline gates
with the LLM CMO interpreter, and maps results to UI compatible keys.
"""
import httpx
import json
import os
import time
from knowledge.retrieval import (
    retrieve_similar_trials, retrieve_drug_biology,
    retrieve_regulatory_guidance, build_evidence_context,
)
from engine.memory import get_cached, store_cache

async def run_llm_call(prompt: str, json_format: bool = False) -> str:
    """Helper to perform DeepSeek or Anthropic API completions."""
    provider = os.environ.get("LLM_PROVIDER", "anthropic")
    deepseek_key = os.environ.get("DEEPSEEK_API_KEY", "")
    anthropic_key = os.environ.get("ANTHROPIC_API_KEY", "")

    async with httpx.AsyncClient(timeout=30) as client:
        if provider == "deepseek":
            json_body = {
                "model": "deepseek-chat",
                "max_tokens": 500,
                "messages": [{"role": "user", "content": prompt}]
            }
            if json_format:
                json_body["response_format"] = {"type": "json_object"}
            resp = await client.post(
                "https://api.deepseek.com/chat/completions",
                headers={"Authorization": f"Bearer {deepseek_key}", "Content-Type": "application/json"},
                json=json_body,
            )
            return resp.json()["choices"][0]["message"]["content"].strip()
        else:
            resp = await client.post(
                "https://api.anthropic.com/v1/messages",
                headers={"x-api-key": anthropic_key, "anthropic-version": "2023-06-01",
                         "content-type": "application/json"},
                json={"model": "claude-sonnet-4-20250514", "max_tokens": 500,
                      "messages": [{"role": "user", "content": prompt}]},
            )
            return resp.json()["content"][0]["text"].strip()

async def score_branch(branch: dict, trial_input: dict, sim_logger=None) -> dict:
    """
    Score a candidate Phase 3 path. Reads simulated cohort stats,
    resolves borderline gates via LLM, and formats output.
    """
    branch_id = branch.get("id", "unknown")

    # 1. Cache check
    cached = get_cached(branch, trial_input)
    if cached:
        if sim_logger:
            sim_logger.log_cache_hit(branch_id, cached.get("confidence_pct", 0))
        cached["from_cache"] = True
        return cached

    # 2. Knowledge retrieval
    similar_trials = retrieve_similar_trials(branch, trial_input, top_k=5)
    drug_biology = retrieve_drug_biology(
        trial_input.get("drug_name", ""),
        trial_input.get("drug_class", ""),
        trial_input.get("target_condition", "")
    )
    regulatory = retrieve_regulatory_guidance(trial_input.get("target_condition", ""), "phase_3")
    evidence_context = build_evidence_context(branch, trial_input, similar_trials, drug_biology, regulatory)

    # 3. Read phase stats from candidate branch
    p1_stats = branch.get("phase_1_stats", {})
    p2_stats = branch.get("phase_2_stats", {})
    p3_stats = branch.get("phase_3_stats", {})

    p1_design = branch.get("phase_1_design", {})
    p2_design = branch.get("phase_2_design", {})
    p3_design = branch.get("phase_3_design", {})

    cmo_decisions = []
    cmo_reasons = []

    # 4. Resolve any borderline gates via LLM
    phases_to_check = [("phase_1", p1_design, p1_stats), ("phase_2", p2_design, p2_stats), ("phase_3", p3_design, p3_stats)]
    for phase_name, design, stats in phases_to_check:
        if not design or not stats:
            continue
        from engine.phase_gate import check_phase_gate
        res, reason = check_phase_gate(phase_name, stats)
        if res == "borderline":
            prompt = f"""You are a Chief Medical Officer reviewing a simulated trial result.
A virtual cohort of {design.get('n_patients')} patients was simulated for this design:
- Death rate: {stats.get('death_rate', 0.0):.1%}
- Severe AE rate: {stats.get('severe_AE_rate', 0.0):.1%}
- Response rate: {stats.get('response_rate', 0.0):.1%}
- Dropout rate: {stats.get('dropout_rate', 0.0):.1%}

This result is BORDERLINE against the Phase {phase_name} gate: {reason}

Relevant historical trial evidence: {evidence_context}

Should this design ADVANCE to the next phase or be REJECTED?
Respond ONLY with valid JSON: {{"decision": "advance"|"reject", "reasoning": "<2-3 sentences>"}}"""
            try:
                t0 = time.time()
                resp_text = await run_llm_call(prompt, json_format=True)
                print("================ BORDERLINE LLM CALL TRIGGERED ================")
                print(f"PROMPT:\n{prompt}")
                print(f"RESPONSE:\n{resp_text}")
                print("================================================================")
                if resp_text.startswith("```"):
                    resp_text = resp_text.split("```")[1]
                    if resp_text.startswith("json"):
                        resp_text = resp_text[4:]
                parsed = json.loads(resp_text)
                decision = parsed.get("decision", "reject")
                reasoning = parsed.get("reasoning", "Borderline case resolved by CMO.")
                cmo_decisions.append(decision)
                cmo_reasons.append(f"CMO Phase {phase_name.upper()} borderline call ({decision}): {reasoning}")
                if sim_logger:
                    sim_logger.log_llm_call(branch_id, prompt, resp_text, 1.0 if decision == "advance" else 0.0, int((time.time() - t0)*1000), True)
            except Exception as e:
                cmo_decisions.append("reject")
                cmo_reasons.append(f"CMO Phase {phase_name.upper()} borderline call failed: {str(e)}")
        else:
            cmo_decisions.append("advance")

    program_failed = "reject" in cmo_decisions

    # 5. Map simulated statistics to old evaluator keys so React frontend works
    death_rate = p3_stats.get("death_rate", 0.0)
    severe_ae_rate = p3_stats.get("severe_AE_rate", 0.0)
    response_rate = p3_stats.get("response_rate", 0.0)
    dropout_rate = p3_stats.get("dropout_rate", 0.0)

    # Safety score: higher safety = higher score
    safety_score = max(0.0, 1.0 - death_rate - severe_ae_rate)
    # Recruitment score: higher enrollment = higher score
    recruit_score = max(0.0, 1.0 - dropout_rate)
    # Regulatory score: clinical margin
    margin = response_rate - p3_stats.get("control_response_rate", 0.0)
    regulatory_score = max(0.0, min(1.0, margin))
    # Cost score: budget scaling
    budget = trial_input.get("budget_millions", 80)
    p3_cost = p3_design.get("n_patients", 300) * 0.22 * (p3_design.get("duration_weeks", 52) / 52.0)
    cost_score = max(0.0, min(1.0, 1.0 - (p3_cost - budget) / max(1.0, budget)))
    # Timeline score
    timeline_score = max(0.0, min(1.0, 1.0 - (p3_design.get("duration_weeks", 52) / 104.0)))

    evaluator_scores = {
        "cost": cost_score, "recruitment": recruit_score, "safety": safety_score,
        "regulatory": regulatory_score, "timeline": timeline_score,
    }

    avg_score = sum(evaluator_scores.values()) / len(evaluator_scores)
    negotiated_score = avg_score if not program_failed else 0.1
    negotiation_outcome = "Passed all safety and efficacy gates." if not program_failed else "Rejected by CMO borderline gate check."

    cmo_score = max(0.0, min(1.0, margin)) if not program_failed else 0.1
    cmo_reasoning = "; ".join(cmo_reasons) if cmo_reasons else "All gates passed cleanly."

    final_score = round(
        negotiated_score * 0.25 +
        cmo_score        * 0.75,
        3
    )
    if program_failed:
        final_score = 0.1

    # 6. Bayesian confidence calculation
    from engine.bayes_confidence import compute_bayesian_confidence
    confidence = compute_bayesian_confidence(final_score, p3_design, trial_input, similar_trials)

    result = {
        **branch,
        "cost_score":        round(cost_score, 3),
        "recruitment_score": round(recruit_score, 3),
        "safety_score":      round(safety_score, 3),
        "regulatory_score":  round(regulatory_score, 3),
        "timeline_score":    round(timeline_score, 3),
        "cost_notes":        [f"Phase 3 Patients: {p3_design.get('n_patients')}", f"Cost: ${p3_cost:.1f}M"],
        "recruitment_notes": [f"Dropout Rate: {dropout_rate:.1%}"],
        "safety_notes":      [f"Death Rate: {death_rate:.1%}", f"Severe AE Rate: {severe_ae_rate:.1%}"],
        "regulatory_notes":  [f"Response Rate: {response_rate:.1%}", f"Control Response: {p3_stats.get('control_response_rate', 0.0):.1%}", f"Margin: {margin:.1%}"],
        "timeline_notes":    [f"Phase 3 Duration: {p3_design.get('duration_weeks')} weeks"],
        "negotiated_score":    round(negotiated_score, 3),
        "negotiation_outcome": negotiation_outcome,
        "cmo_score":     round(cmo_score, 3),
        "cmo_reasoning": cmo_reasoning,
        "final_score":    final_score,
        "confidence_pct": confidence["confidence_pct"],
        "confidence_breakdown": confidence,
        "n_similar_trials":    len(similar_trials),
        "avg_similarity":      round(sum([t.get("similarity_score", 0) for t in similar_trials]) / len(similar_trials) if similar_trials else 0.0, 3),
        "similar_trials":      similar_trials[:3],
        "evidence_nct_ids":    [t.get("nct_id") for t in similar_trials if t.get("nct_id")],
        "has_drug_biology":    drug_biology is not None,
        "drug_biology":        drug_biology,
        "regulatory_guidance": regulatory,
        "from_cache":          False,
        "status":              "scored",
    }

    if sim_logger:
        sim_logger.log_evaluator_result(branch_id, branch, result)

    store_cache(branch, trial_input, result)
    return result
