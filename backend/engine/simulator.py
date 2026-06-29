"""
Simulator Module
Orchestrates the MCTS search and evaluation pipeline. Generates candidate paths,
scores them, resolves borderline gates, and performs the final journey narration.
"""
import os
import random
import time
import math
from engine.mcts import MCTSNode, SearchMemory
from engine.scorer import score_branch, run_llm_call
from engine.memory import get_cached, cache_stats, store_cache
from engine.logger import SimulationLogger

MCTS_ITERATIONS = int(os.environ.get("MCTS_ITERATIONS", 500))
TOP_N_SCORED = 9  # 3 per phase

def select(node: MCTSNode, search_memory, drug_class: str, iteration_idx: int) -> MCTSNode:
    """Select the next node to expand or simulate using UCB1 selection with soft failures tracking."""
    while True:
        if node.is_killed or node.is_terminal:
            return node
        if not node.children:
            return node

        # Determine next phase to evaluate branching limit
        if not node.decisions:
            next_phase = "phase_1"
        else:
            curr_phase = node.decisions.get("phase")
            if curr_phase == "phase_1":
                next_phase = "phase_2"
            elif curr_phase == "phase_2":
                next_phase = "phase_3"
            else:
                return node  # Phase 3 is terminal

        max_children = 15 if next_phase == "phase_1" else 10
        if len(node.children) < max_children:
            return node

        node = node.best_child_ucb1(search_memory, drug_class)

def node_to_event(node: MCTSNode) -> dict:
    """Format node details to stream over WebSockets to UI."""
    return {
        "id": node.id,
        "parent_id": node.parent.id if node.parent else None,
        "decision_key": node.decision_key,
        "decision_value": str(node.decision_value) if node.decision_value is not None else None,
        "visits": node.visits,
        "avg_score": round(node.avg_score, 3),
        "is_killed": node.is_killed,
        "kill_reason": node.kill_reason,
        "decisions": {k: str(v) for k, v in node.decisions.items()
                      if k not in ("prior_safety_data", "drug_class")},
    }

def collect_all_nodes(root: MCTSNode) -> list:
    """Traverse and collect all nodes in the tree."""
    result = []
    queue = [root]
    while queue:
        node = queue.pop(0)
        result.append(node)
        queue.extend(node.children)
    return result

def select_surviving_candidates(all_nodes: list, top_n: int = 9) -> list:
    """Select the best surviving candidate paths, preferring Phase 3 completion."""
    sorted_nodes = sorted(
        [n for n in all_nodes if n.visits > 0],
        key=lambda n: (n.avg_score, n.visits),
        reverse=True
    )

    # 1. Phase 3 survivors
    p3_survivors = [n for n in sorted_nodes if n.decisions.get("phase") == "phase_3" and not n.is_killed]
    if p3_survivors:
        return p3_survivors[:top_n]

    # 2. Phase 2 survivors
    p2_survivors = [n for n in sorted_nodes if n.decisions.get("phase") == "phase_2" and not n.is_killed]
    if p2_survivors:
        return p2_survivors[:top_n]

    # 3. Phase 1 survivors
    p1_survivors = [n for n in sorted_nodes if n.decisions.get("phase") == "phase_1" and not n.is_killed]
    if p1_survivors:
        return p1_survivors[:top_n]

    # Fallback to any active nodes
    fallback = [n for n in sorted_nodes if not n.is_killed]
    return fallback[:top_n]

