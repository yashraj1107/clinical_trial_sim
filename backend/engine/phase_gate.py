"""
Phase Gate Check Module
Implements deterministic pass/fail safety and efficacy criteria for each clinical phase,
along with Phase 3 control arm simulation.
"""
from engine.patient_cohort import generate_patient_cohort, aggregate_cohort

def check_phase_gate(phase: str, cohort_stats: dict) -> tuple[str, str]:
    """
    Check simulated cohort statistics against phase gates.
    Returns (result, reason) where result is "pass" / "fail" / "borderline".
    """
    death_rate = cohort_stats.get("death_rate", 0.0)
    severe_ae_rate = cohort_stats.get("severe_AE_rate", 0.0)
    response_rate = cohort_stats.get("response_rate", 0.0)

    if phase == "phase_1":
        if death_rate > 0.10:
            return "fail", f"Death rate {death_rate:.1%} exceeds 10% Phase 1 safety threshold"
        if severe_ae_rate > 0.25:
            return "fail", f"Severe AE rate {severe_ae_rate:.1%} exceeds 25% Phase 1 safety threshold"
        if death_rate > 0.07 or severe_ae_rate > 0.20:
            return "borderline", f"Death rate {death_rate:.1%} / severe AE rate {severe_ae_rate:.1%} near safety threshold — needs judgment"
        return "pass", f"Death rate {death_rate:.1%}, severe AE rate {severe_ae_rate:.1%} — within safety bounds"

    elif phase == "phase_2":
        if response_rate < 0.20:
            return "fail", f"Response rate {response_rate:.1%} below 20% — no efficacy signal"
        if death_rate > 0.08 or severe_ae_rate > 0.20:
            return "fail", f"Phase 2 safety concern: death rate {death_rate:.1%}, severe AE {severe_ae_rate:.1%}"
        if response_rate < 0.30:
            return "borderline", f"Response rate {response_rate:.1%} is marginal (< 30%) — needs judgment"
        return "pass", f"Response rate {response_rate:.1%} — efficacy signal present"

    elif phase == "phase_3":
        control_response_rate = cohort_stats.get("control_response_rate", 0.0)
        margin = response_rate - control_response_rate
        control_arm = cohort_stats.get("control_arm", "placebo")
        
        # Safety is always checked first
        if death_rate > 0.06 or severe_ae_rate > 0.15:
            return "fail", f"Phase 3 safety concern: death rate {death_rate:.1%}, severe AE {severe_ae_rate:.1%}"
            
        if control_arm == "none":
            # No control comparator: expect higher direct response rate
            if margin < 0.20:
                return "fail", f"Direct response rate ({response_rate:.1%}) below 20% without control comparator"
            if margin < 0.35:
                return "borderline", f"Direct response rate ({response_rate:.1%}) is marginal (< 35%) without control comparator — needs judgment"
            return "pass", f"Direct response rate ({response_rate:.1%}) is strong with acceptable safety (no comparator)"
            
        if margin < 0.05:
            return "fail", f"Treatment arm ({response_rate:.1%}) did not beat control ({control_response_rate:.1%}) by required 5% margin"
        if margin < 0.10:
            return "borderline", f"Margin over control ({margin:.1%}) is positive but modest (< 10%) — needs judgment"
        return "pass", f"Beat control by {margin:.1%} margin with acceptable safety"

    return "fail", f"Unknown phase: {phase}"

def simulate_control_arm_rate(
    n_patients: int,
    control_arm: str,
    duration_weeks: int,
    patient_selection: str
) -> float:
    """
    Simulate a control arm cohort and return its response rate.
    """
    if control_arm == "none":
        return 0.0
        
    if control_arm == "placebo":
        placebo_bio = {"target_pathway": "placebo_pathway", "known_toxicities": []}
        patients = generate_patient_cohort(
            n_patients=n_patients,
            drug_biology=placebo_bio,
            dosage_level="placebo", # dose_numeric = 0.0
            duration_weeks=duration_weeks,
            patient_selection=patient_selection
        )
    elif control_arm == "active_comparator":
        active_bio = {"target_pathway": "active_comparator_pathway", "known_toxicities": []}
        patients = generate_patient_cohort(
            n_patients=n_patients,
            drug_biology=active_bio,
            dosage_level="medium", # dose_numeric = 2.0
            duration_weeks=duration_weeks,
            patient_selection=patient_selection
        )
    else:
        return 0.0
        
    stats = aggregate_cohort(patients)
    return stats["response_rate"]
