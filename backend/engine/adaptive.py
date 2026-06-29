"""
Adaptive Trial Design Modeler
Takes a fixed design and evaluates what happens with adaptive elements:
  - Interim analysis with early stopping (efficacy/futility)
  - Adaptive sample size re-estimation
  - Response-adaptive randomization

Outputs an enhanced design with expected improvements and regulatory acceptability.
"""
import math
import random


# ── Statistical utilities ─────────────────────────────────────────────────────

def normal_cdf(z: float) -> float:
    """Approximation of standard normal CDF."""
    t = 1 / (1 + 0.2316419 * abs(z))
    poly = t * (0.319381530 + t * (-0.356563782 + t * (1.781477937 + t * (-1.821255978 + t * 1.330274429))))
    cdf = 1 - (1 / math.sqrt(2 * math.pi)) * math.exp(-z**2 / 2) * poly
    return cdf if z >= 0 else 1 - cdf


def power_calculation(n: int, effect_size: float = 0.3, alpha: float = 0.05) -> float:
    """Estimate statistical power for given sample size and effect size."""
    if n <= 0:
        return 0.0
    z_alpha = 1.96  # two-sided alpha = 0.05
    z = effect_size * math.sqrt(n / 2) - z_alpha
    return normal_cdf(z)


def min_n_for_power(target_power: float = 0.80, effect_size: float = 0.3, alpha: float = 0.05) -> int:
    """Binary search for minimum N to achieve target power."""
    lo, hi = 10, 2000
    while lo < hi:
        mid = (lo + hi) // 2
        if power_calculation(mid, effect_size, alpha) >= target_power:
            hi = mid
        else:
            lo = mid + 1
    return lo


# ── Interim analysis modeling ─────────────────────────────────────────────────

def model_interim_analysis(
    n_patients: int,
    phase: str,
    interim_fraction: float = 0.5,
    effect_size: float = 0.3,
) -> dict:
    """
    Model interim analysis at interim_fraction of enrollment.
    Uses O'Brien-Fleming alpha spending for early stopping.

    Returns probability of early stop (efficacy or futility) and
    expected savings if stopped early.
    """
    n_interim = int(n_patients * interim_fraction)
    n_final = n_patients

    # O'Brien-Fleming boundary at interim
    # alpha_spent ≈ 2 * (1 - normal_cdf(z_alpha / sqrt(interim_fraction)))
    z_final = 1.96  # alpha = 0.05 two-sided
    z_interim = z_final / math.sqrt(interim_fraction)  # more conservative at interim

    # Power at interim
    power_interim = power_calculation(n_interim, effect_size)
    power_final = power_calculation(n_final, effect_size)

    # P(early stop for efficacy) ~ P(Z > z_interim | true effect)
    # Simplified: use power at interim scaled by boundary tightness
    p_early_efficacy = power_interim * 0.35  # conservative estimate

    # P(early stop for futility) ~ P(conditional power < threshold)
    # If effect is smaller than expected, futility more likely
    p_futility = max(0, (1 - power_interim) * 0.40)

    p_continue = 1 - p_early_efficacy - p_futility

    # Expected enrollment with adaptive interim
    expected_n = (
        p_early_efficacy * n_interim * 0.9 +   # stopped early for efficacy
        p_futility * n_interim * 0.85 +          # stopped for futility (save more)
        p_continue * n_final                      # went to full enrollment
    )

    sample_size_reduction_pct = max(0, (n_patients - expected_n) / n_patients * 100)

    return {
        "interim_at_n": n_interim,
        "interim_fraction": interim_fraction,
        "p_early_stop_efficacy": round(p_early_efficacy, 3),
        "p_futility_stop": round(p_futility, 3),
        "p_continue_to_full": round(p_continue, 3),
        "expected_enrollment": round(expected_n, 1),
        "sample_size_reduction_pct": round(sample_size_reduction_pct, 1),
        "power_at_interim": round(power_interim, 3),
        "power_at_final": round(power_final, 3),
    }


