"""
Monte Carlo Simulation Engine
Runs N stochastic virtual trials for each design.
Each simulation samples from probability distributions fitted to historical data.
Output: empirical success distribution, not a single heuristic score.
"""
import random
import math
import json
from dataclasses import dataclass, field
from typing import Optional


# ── Distribution helpers ──────────────────────────────────────────────────────

def beta_sample(alpha: float, beta: float) -> float:
    """Sample from Beta(alpha, beta) using the Johnk method."""
    if alpha <= 0 or beta <= 0:
        return 0.5
    try:
        return random.betavariate(alpha, beta)
    except Exception:
        return alpha / (alpha + beta)


def fit_beta(mean: float, variance: float) -> tuple[float, float]:
    """Fit Beta distribution parameters from mean and variance."""
    mean = max(0.01, min(0.99, mean))
    variance = max(1e-6, min(mean * (1 - mean) - 1e-6, variance))
    common = mean * (1 - mean) / variance - 1
    alpha = mean * common
    beta = (1 - mean) * common
    return max(0.1, alpha), max(0.1, beta)


def clamp(val: float, lo: float = 0.0, hi: float = 1.0) -> float:
    return max(lo, min(hi, val))


# ── Prior distributions by drug class / phase ─────────────────────────────────

# (mean, std) for each variable by drug_class
DRUG_CLASS_PRIORS = {
    "small_molecule": {
        "phase_1_success": (0.65, 0.15),
        "phase_2_success": (0.45, 0.18),
        "phase_3_success": (0.62, 0.15),
        "adverse_event_rate": (0.25, 0.10),
        "severe_ae_rate": (0.08, 0.04),
        "dropout_rate": (0.14, 0.06),
        "recruitment_efficiency": (0.72, 0.12),
    },
    "biologic": {
        "phase_1_success": (0.70, 0.14),
        "phase_2_success": (0.48, 0.17),
        "phase_3_success": (0.65, 0.14),
        "adverse_event_rate": (0.35, 0.12),  # immune-related AEs
        "severe_ae_rate": (0.12, 0.05),
        "dropout_rate": (0.16, 0.07),
        "recruitment_efficiency": (0.68, 0.13),
    },
    "gene_therapy": {
        "phase_1_success": (0.58, 0.18),
        "phase_2_success": (0.38, 0.20),
        "phase_3_success": (0.52, 0.18),
        "adverse_event_rate": (0.42, 0.15),
        "severe_ae_rate": (0.18, 0.08),
        "dropout_rate": (0.20, 0.09),
        "recruitment_efficiency": (0.55, 0.15),
    },
}

# Patient selection screening failure rates
SELECTION_SCREEN_FAIL = {
    "broad": (0.22, 0.08),
    "targeted": (0.42, 0.12),
    "ultra_targeted": (0.68, 0.14),
}

# Phase duration multiplier (actual vs planned)
DURATION_OVERRUN = {
    "phase_1": (1.10, 0.10),
    "phase_2": (1.15, 0.12),
    "phase_3": (1.20, 0.15),
}


@dataclass
class SimulationResult:
    n_simulations: int
    mean_success_rate: float
    std_success_rate: float
    p10: float          # 10th percentile
    p25: float          # 25th percentile
    p50: float          # median
    p75: float          # 75th percentile
    p90: float          # 90th percentile
    best_case: float
    worst_case: float
    primary_failure_mode: str
    failure_breakdown: dict
    mean_actual_duration_weeks: float
    mean_actual_n_patients: float
    mean_cost_overrun_pct: float
    recruitment_success_rate: float  # % of sims that hit enrollment target

    def to_dict(self) -> dict:
        return {
            "n_simulations": self.n_simulations,
            "mean_success_rate": round(self.mean_success_rate, 3),
            "std_success_rate": round(self.std_success_rate, 3),
            "p10": round(self.p10, 3),
            "p25": round(self.p25, 3),
            "p50": round(self.p50, 3),
            "p75": round(self.p75, 3),
            "p90": round(self.p90, 3),
            "best_case": round(self.best_case, 3),
            "worst_case": round(self.worst_case, 3),
            "primary_failure_mode": self.primary_failure_mode,
            "failure_breakdown": {k: round(v, 3) for k, v in self.failure_breakdown.items()},
            "mean_actual_duration_weeks": round(self.mean_actual_duration_weeks, 1),
            "mean_actual_n_patients": round(self.mean_actual_n_patients, 1),
            "mean_cost_overrun_pct": round(self.mean_cost_overrun_pct, 1),
            "recruitment_success_rate": round(self.recruitment_success_rate, 3),
        }


