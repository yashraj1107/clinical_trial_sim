"""
MCTS Node and UCB1 Tree
Restructured for patient-level cohort simulation branching between phases:
Root -> Phase 1 designs -> Phase 2 designs -> Phase 3 designs.
Simulations run immediately on node creation, and gates block invalid designs from branching.
"""
import math
import random
import uuid
from engine.constraints import DECISION_SPACE, DECISION_SPACE_BY_PHASE, check_hard_constraints

EXPLORATION_CONSTANT = 1.414

def generate_valid_phase_design(phase: str, parent_decisions: dict, trial_input: dict) -> dict | None:
    """Generate a random design for the given phase that passes hard FDA constraints."""
    dose_options = DECISION_SPACE["dosage_level"]
    parent_dose = parent_decisions.get("dosage_level")
    
    for _ in range(100):
        # Bias: 80% chance to carry forward parent's dose (dose selection stability)
        dose = parent_dose if parent_dose and random.random() < 0.8 else random.choice(dose_options)
        n_patients = random.choice(DECISION_SPACE_BY_PHASE[phase])
        duration = random.choice(DECISION_SPACE["duration_weeks"])
        selection = random.choice(DECISION_SPACE["patient_selection"])
        
        if phase == "phase_1":
            control = random.choice(["none", "placebo"])
        else:
            control = random.choice(DECISION_SPACE["control_arm"])
            
        design = {
            "phase": phase,
            "n_patients": n_patients,
            "dosage_level": dose,
            "duration_weeks": duration,
            "patient_selection": selection,
            "control_arm": control,
            "prior_safety_data": trial_input.get("prior_safety_data"),
            "drug_class": trial_input.get("drug_class"),
        }
        
        passes, _ = check_hard_constraints(design)
        if passes:
            return design
            
    return None

def resolve_borderline_midpoint(phase: str, stats: dict) -> bool:
    """Fast midpoint mathematical heuristic to resolve borderline gates during MCTS search."""
    death_rate = stats.get("death_rate", 0.0)
    severe_ae_rate = stats.get("severe_AE_rate", 0.0)
    response_rate = stats.get("response_rate", 0.0)
    control_rate = stats.get("control_response_rate", 0.0)
    margin = response_rate - control_rate
    control_arm = stats.get("control_arm", "placebo")
    
    if phase == "phase_1":
        return (death_rate <= 0.085) and (severe_ae_rate <= 0.225)
    elif phase == "phase_2":
        return response_rate >= 0.25
    elif phase == "phase_3":
        if control_arm == "none":
            return margin >= 0.275
        return margin >= 0.075
    return False

class SearchMemory:
    """Tracks cohort simulation gate check failures across MCTS iterations to penalize toxic/ineffective doses."""
    def __init__(self):
        self.failures = {}

    def record_failure(self, drug_class: str, dosage_level: str, gate_type: str):
        key = (drug_class, dosage_level, gate_type)
        self.failures[key] = self.failures.get(key, 0) + 1

    def get_failures(self, drug_class: str, dosage_level: str) -> tuple[int, int]:
        safety_key = (drug_class, dosage_level, "safety")
        efficacy_key = (drug_class, dosage_level, "efficacy")
        return self.failures.get(safety_key, 0), self.failures.get(efficacy_key, 0)

def record_node_failure(node, drug_class: str, search_memory: SearchMemory):
    """Categorize and record node gate failures into safety or efficacy in SearchMemory."""
    phase = node.decisions.get("phase")
    dosage = node.decisions.get("dosage_level")
    stats = node.cohort_stats

    death_rate = stats.get("death_rate", 0.0)
    severe_ae_rate = stats.get("severe_AE_rate", 0.0)

    if phase == "phase_1":
        search_memory.record_failure(drug_class, dosage, "safety")
    elif phase == "phase_2":
        if death_rate > 0.08 or severe_ae_rate > 0.20:
            search_memory.record_failure(drug_class, dosage, "safety")
        else:
            search_memory.record_failure(drug_class, dosage, "efficacy")
    elif phase == "phase_3":
        if death_rate > 0.06 or severe_ae_rate > 0.15:
            search_memory.record_failure(drug_class, dosage, "safety")
        else:
            search_memory.record_failure(drug_class, dosage, "efficacy")

