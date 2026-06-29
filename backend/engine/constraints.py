"""
Hard constraints — FDA rules encoded as pure logic.
Decision space restructured so Phase 3 gets valid patient counts.
"""

def check_hard_constraints(branch: dict) -> tuple[bool, str]:
    phase = branch.get("phase")
    n_patients = branch.get("n_patients")
    dosage_level = branch.get("dosage_level")
    prior_safety = branch.get("prior_safety_data")
    duration_weeks = branch.get("duration_weeks")
    drug_class = branch.get("drug_class")

    if phase == "phase_1" and n_patients and n_patients > 80:
        return False, "Phase 1 cannot exceed 80 patients — FDA dose escalation rules"

    if phase == "phase_3" and n_patients and n_patients < 300:
        return False, "Phase 3 requires minimum 300 patients for statistical power"

    if phase == "phase_2" and n_patients and n_patients < 50:
        return False, "Phase 2 requires minimum 50 patients"

    if dosage_level == "high" and prior_safety == "limited":
        return False, "High dosage forbidden without prior safety data — FDA ethics rule"

    if drug_class == "gene_therapy" and phase == "phase_3":
        return False, "Gene therapy must complete Phase 1 and 2 before Phase 3"

    if duration_weeks and phase:
        min_durations = {"phase_1": 12, "phase_2": 24, "phase_3": 52}
        if duration_weeks < min_durations.get(phase, 0):
            return False, f"{phase} requires minimum {min_durations[phase]} weeks — FDA guideline"

    return True, "ok"


# Phase-aware patient counts — each phase gets its valid range
DECISION_SPACE_BY_PHASE = {
    "phase_1": [20, 30, 45, 60],
    "phase_2": [60, 100, 150, 200],
    "phase_3": [300, 400, 500],
}

# Flat decision space used by MCTS — n_patients is now phase-conditional
# We use a wider set and let constraints kill invalid combos
DECISION_SPACE = {
    "phase":             ["phase_1", "phase_2", "phase_3"],
    "n_patients":        [20, 30, 60, 100, 150, 200, 300, 400, 500],
    "dosage_level":      ["low", "medium", "high"],
    "duration_weeks":    [12, 24, 36, 52, 78, 104],
    "patient_selection": ["broad", "targeted", "ultra_targeted"],
    "control_arm":       ["placebo", "active_comparator", "none"],
}