def model_sample_size_reestimation(
    n_planned: int,
    phase: str,
    prior_safety: str,
) -> dict:
    """
    Model adaptive sample size re-estimation (SSR) at interim.
    If observed effect size differs from assumed, adjust N.

    Returns distribution of final N and expected power preservation.
    """
    # Uncertainty in assumed effect size
    effect_size_uncertainty = {
        "strong": 0.10,
        "moderate": 0.18,
        "limited": 0.28,
    }.get(prior_safety, 0.18)

    # Possible effect sizes (observed at interim)
    scenarios = [
        ("optimistic",  0.40, 0.20),   # (label, effect_size, probability)
        ("assumed",     0.30, 0.50),
        ("conservative",0.22, 0.20),
        ("pessimistic", 0.15, 0.10),
    ]

    results = []
    for label, effect, prob in scenarios:
        n_required = min_n_for_power(0.80, effect)
        n_adjusted = max(n_planned * 0.7, min(n_planned * 2.0, n_required))
        power = power_calculation(int(n_adjusted), effect)
        results.append({
            "scenario": label,
            "probability": prob,
            "observed_effect": effect,
            "n_adjusted": int(n_adjusted),
            "power": round(power, 3),
        })

    # Expected N under SSR
    expected_n = sum(r["probability"] * r["n_adjusted"] for r in results)
    expected_power = sum(r["probability"] * r["power"] for r in results)

    return {
        "n_planned": n_planned,
        "expected_n_with_ssr": round(expected_n, 1),
        "expected_power_with_ssr": round(expected_power, 3),
        "n_cap": int(n_planned * 2.0),
        "scenarios": results,
    }