def run_single_trial(
    branch: dict,
    trial_input: dict,
    priors: dict,
    similar_trials: list,
) -> tuple[float, str, int, float, float]:
    """
    Run one stochastic virtual trial. Returns (success_score 0-1, failure_mode, actual_enrolled, actual_duration, cost_overrun_pct).
    success_score = probability this trial achieves its primary endpoint.
    """
    phase = branch.get("phase", "phase_2")
    n_patients_planned = branch.get("n_patients", 100)
    duration_planned = branch.get("duration_weeks", 52)
    dosage = branch.get("dosage_level", "medium")
    selection = branch.get("patient_selection", "targeted")
    control_arm = branch.get("control_arm", "placebo")
    drug_class = trial_input.get("drug_class", "small_molecule")
    prior_safety = trial_input.get("prior_safety_data", "moderate")
    budget = trial_input.get("budget_millions", 50)
    sponsor_type = trial_input.get("sponsor_type", "biotech")

    # ── 1. Recruitment simulation ──
    screen_fail_mean, screen_fail_std = SELECTION_SCREEN_FAIL.get(selection, (0.42, 0.12))
    screen_fail_alpha, screen_fail_beta = fit_beta(screen_fail_mean, screen_fail_std**2)
    screen_fail_rate = beta_sample(screen_fail_alpha, screen_fail_beta)

    recruit_eff_mean, recruit_eff_std = priors.get("recruitment_efficiency", (0.70, 0.12))

    # Adjust for historical similar trial data
    if similar_trials:
        hist_dropout = [t["dropout_rate"] for t in similar_trials if t.get("dropout_rate")]
        if hist_dropout:
            recruit_eff_mean = clamp(1 - sum(hist_dropout) / len(hist_dropout) * 1.2, 0.3, 0.95)

    # Sponsor-based recruitment boost
    if sponsor_type == "big_pharma":
        recruit_eff_mean = clamp(recruit_eff_mean + 0.08, 0.3, 0.95)
    elif sponsor_type == "academic":
        recruit_eff_mean = clamp(recruit_eff_mean - 0.08, 0.3, 0.95)

    recruit_alpha, recruit_beta = fit_beta(recruit_eff_mean, recruit_eff_std**2)
    recruit_efficiency = beta_sample(recruit_alpha, recruit_beta)

    # Actual patients enrolled
    actual_enrolled = int(n_patients_planned * recruit_efficiency)

    # Defaults for early failure
    actual_duration = duration_planned
    cost_overrun_pct = 0.0

    # Flat base_cpp definition
    base_cpp = {"phase_1": 0.08, "phase_2": 0.15, "phase_3": 0.22}.get(phase, 0.15)

    if actual_enrolled < n_patients_planned * 0.5:
        actual_duration = duration_planned * 0.5  # early termination
        class_mult = {"small_molecule": 1.0, "biologic": 1.4, "gene_therapy": 2.2}.get(drug_class, 1.0)
        estimated_cost = actual_enrolled * base_cpp * class_mult * (actual_duration / 52)
        cost_overrun_pct = max(0, (estimated_cost - budget) / budget * 100)
        return 0.15, "recruitment_failure", actual_enrolled, actual_duration, cost_overrun_pct

    # Smooth recruitment penalty: 0 at 0.8+, up to 0.15 at 0.5
    ratio = actual_enrolled / n_patients_planned
    if ratio < 0.8:
        recruitment_penalty = (0.8 - ratio) * 0.5
    else:
        recruitment_penalty = 0.0

    # ── 2. Dropout simulation ──
    dropout_mean, dropout_std = priors.get("dropout_rate", (0.15, 0.06))
    if similar_trials:
        hist_dropouts = [t["dropout_rate"] for t in similar_trials if t.get("dropout_rate")]
        if hist_dropouts:
            dropout_mean = clamp(sum(hist_dropouts) / len(hist_dropouts), 0.05, 0.40)

    # Sponsor-based dropout adjustment
    if sponsor_type == "big_pharma":
        dropout_mean = clamp(dropout_mean - 0.03, 0.05, 0.40)
    elif sponsor_type == "academic":
        dropout_mean = clamp(dropout_mean + 0.04, 0.05, 0.40)

    dropout_alpha, dropout_beta = fit_beta(dropout_mean, dropout_std**2)
    dropout_rate = beta_sample(dropout_alpha, dropout_beta)
    completers = int(actual_enrolled * (1 - dropout_rate))

    if completers < n_patients_planned * 0.5:
        actual_duration = duration_planned * 0.6  # early termination
        class_mult = {"small_molecule": 1.0, "biologic": 1.4, "gene_therapy": 2.2}.get(drug_class, 1.0)
        estimated_cost = actual_enrolled * base_cpp * class_mult * (actual_duration / 52)
        cost_overrun_pct = max(0, (estimated_cost - budget) / budget * 100)
        return 0.10, "dropout_failure", actual_enrolled, actual_duration, cost_overrun_pct

    # ── 3. Safety / adverse event simulation ──
    ae_mean, ae_std = priors.get("adverse_event_rate", (0.30, 0.10))
    severe_ae_mean, severe_ae_std = priors.get("severe_ae_rate", (0.10, 0.05))

    # Dosage effect on AEs
    dose_ae_mult = {"low": 0.7, "medium": 1.0, "high": 1.5}.get(dosage, 1.0)
    safety_mult = {"strong": 0.8, "moderate": 1.0, "limited": 1.3}.get(prior_safety, 1.0)

    ae_alpha, ae_beta = fit_beta(clamp(ae_mean * dose_ae_mult * safety_mult), ae_std**2)
    severe_ae_rate = beta_sample(*fit_beta(clamp(severe_ae_mean * dose_ae_mult * safety_mult), severe_ae_std**2))

    if severe_ae_rate > 0.45:
        actual_duration = duration_planned * 0.7  # safety hold
        class_mult = {"small_molecule": 1.0, "biologic": 1.4, "gene_therapy": 2.2}.get(drug_class, 1.0)
        estimated_cost = actual_enrolled * base_cpp * class_mult * (actual_duration / 52)
        cost_overrun_pct = max(0, (estimated_cost - budget) / budget * 100)
        return 0.05, "safety_hold", actual_enrolled, actual_duration, cost_overrun_pct

    if severe_ae_rate > 0.30:
        safety_penalty = 0.25
    elif severe_ae_rate > 0.20:
        safety_penalty = 0.10
    else:
        safety_penalty = 0.0

    # ── 4. Duration overrun simulation ──
    overrun_mean, overrun_std = DURATION_OVERRUN.get(phase, (1.25, 0.18))
    # Sponsor-based duration overrun adjustment
    if sponsor_type == "big_pharma":
        overrun_mean = clamp(overrun_mean - 0.05, 1.01, 2.0)
    elif sponsor_type == "academic":
        overrun_mean = clamp(overrun_mean + 0.08, 1.01, 2.0)

    overrun_alpha, overrun_beta = fit_beta(clamp(overrun_mean - 1.0, 0.01, 0.99), overrun_std**2)
    actual_overrun = 1.0 + beta_sample(overrun_alpha, overrun_beta)
    actual_duration = duration_planned * actual_overrun

    # ── 5. Endpoint achievement probability ──
    phase_success_key = f"{phase}_success"
    ep_mean, ep_std = priors.get(phase_success_key, (0.50, 0.18))

    # Adjust based on historical similar trial success rates
    if similar_trials:
        hist_success = [t["success_rate"] for t in similar_trials if t.get("success_rate") is not None]
        if hist_success:
            ep_mean = clamp(ep_mean * 0.4 + (sum(hist_success) / len(hist_success)) * 0.6)

    # Biomarker selection boosts/penalties
    if selection == "targeted":
        ep_mean = clamp(ep_mean * 1.15)
    elif selection == "ultra_targeted":
        ep_mean = clamp(ep_mean * 1.30)
    elif selection == "broad":
        ep_mean = clamp(ep_mean * 0.85)

    # Adjustments
    if control_arm == "none":
        ep_mean = clamp(ep_mean * 0.75)  # harder to get FDA acceptance
    if dosage == "low":
        ep_mean = clamp(ep_mean * 0.88)  # subtherapeutic risk
    if dosage == "high" and prior_safety == "limited":
        ep_mean = clamp(ep_mean * 0.72)

    # Gentler power ratio penalty only below 0.65
    power_ratio = completers / n_patients_planned
    if power_ratio < 0.65:
        ep_mean = clamp(ep_mean * (0.8 + (power_ratio - 0.5) * 0.67))

    # Ensure ep_mean is reasonable before sampling
    ep_mean = max(0.25, ep_mean)  # floor at 25%
    ep_alpha, ep_beta = fit_beta(ep_mean, min(ep_std**2, ep_mean * (1 - ep_mean) * 0.8))
    endpoint_prob = beta_sample(ep_alpha, ep_beta)

    # ── 6. Cost overrun ──
    class_mult = {"small_molecule": 1.0, "biologic": 1.4, "gene_therapy": 2.2}.get(drug_class, 1.0)
    estimated_cost = actual_enrolled * base_cpp * class_mult * (actual_duration / 52)
    cost_overrun_pct = max(0, (estimated_cost - budget) / budget * 100)

    # Hard budget exceeded abort removed!

    # ── 7. Final success score ──
    budget_pressure_mult = {"big_pharma": 0.3, "biotech": 1.0, "academic": 1.5}.get(sponsor_type, 1.0)
    success = clamp(
        endpoint_prob
        - recruitment_penalty
        - safety_penalty
        - min(0.15, (cost_overrun_pct / 1000) * budget_pressure_mult)  # budget pressure scaled down
    )

    failure_mode = "success"
    if success < 0.3:
        # Determine primary failure mode
        penalties = {
            "endpoint_failure": 1 - endpoint_prob,
            "recruitment_issues": recruitment_penalty,
            "safety_concerns": safety_penalty,
            "cost_pressure": min(0.25, cost_overrun_pct / 200),
        }
        failure_mode = max(penalties, key=penalties.get)

    return success, failure_mode, actual_enrolled, actual_duration, cost_overrun_pct