class MCTSNode:
    def __init__(self, decisions: dict, parent=None, decision_key=None, decision_value=None):
        self.id = str(uuid.uuid4())[:8]
        self.decisions = decisions  # Design parameters for the current phase
        self.parent = parent
        self.decision_key = decision_key
        self.decision_value = decision_value

        self.visits = 0
        self.total_score = 0.0
        self.children = []
        
        # Simulation results & gate checks
        self.cohort_stats = {}
        self.gate_result = "pass"
        self.gate_reason = ""
        self.is_terminal = False
        self.is_killed = False
        self.kill_reason = None

    @property
    def avg_score(self):
        return self.total_score / self.visits if self.visits > 0 else 0.0

    @property
    def is_leaf(self):
        return self.is_terminal or self.is_killed

    def ucb1(self, parent_visits: int, search_memory: SearchMemory, drug_class: str) -> float:
        if self.is_killed:
            return float("-inf")
        if self.visits == 0:
            return float("inf")
        exploit = self.avg_score
        explore = EXPLORATION_CONSTANT * math.sqrt(math.log(parent_visits) / self.visits)
        
        # Soft selection penalization scaled by cumulative class failure counts (capped at 3 strikes)
        dosage = self.decisions.get("dosage_level")
        if dosage and dosage not in ("placebo", "none"):
            f_s, f_e = search_memory.get_failures(drug_class, dosage)
            f_s = min(3, f_s)
            f_e = min(3, f_e)
            penalty = 0.25 * f_s + 0.15 * f_e
            return exploit + explore - penalty
            
        return exploit + explore

    def best_child_ucb1(self, search_memory: SearchMemory, drug_class: str):
        return max(self.children, key=lambda c: c.ucb1(self.visits, search_memory, drug_class))

    def best_child_score(self):
        scored = [c for c in self.children if c.visits > 0]
        if not scored:
            return None
        return max(scored, key=lambda c: c.avg_score)

    def get_path_decisions(self) -> list[dict]:
        """Traverse up the tree to get the sequence of designs from Phase 1 to current phase."""
        path = []
        curr = self
        while curr is not None and curr.decisions:
            path.insert(0, curr.decisions)
            curr = curr.parent
        return path

    def expand_one(self, trial_input: dict, search_memory: SearchMemory):
        """Expand node by generating a child representing the next phase design."""
        if self.is_terminal or self.is_killed:
            return None

        # Determine phase of child node
        if not self.decisions:
            next_phase = "phase_1"
        else:
            curr_phase = self.decisions.get("phase")
            if curr_phase == "phase_1":
                next_phase = "phase_2"
            elif curr_phase == "phase_2":
                next_phase = "phase_3"
            else:
                return None  # Phase 3 is terminal

        # Control branching factor
        max_children = 15 if next_phase == "phase_1" else 10
        if len(self.children) >= max_children:
            return None

        # Generate a unique valid phase design
        drug_class = trial_input.get("drug_class", "small_molecule")
        for _ in range(50):
            design = generate_valid_phase_design(next_phase, self.decisions, trial_input)
            if not design:
                continue
                
            dup = False
            for c in self.children:
                if (c.decisions.get("dosage_level") == design["dosage_level"] and
                    c.decisions.get("n_patients") == design["n_patients"] and
                    c.decisions.get("duration_weeks") == design["duration_weeks"] and
                    c.decisions.get("patient_selection") == design["patient_selection"] and
                    c.decisions.get("control_arm") == design["control_arm"]):
                    dup = True
                    break
            if not dup:
                break
        else:
            return None

        # Create child
        child = MCTSNode(
            decisions=design,
            parent=self,
            decision_key="phase",
            decision_value=next_phase
        )

        # Simulate pharmacology immediately
        from knowledge.retrieval import retrieve_drug_biology
        from engine.patient_cohort import generate_patient_cohort, aggregate_cohort
        from engine.phase_gate import check_phase_gate, simulate_control_arm_rate
        
        drug_bio = retrieve_drug_biology(
            trial_input.get("drug_name", ""),
            trial_input.get("drug_class", ""),
            trial_input.get("target_condition", "")
        )

        patients = generate_patient_cohort(
            n_patients=design["n_patients"],
            drug_biology=drug_bio,
            dosage_level=design["dosage_level"],
            duration_weeks=design["duration_weeks"],
            patient_selection=design["patient_selection"]
        )
        stats = aggregate_cohort(patients)
        stats["control_arm"] = design["control_arm"]

        if next_phase == "phase_3":
            stats["control_response_rate"] = simulate_control_arm_rate(
                n_patients=design["n_patients"],
                control_arm=design["control_arm"],
                duration_weeks=design["duration_weeks"],
                patient_selection=design["patient_selection"]
            )

        child.cohort_stats = stats
        res, reason = check_phase_gate(next_phase, stats)
        child.gate_result = res
        child.gate_reason = reason

        # Setup child state based on gate check outcome
        if res == "fail":
            child.is_killed = True
            child.kill_reason = reason
            child.is_terminal = True
            record_node_failure(child, drug_class, search_memory)
        elif res == "borderline":
            passed = resolve_borderline_midpoint(next_phase, stats)
            if not passed:
                child.is_killed = True
                child.kill_reason = f"Killed by borderline gate midpoint heuristic: {reason}"
                child.is_terminal = True
                record_node_failure(child, drug_class, search_memory)
            else:
                child.is_terminal = (next_phase == "phase_3")
        else:
            child.is_terminal = (next_phase == "phase_3")

        self.children.append(child)
        return child

    def rollout(self, trial_input: dict) -> float:
        """Simulate subsequent phases to Phase 3 using random choice and fast math gates."""
        if self.is_killed:
            return 0.0

        if self.is_terminal:
            if self.decisions.get("phase") == "phase_3":
                margin = self.cohort_stats.get("response_rate", 0.0) - self.cohort_stats.get("control_response_rate", 0.0)
                return max(0.0, min(1.0, margin))
            return 0.0

        from knowledge.retrieval import retrieve_drug_biology
        from engine.patient_cohort import generate_patient_cohort, aggregate_cohort
        from engine.phase_gate import check_phase_gate, simulate_control_arm_rate

        drug_bio = retrieve_drug_biology(
            trial_input.get("drug_name", ""),
            trial_input.get("drug_class", ""),
            trial_input.get("target_condition", "")
        )

        curr_phase = self.decisions.get("phase")
        curr_decisions = dict(self.decisions)
        curr_stats = {}

        while curr_phase != "phase_3":
            next_p = "phase_2" if curr_phase == "phase_1" else "phase_3"
            design = generate_valid_phase_design(next_p, curr_decisions, trial_input)
            if not design:
                return 0.0

            patients = generate_patient_cohort(
                n_patients=design["n_patients"],
                drug_biology=drug_bio,
                dosage_level=design["dosage_level"],
                duration_weeks=design["duration_weeks"],
                patient_selection=design["patient_selection"]
            )
            stats = aggregate_cohort(patients)
            stats["control_arm"] = design["control_arm"]

            if next_p == "phase_3":
                stats["control_response_rate"] = simulate_control_arm_rate(
                    n_patients=design["n_patients"],
                    control_arm=design["control_arm"],
                    duration_weeks=design["duration_weeks"],
                    patient_selection=design["patient_selection"]
                )

            res, _ = check_phase_gate(next_p, stats)
            if res == "fail":
                return 0.0
            elif res == "borderline":
                passed = resolve_borderline_midpoint(next_p, stats)
                if not passed:
                    return 0.0

            curr_phase = next_p
            curr_decisions = design
            curr_stats = stats

        margin = curr_stats.get("response_rate", 0.0) - curr_stats.get("control_response_rate", 0.0)
        return max(0.0, min(1.0, margin))

    def backpropagate(self, score: float):
        node = self
        while node is not None:
            node.visits += 1
            node.total_score += score
            node = node.parent