def model_response_adaptive_randomization(
    n_patients: int,
    control_arm: str,
    phase: str,
) -> dict:
    """
    Model response-adaptive randomization (RAR) where allocation ratio
    shifts toward better-performing arm during trial.

    Not applicable for single-arm or placebo-only designs.
    Returns expected improvement in trial ethics and efficiency.
    """
    if control_arm in ("none", "placebo") or phase == "phase_1":
        return {
            "applicable": False,
            "reason": "RAR requires active comparator or multi-arm design",
        }

    # With RAR, fewer patients assigned to inferior arm
    # Typically 20-30% reduction in patients on worse arm
    expected_inferior_arm_reduction = 0.22
    patients_on_better_arm = int(n_patients * (0.5 + expected_inferior_arm_reduction / 2))
    patients_on_worse_arm = n_patients - patients_on_better_arm

    # Power preservation (RAR slightly reduces power vs equal allocation)
    power_fixed = power_calculation(n_patients // 2)
    power_rar = power_calculation(int(n_patients * 0.42))  # effective N per arm

    return {
        "applicable": True,
        "expected_patients_better_arm": patients_on_better_arm,
        "expected_patients_worse_arm": patients_on_worse_arm,
        "ethical_improvement_pct": round(expected_inferior_arm_reduction * 100, 1),
        "power_fixed_allocation": round(power_fixed, 3),
        "power_rar": round(power_rar, 3),
        "power_cost_pct": round((power_fixed - power_rar) / power_fixed * 100, 1),
        "regulatory_note": "FDA generally accepts RAR with pre-specified adaptation rules per 2019 Adaptive Designs guidance",
    }


# ── Main adaptive design evaluator ───────────────────────────────────────────

def evaluate_adaptive_design(
    branch: dict,
    trial_input: dict,
    mc_result=None,  # MonteCarloResult if available
) -> dict:
    """
    Full adaptive design evaluation.
    Returns enhanced design recommendations with expected improvements.
    """
    phase = branch.get("phase", "phase_2")
    n_patients = branch.get("n_patients", 100)
    duration_weeks = branch.get("duration_weeks", 52)
    control_arm = branch.get("control_arm", "placebo")
    prior_safety = trial_input.get("prior_safety_data", "moderate")
    drug_class = trial_input.get("drug_class", "small_molecule")

    # Only model adaptive designs for Phase 2 and 3
    if phase == "phase_1":
        return {
            "applicable": False,
            "reason": "Adaptive design modifications not standard for Phase 1 dose escalation",
            "recommendation": "Use BOIN or mTPI-2 dose escalation design instead",
        }

    # Effect size assumption based on drug class + safety
    effect_size = {
        ("biologic", "strong"):       0.38,
        ("biologic", "moderate"):     0.30,
        ("biologic", "limited"):      0.22,
        ("small_molecule", "strong"): 0.35,
        ("small_molecule", "moderate"):0.28,
        ("small_molecule", "limited"):0.20,
        ("gene_therapy", "strong"):   0.32,
        ("gene_therapy", "moderate"): 0.24,
        ("gene_therapy", "limited"):  0.18,
    }.get((drug_class, prior_safety), 0.28)

    # 1. Interim analysis
    interim = model_interim_analysis(n_patients, phase, interim_fraction=0.5, effect_size=effect_size)

    # 2. Sample size re-estimation
    ssr = model_sample_size_reestimation(n_patients, phase, prior_safety)

    # 3. Response-adaptive randomization
    rar = model_response_adaptive_randomization(n_patients, control_arm, phase)

    # Compute combined adaptive benefit
    # Expected N reduction from interim + SSR
    interim_reduction = interim["sample_size_reduction_pct"]
    ssr_expected_n = ssr["expected_n_with_ssr"]

    # Best estimate of adaptive expected N
    adaptive_expected_n = int(
        interim["expected_enrollment"] * 0.6 +  # interim drives enrollment
        ssr_expected_n * 0.4                      # SSR adjusts for effect size uncertainty
    )
    adaptive_expected_n = max(int(n_patients * 0.6), adaptive_expected_n)

    n_reduction_pct = max(0, (n_patients - adaptive_expected_n) / n_patients * 100)

    # Duration reduction (proportional to N reduction + early stopping)
    adaptive_duration = duration_weeks * (1 - n_reduction_pct / 100 * 0.5)
    duration_reduction_pct = (duration_weeks - adaptive_duration) / duration_weeks * 100

    # Regulatory acceptability
    reg_acceptability = _regulatory_acceptability(phase, control_arm, drug_class, prior_safety)

    # Overall adaptive benefit score
    adaptive_benefit_score = clamp_val(
        0.3 * (n_reduction_pct / 30) +          # sample size reduction (30% = max credit)
        0.3 * interim["power_at_final"] +         # power preservation
        0.2 * reg_acceptability +                  # regulatory acceptance
        0.2 * (1 - max(0, ssr_expected_n - n_patients) / n_patients)  # cost control
    )

    return {
        "applicable": True,
        "phase": phase,
        "fixed_design_n": n_patients,
        "adaptive_expected_n": adaptive_expected_n,
        "n_reduction_pct": round(n_reduction_pct, 1),
        "fixed_design_duration_weeks": duration_weeks,
        "adaptive_duration_weeks": round(adaptive_duration, 1),
        "duration_reduction_pct": round(duration_reduction_pct, 1),
        "adaptive_benefit_score": round(adaptive_benefit_score, 3),
        "power_preservation": round(interim["power_at_final"], 3),
        "regulatory_acceptability": round(reg_acceptability, 3),
        "interim_analysis": interim,
        "sample_size_reestimation": ssr,
        "response_adaptive_randomization": rar,
        "recommendation": _build_recommendation(
            phase, n_reduction_pct, duration_reduction_pct,
            reg_acceptability, interim, rar
        ),
    }


def _regulatory_acceptability(phase: str, control_arm: str, drug_class: str, prior_safety: str) -> float:
    """Score 0-1 for how acceptable this adaptive design would be to FDA."""
    score = 0.7  # base

    if phase == "phase_3":
        score += 0.15  # FDA strongly supports adaptive Phase 3
    elif phase == "phase_2":
        score += 0.10

    if control_arm == "active_comparator":
        score += 0.10  # randomized active comparator = stronger evidence
    elif control_arm == "none":
        score -= 0.25  # single arm adaptive is harder to justify

    if drug_class == "gene_therapy":
        score -= 0.10  # gene therapy adaptive designs need extra justification

    if prior_safety == "limited":
        score -= 0.05  # FDA more cautious with limited safety data

    return max(0.0, min(1.0, score))


def _build_recommendation(
    phase: str,
    n_reduction_pct: float,
    duration_reduction_pct: float,
    reg_acceptability: float,
    interim: dict,
    rar: dict,
) -> str:
    parts = []

    if n_reduction_pct >= 15:
        parts.append(f"Interim analysis at 50% enrollment could reduce sample size by ~{n_reduction_pct:.0f}%")
    if interim["p_futility_stop"] > 0.15:
        parts.append(f"{interim['p_futility_stop']:.0%} probability of early futility stop — saves resources if drug underperforms")
    if interim["p_early_stop_efficacy"] > 0.20:
        parts.append(f"{interim['p_early_stop_efficacy']:.0%} probability of early efficacy stop — potential accelerated approval path")
    if rar.get("applicable"):
        parts.append(f"RAR could improve trial ethics: {rar['ethical_improvement_pct']:.0f}% fewer patients on inferior arm")
    if reg_acceptability >= 0.75:
        parts.append("FDA 2019 Adaptive Designs guidance supports this approach")
    elif reg_acceptability < 0.50:
        parts.append("Adaptive design regulatory path requires pre-IND meeting with FDA")

    return ". ".join(parts) if parts else "Standard adaptive design with interim analysis recommended"


def clamp_val(v: float) -> float:
    return max(0.0, min(1.0, v))