def run_monte_carlo(
    branch: dict,
    trial_input: dict,
    similar_trials: list,
    n_simulations: int = 500,
) -> SimulationResult:
    """
    Run N stochastic simulations for a trial design.
    Returns full distribution of outcomes.
    """
    drug_class = trial_input.get("drug_class", "small_molecule")
    priors = DRUG_CLASS_PRIORS.get(drug_class, DRUG_CLASS_PRIORS["small_molecule"])

    scores = []
    failure_modes = []
    actual_durations = []
    actual_patients = []
    cost_overruns = []

    for _ in range(n_simulations):
        score, failure_mode, actual_pat, actual_dur, cost_ovr = run_single_trial(
            branch, trial_input, priors, similar_trials
        )
        scores.append(score)
        failure_modes.append(failure_mode)
        actual_durations.append(actual_dur)
        actual_patients.append(actual_pat)
        cost_overruns.append(cost_ovr)

    scores.sort()
    n = len(scores)

    # Failure breakdown
    failure_counts = {}
    for fm in failure_modes:
        failure_counts[fm] = failure_counts.get(fm, 0) + 1
    failure_breakdown = {k: v / n for k, v in failure_counts.items()}

    primary_failure = max(
        (k for k in failure_counts if k != "success"),
        key=lambda k: failure_counts[k],
        default="none"
    )

    mean_score = sum(scores) / n
    variance = sum((s - mean_score) ** 2 for s in scores) / n
    std_score = math.sqrt(variance)

    recruitment_successes = sum(1 for s, fm in zip(scores, failure_modes)
                                if fm not in ("recruitment_failure",))

    return SimulationResult(
        n_simulations=n,
        mean_success_rate=clamp(mean_score),
        std_success_rate=round(std_score, 3),
        p10=scores[int(n * 0.10)],
        p25=scores[int(n * 0.25)],
        p50=scores[int(n * 0.50)],
        p75=scores[int(n * 0.75)],
        p90=scores[int(n * 0.90)],
        best_case=scores[int(n * 0.95)],
        worst_case=scores[int(n * 0.05)],
        primary_failure_mode=primary_failure,
        failure_breakdown=failure_breakdown,
        mean_actual_duration_weeks=sum(actual_durations) / n,
        mean_actual_n_patients=sum(actual_patients) / n,
        mean_cost_overrun_pct=sum(cost_overruns) / n,
        recruitment_success_rate=recruitment_successes / n,
    )


def mc_heuristic_score(branch: dict, trial_input: dict, similar_trials: list = None) -> float:
    """
    Fast MC score for MCTS rollouts — runs fewer simulations (50).
    Returns mean success rate as the heuristic score.
    """
    result = run_monte_carlo(branch, trial_input, similar_trials or [], n_simulations=50)
    return result.mean_success_rate
