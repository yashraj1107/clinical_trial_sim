"""
Patient Cohort Simulation Module
Implements virtual patient cohort generation, time-resolved exposure pharmacodynamics (Emax/Hill model),
toxicity thresholds, AE/death mapping, cumulative weekly dropout, and stats aggregation.
"""
import random

PATHWAY_BIOLOGY = {
    "PD-1/PD-L1 checkpoint pathway": {"Emax": 0.75, "ED50": 1.2},
    "EGFR signaling pathway": {"Emax": 0.70, "ED50": 1.8},
    "NMDA glutamate receptor pathway": {"Emax": 0.65, "ED50": 1.0},
    "SMN2 splicing modifier": {"Emax": 0.80, "ED50": 1.4},
    "active_comparator_pathway": {"Emax": 0.40, "ED50": 1.5},
    "placebo_pathway": {"Emax": 0.0, "ED50": 1.5},
}

def fraction_of_steady_state(t_weeks: float, half_life_weeks: float) -> float:
    """Calculate the fraction of steady state reached at time t_weeks."""
    if half_life_weeks <= 0:
        return 1.0  # no PK data, assume instant full exposure
    return 1.0 - 0.5 ** (t_weeks / half_life_weeks)

def get_toxicity_parameters(drug_biology: dict | None) -> tuple[float, float]:
    """Determine patient toxicity threshold priors based on drug safety profile."""
    mean = 2.5
    std = 0.5
    if not drug_biology:
        return mean, std
    
    if drug_biology.get("black_box_warning") == 1:
        mean *= 0.80
        std = 0.25
        
    known_toxicities = drug_biology.get("known_toxicities") or []
    severity_keywords = ["fatal", "death", "black box", "severe", "cytokine", "cardiotoxicity", "hepatotoxicity"]
    has_severe_toxicity = False
    for tox in known_toxicities:
        if any(kw in tox.lower() for kw in severity_keywords):
            has_severe_toxicity = True
            break
            
    if has_severe_toxicity:
        mean *= 0.85
        std = min(std, 0.3)
        
    return mean, std

def generate_patient_cohort(
    n_patients: int,
    drug_biology: dict | None,
    dosage_level: str,
    duration_weeks: int,
    patient_selection: str
) -> list[dict]:
    """
    Simulate a cohort of virtual patients and compute their pharmacology outcomes,
    resolved by duration relative to drug half-life.
    """
    # Base efficacy parameters based on target pathway
    pathway = drug_biology.get("target_pathway", "") if drug_biology else ""
    bio_config = None
    if pathway:
        for k, v in PATHWAY_BIOLOGY.items():
            if k.lower() in pathway.lower() or pathway.lower() in k.lower():
                bio_config = v
                break
    if not bio_config:
        bio_config = {"Emax": 0.60, "ED50": 1.5}
        
    emax = bio_config["Emax"]
    ed50 = bio_config["ED50"]
    
    # Biomarker-guided selection boost or dilution penalty
    has_biomarker = bool(drug_biology.get("biomarker")) if drug_biology else False
    if has_biomarker:
        if patient_selection == "ultra_targeted":
            emax *= 1.25
        elif patient_selection == "broad":
            emax *= 0.85
            
    toxicity_mean, toxicity_std = get_toxicity_parameters(drug_biology)
    
    # Dosage level numeric mapping
    dose_map = {"placebo": 0.0, "none": 0.0, "low": 1.0, "medium": 2.0, "high": 3.0}
    dose_numeric = dose_map.get(dosage_level, 2.0)
    
    # pk_half_life_hours conversion to weeks
    pk_half_life_hours = drug_biology.get("pk_half_life_hours") if drug_biology else None
    if pk_half_life_hours is None:
        half_life_weeks = 1.0
    else:
        half_life_weeks = pk_half_life_hours / 168.0

    # Evaluate steady state fraction at 80% duration timepoint
    ss_fraction = fraction_of_steady_state(duration_weeks * 0.8, half_life_weeks)
    
    patients = []
    for _ in range(n_patients):
        sensitivity = random.lognormvariate(0, 0.3)
        baseline_severity = random.betavariate(2, 2)
        toxicity_threshold = max(0.1, random.normalvariate(toxicity_mean, toxicity_std))
        
        # Exposure resolved by duration relative to half-life
        exposure = dose_numeric * sensitivity * ss_fraction
        
        # 1. Efficacy (Emax / Hill equation)
        raw_effect = emax * exposure / (ed50 + exposure) if (ed50 + exposure) > 0 else 0.0
        # Sickness penalty
        response_prob = raw_effect * (1.0 - baseline_severity * 0.3)
        response_prob = max(0.0, min(1.0, response_prob))
        responds = random.random() < response_prob
        
        # 2. Toxicity
        if exposure > toxicity_threshold * 1.5:
            outcome = "death"
        elif exposure > toxicity_threshold * 1.1:
            outcome = "severe_AE"
        elif exposure > toxicity_threshold:
            outcome = "mild_AE"
        else:
            outcome = "none"
            
        # 3. Attrition / Dropout (only applies to patients who survive)
        drops_out = False
        if outcome != "death":
            base_dropout_rate = 0.10
            ae_multiplier = 2.0 if outcome == "severe_AE" else 1.0
            # Weekly hazard rate conversion
            weekly_hazard = base_dropout_rate * ae_multiplier / 52.0
            # Cumulative dropout probability across the duration
            dropout_prob = min(0.95, 1.0 - (1.0 - weekly_hazard) ** duration_weeks)
            drops_out = random.random() < dropout_prob
            
        patients.append({
            "sensitivity": sensitivity,
            "baseline_severity": baseline_severity,
            "toxicity_threshold": toxicity_threshold,
            "exposure": exposure,
            "outcome": outcome,
            "responds": responds,
            "drops_out": drops_out
        })
        
    return patients

def aggregate_cohort(patients: list[dict]) -> dict:
    """Aggregate individual patient outcomes into cohort-level metrics."""
    N = len(patients)
    if N == 0:
        return {
            "death_rate": 0.0,
            "severe_AE_rate": 0.0,
            "response_rate": 0.0,
            "dropout_rate": 0.0
        }
        
    deaths = sum(1 for p in patients if p["outcome"] == "death")
    severe_aes = sum(1 for p in patients if p["outcome"] == "severe_AE")
    dropouts = sum(1 for p in patients if p["drops_out"])
    
    # Response rate only calculated among patients who completed the trial (did not die and did not drop out)
    completers = [p for p in patients if p["outcome"] != "death" and not p["drops_out"]]
    responders = sum(1 for p in completers if p["responds"])
    
    return {
        "death_rate": round(deaths / N, 4),
        "severe_AE_rate": round(severe_aes / N, 4),
        "response_rate": round(responders / len(completers) if completers else 0.0, 4),
        "dropout_rate": round(dropouts / N, 4)
    }