async def run_simulation(trial_input: dict, emit, iterations: int = MCTS_ITERATIONS):
    """Run full simulation orchestrator."""
    sim_logger = SimulationLogger(trial_input, iterations)

    await emit("status", {
        "message": f"Initializing MCTS for {trial_input['drug_name']}...",
        "phase": "init",
        "sim_id": sim_logger.sim_id,
    })

    stats = cache_stats()
    await emit("cache_stats", {"total_cached": stats["total_cached"]})

    root = MCTSNode(decisions={})
    search_memory = SearchMemory()
    killed_count = 0

    await emit("status", {"message": f"Running {iterations} MCTS iterations (UCB1)...", "phase": "mcts"})
    await emit("mcts_start", {"iterations": iterations, "sim_id": sim_logger.sim_id})

    drug_class = trial_input.get("drug_class", "small_molecule")
    for i in range(iterations):
        node = select(root, search_memory, drug_class, i)

        if node.is_killed:
            node.backpropagate(0.0)
            continue

        child = node.expand_one(trial_input, search_memory)

        if child is None:
            if node.is_leaf and not node.is_terminal:
                score = node.rollout(trial_input)
                node.backpropagate(score)
            else:
                node.backpropagate(node.avg_score if node.visits > 0 else 0.3)
            continue

        if child.is_killed:
            killed_count += 1
            child.backpropagate(0.0)
            sim_logger.log_branch_killed(child.id, child.kill_reason or "", child.decisions)
            if killed_count % 10 == 0 or killed_count <= 5:
                await emit("branch_killed", {
                    "id": child.id,
                    "parent_id": child.parent.id if child.parent else None,
                    "reason": child.kill_reason,
                    "decisions": {k: str(v) for k, v in child.decisions.items()
                                  if k not in ("prior_safety_data", "drug_class")},
                })
            continue

        # Execute rollout simulation
        rollout_score = child.rollout(trial_input)
        child.backpropagate(rollout_score)

        if i % 25 == 0:
            all_count = len(collect_all_nodes(root))
            progress = round((i + 1) / iterations * 100)
            sim_logger.log_mcts_progress(i + 1, iterations, all_count, killed_count)
            await emit("mcts_progress", {
                "iteration": i + 1, "total": iterations,
                "progress": progress, "killed": killed_count, "tree_nodes": all_count,
            })
            await emit("status", {
                "message": f"MCTS {i+1}/{iterations} — {all_count} nodes, {killed_count} killed",
                "phase": "mcts_running", "progress": progress,
            })

    all_nodes = collect_all_nodes(root)
    await emit("tree_data", {
        "nodes": [node_to_event(n) for n in all_nodes],
        "total_nodes": len(all_nodes),
        "killed": killed_count,
    })

    await emit("status", {
        "message": f"MCTS complete. {len(all_nodes)} nodes, {killed_count} killed. Selecting best candidate paths...",
        "phase": "selecting",
    })

    candidate_nodes = select_surviving_candidates(all_nodes, top_n=TOP_N_SCORED)
    candidates = []
    
    for node in candidate_nodes:
        # Build path dictionary containing statistics and designs of each phase
        path_nodes = []
        curr = node
        while curr is not None and curr.decisions:
            path_nodes.insert(0, curr)
            curr = curr.parent
            
        candidate_dict = {
            "id": node.id,
            "phase": node.decisions.get("phase"),
            "n_patients": node.decisions.get("n_patients"),
            "dosage_level": node.decisions.get("dosage_level"),
            "duration_weeks": node.decisions.get("duration_weeks"),
            "patient_selection": node.decisions.get("patient_selection"),
            "control_arm": node.decisions.get("control_arm"),
        }
        
        for p_node in path_nodes:
            ph = p_node.decisions.get("phase")
            candidate_dict[f"{ph}_design"] = p_node.decisions
            candidate_dict[f"{ph}_stats"] = p_node.cohort_stats
            
        candidates.append((node, candidate_dict))

    if not candidates:
        sim_logger.error("No valid candidates after MCTS")
        await emit("error", {"message": "No valid candidates survived. Check safety/dosage settings."})
        return

    await emit("status", {
        "message": f"Evaluating and scoring {len(candidates)} candidate paths...",
        "phase": "scoring",
    })

    scored_results = []
    cache_hits = 0

    for idx, (node, branch) in enumerate(candidates):
        branch["id"] = node.id

        cached = get_cached(branch, trial_input)
        if cached:
            cache_hits += 1
            cached["mcts_visits"] = node.visits
            cached["mcts_avg_score"] = round(node.avg_score, 3)
            scored_results.append(cached)
            sim_logger.log_cache_hit(node.id, cached.get("confidence_pct", 0))
            sim_logger.log_evaluator_result(node.id, branch, cached)
            await emit("cache_hit", {
                "id": node.id,
                "message": f"Cache hit for path {idx+1}",
                "confidence_pct": cached.get("confidence_pct"),
            })
            continue

        await emit("status", {
            "message": f"Scoring path {idx+1}/{len(candidates)}: {branch.get('phase')} / {branch.get('n_patients')}pts / {branch.get('dosage_level')} dose",
            "phase": "scoring_branch",
            "progress": round((idx + 1) / len(candidates) * 100),
        })
        await emit("agent_start", {
            "id": node.id,
            "branch": {k: str(v) for k, v in branch.items()
                       if k not in ("phase_1_design", "phase_2_design", "phase_3_design", "phase_1_stats", "phase_2_stats", "phase_3_stats")},
        })

        scored = await score_branch(branch, trial_input, sim_logger=sim_logger)
        scored["mcts_visits"] = node.visits
        scored["mcts_avg_score"] = round(node.avg_score, 3)
        scored_results.append(scored)

        await emit("agent_scored", {
            "id": node.id,
            "cost":        scored.get("cost_score"),
            "recruitment": scored.get("recruitment_score"),
            "safety":      scored.get("safety_score"),
            "regulatory":  scored.get("regulatory_score"),
            "timeline":    scored.get("timeline_score"),
            "negotiated":  scored.get("negotiated_score"),
            "negotiation_outcome": scored.get("negotiation_outcome"),
            "cmo":         scored.get("cmo_score"),
            "final":       scored.get("final_score"),
            "confidence_pct": scored.get("confidence_pct"),
            "n_similar_trials": scored.get("n_similar_trials", 0),
            "has_drug_biology": scored.get("has_drug_biology", False),
        })

    scored_results.sort(key=lambda x: x.get("final_score", 0), reverse=True)
    top_result = scored_results[0] if scored_results else None

    # Final Journey Narration call for the single best surviving path
    if top_result and not top_result.get("from_cache"):
        p1_des = top_result.get("phase_1_design", {})
        p1_st = top_result.get("phase_1_stats", {})
        p2_des = top_result.get("phase_2_design", {})
        p2_st = top_result.get("phase_2_stats", {})
        p3_des = top_result.get("phase_3_design", {})
        p3_st = top_result.get("phase_3_stats", {})

        narrative_prompt = f"""You are a Chief Medical Officer presenting the final recommendation for a completed drug development program.
The drug {trial_input.get('drug_name')} ({trial_input.get('drug_class')}) was simulated for the indication {trial_input.get('target_condition')}.
Here is the journey of the successful trial design:
"""
        if p1_des and p1_st:
            narrative_prompt += f"""- Phase 1 (N={p1_des.get('n_patients')}, {p1_des.get('dosage_level')} dose, {p1_des.get('duration_weeks')}wk, selection: {p1_des.get('patient_selection')}, control: {p1_des.get('control_arm')}):
  Simulated stats: Death rate: {p1_st.get('death_rate', 0.0):.1%}, Severe AE rate: {p1_st.get('severe_AE_rate', 0.0):.1%}, Response rate: {p1_st.get('response_rate', 0.0):.1%}, Dropout rate: {p1_st.get('dropout_rate', 0.0):.1%}
"""
        if p2_des and p2_st:
            narrative_prompt += f"""- Phase 2 (N={p2_des.get('n_patients')}, {p2_des.get('dosage_level')} dose, {p2_des.get('duration_weeks')}wk, selection: {p2_des.get('patient_selection')}, control: {p2_des.get('control_arm')}):
  Simulated stats: Death rate: {p2_st.get('death_rate', 0.0):.1%}, Severe AE rate: {p2_st.get('severe_AE_rate', 0.0):.1%}, Response rate: {p2_st.get('response_rate', 0.0):.1%}, Dropout rate: {p2_st.get('dropout_rate', 0.0):.1%}
"""
        if p3_des and p3_st:
            narrative_prompt += f"""- Phase 3 (N={p3_des.get('n_patients')}, {p3_des.get('dosage_level')} dose, {p3_des.get('duration_weeks')}wk, selection: {p3_des.get('patient_selection')}, control: {p3_des.get('control_arm')}):
  Simulated stats: Death rate: {p3_st.get('death_rate', 0.0):.1%}, Severe AE rate: {p3_st.get('severe_AE_rate', 0.0):.1%}, Response rate: {p3_st.get('response_rate', 0.0):.1%}, Dropout rate: {p3_st.get('dropout_rate', 0.0):.1%}
  Control response rate: {p3_st.get('control_response_rate', 0.0):.1%}, Margin over control: {(p3_st.get('response_rate', 0.0) - p3_st.get('control_response_rate', 0.0)):.1%}
"""

        narrative_prompt += """\nWalk through this journey in plain English for the clinical team, explaining why this sequence of designs succeeded, focusing on safety/efficacy trade-offs and pharmacological rationale. Keep the summary to 3-4 clear, professional sentences."""
        
        try:
            narration = await run_llm_call(narrative_prompt)
            top_result["cmo_reasoning"] = narration
            # Update cache with final narration
            store_cache(top_result, trial_input, top_result)
        except Exception as e:
            top_result["cmo_reasoning"] = f"All phases passed gates cleanly. (CMO final journey narration failed: {str(e)})"

    sim_logger.complete(len(all_nodes), killed_count, len(scored_results), cache_hits, top_result)

    await emit("status", {
        "message": f"Complete. {cache_hits} cache hits, {len(scored_results) - cache_hits} freshly evaluated.",
        "phase": "complete",
    })
    await emit("results", {
        "top": scored_results[:5],
        "total_nodes": len(all_nodes),
        "total_killed": killed_count,
        "total_scored": len(scored_results),
        "cache_hits": cache_hits,
        "iterations": iterations,
        "sim_id": sim_logger.sim_id,
    })