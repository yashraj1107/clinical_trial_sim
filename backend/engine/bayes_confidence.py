"""
Bayesian Confidence Engine
Calculates trial outcome uncertainty and confidence based on cohort simulation variance
(running repetitions to capture sampling noise) and similarity-weighted historical trials.
"""
import math
import random
from engine.patient_cohort import generate_patient_cohort, aggregate_cohort
from knowledge.retrieval import retrieve_drug_biology

def beta_mean(alpha: float, beta: float) -> float:
    return alpha / (alpha + beta)

def beta_variance(alpha: float, beta: float) -> float:
    return (alpha * beta) / ((alpha + beta) ** 2 * (alpha + beta + 1))

def beta_credible_interval(alpha: float, beta: float, coverage: float = 0.90) -> tuple[float, float]:
    """Approximate Beta credible interval using normal approximation."""
    mean = beta_mean(alpha, beta)
    std = math.sqrt(beta_variance(alpha, beta))
    z = 1.645  # 90% interval
    lo = max(0.0, mean - z * std)
    hi = min(1.0, mean + z * std)
    return round(lo, 3), round(hi, 3)

def _std(values: list[float]) -> float:
    if len(values) < 2:
        return 0.0
    mean = sum(values) / len(values)
    return math.sqrt(sum((v - mean) ** 2 for v in values) / len(values))

def compute_bayesian_confidence(
    final_score: float,
    design: dict,
    trial_input: dict,
    similar_trials: list,
) -> dict:
    """
    Compute Bayesian confidence based on cohort simulation variance across repetitions.
    """
    # 1. Retrieve drug biology
    drug_bio = retrieve_drug_biology(
        trial_input.get("drug_name", ""),
        trial_input.get("drug_class", ""),
        trial_input.get("target_condition", "")
    )

    # 2. Run cohort simulation 20 times to measure outcome variance
    response_rates = []
    death_rates = []
    
    n_patients = design.get("n_patients", 300)
    dosage = design.get("dosage_level", "medium")
    duration = design.get("duration_weeks", 52)
    selection = design.get("patient_selection", "targeted")

    for _ in range(20):
        patients = generate_patient_cohort(
            n_patients=n_patients,
            drug_biology=drug_bio,
            dosage_level=dosage,
            duration_weeks=duration,
            patient_selection=selection
        )
        stats = aggregate_cohort(patients)
        response_rates.append(stats["response_rate"])
        death_rates.append(stats["death_rate"])

    # Compute variance / standard deviation
    mean_resp = sum(response_rates) / len(response_rates)
    var_resp = max(0.0001, sum((r - mean_resp) ** 2 for r in response_rates) / len(response_rates))
    std_resp = math.sqrt(var_resp)
    std_death = _std(death_rates)

    # 3. Method of moments fit for Beta posterior
    # mean = alpha / (alpha + beta)
    # var = (alpha * beta) / ((alpha + beta)^2 * (alpha + beta + 1))
    term = (mean_resp * (1.0 - mean_resp) / var_resp) - 1.0
    if term > 0:
        posterior_alpha = max(1.1, mean_resp * term)
        posterior_beta = max(1.1, (1.0 - mean_resp) * term)
    else:
        posterior_alpha = 2.0
        posterior_beta = 2.0

    ci_lo, ci_hi = beta_credible_interval(posterior_alpha, posterior_beta)
    ci_width = ci_hi - ci_lo

    # 4. Evidence weight from similar historical trials
    n_effective = 0.0
    outcome_weights = {"success": 1.0, "ongoing": 0.5, "terminated": 0.2, None: 0.3}

    for trial in similar_trials:
        sim = min(1.0, trial.get("similarity_score", 0.5))
        outcome = trial.get("outcome")
        weight = sim * outcome_weights.get(outcome, 0.3)
        n_effective += weight

    if n_effective < 0.5:
        evidence_weight = "none"
        evidence_confidence = 0.30
    elif n_effective < 1.5:
        evidence_weight = "weak"
        evidence_confidence = 0.50
    elif n_effective < 3.0:
        evidence_weight = "moderate"
        evidence_confidence = 0.72
    else:
        evidence_weight = "strong"
        evidence_confidence = 0.90

    # 5. Cohort simulation variance components
    mc_confidence = max(0.2, min(1.0, 1.0 - std_resp / 0.20))
    safety_confidence = max(0.2, min(1.0, 1.0 - std_death / 0.10))

    # 6. Combined confidence percentage
    raw_confidence = (
        evidence_confidence * 0.40 +
        mc_confidence       * 0.40 +
        safety_confidence   * 0.20
    )
    
    # Extreme score boost (closer to 1.0 or 0.1 yields more certainty)
    score_extremity = abs(final_score - 0.5) * 2
    raw_confidence = min(1.0, raw_confidence + score_extremity * 0.10)
    confidence_pct = round(raw_confidence * 100, 1)

    # Explanation text
    explanation_parts = [
        f"Historical evidence weight is {evidence_weight} ({n_effective:.1f} effective trials)."
    ]
    if std_resp < 0.05:
        explanation_parts.append(f"Cohort efficacy simulation is highly stable (σ={std_resp:.3f}).")
    elif std_resp < 0.12:
        explanation_parts.append(f"Cohort efficacy simulation shows low variance (σ={std_resp:.3f}).")
    else:
        explanation_parts.append(f"Cohort efficacy simulation shows high sampling variance (σ={std_resp:.3f}).")

    if std_death > 0.05:
        explanation_parts.append(f"Cohort safety/death rate shows high variability (σ={std_death:.3f}).")
    else:
        explanation_parts.append(f"Cohort safety outcomes are stable (σ={std_death:.3f}).")

    explanation_parts.append(f"90% credible interval on response rate: [{ci_lo:.2f}, {ci_hi:.2f}].")

    return {
        "confidence_pct": confidence_pct,
        "credible_interval": [ci_lo, ci_hi],
        "credible_interval_width": round(ci_width, 3),
        "posterior_alpha": round(posterior_alpha, 2),
        "posterior_beta": round(posterior_beta, 2),
        "posterior_mean": round(mean_resp, 3),
        "evidence_weight": evidence_weight,
        "n_effective_trials": round(n_effective, 2),
        "breakdown": {
            "evidence_confidence":  round(evidence_confidence * 100, 1),
            "mc_confidence":        round(mc_confidence * 100, 1),
            "safety_confidence":    round(safety_confidence * 100, 1),
            "response_std":         round(std_resp, 3),
            "death_std":            round(std_death, 3),
        },
        "explanation": " ".join(explanation_parts)
    }
