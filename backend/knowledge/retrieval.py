"""
Retrieval layer — finds similar historical trials using vector distance.
No embeddings needed — feature vectors from structured trial data.
Returns top-K similar trials + relevant drug biology + regulatory guidance.
"""
import math
import json
from knowledge.db import get_conn


# ── Feature vector encoding ───────────────────────────────────────────────────

PHASE_ENC       = {"phase_1": 0.0, "phase_2": 0.5, "phase_3": 1.0}
DOSAGE_ENC      = {"low": 0.0, "medium": 0.5, "high": 1.0}
SELECTION_ENC   = {"broad": 0.0, "targeted": 0.5, "ultra_targeted": 1.0}
CONTROL_ENC     = {"none": 0.0, "active_comparator": 0.5, "placebo": 1.0}
SPONSOR_ENC     = {"academic": 0.0, "biotech": 0.5, "big_pharma": 1.0}
SAFETY_ENC      = {"limited": 0.0, "moderate": 0.5, "strong": 1.0}
DRUG_CLASS_ENC  = {"small_molecule": 0.0, "biologic": 0.5, "gene_therapy": 1.0}


def encode_branch(branch: dict, trial_input: dict) -> list[float]:
    """
    Encode a trial design into a normalized feature vector.
    Dimensions:
      0: phase
      1: n_patients (normalized 0-500)
      2: duration_weeks (normalized 0-104)
      3: dosage_level
      4: patient_selection
      5: control_arm
      6: drug_class
      7: prior_safety_data
    """
    return [
        PHASE_ENC.get(branch.get("phase", "phase_2"), 0.5),
        min(1.0, (branch.get("n_patients", 100) or 100) / 500),
        min(1.0, (branch.get("duration_weeks", 52) or 52) / 104),
        DOSAGE_ENC.get(branch.get("dosage_level", "medium"), 0.5),
        SELECTION_ENC.get(branch.get("patient_selection", "targeted"), 0.5),
        CONTROL_ENC.get(branch.get("control_arm", "placebo"), 1.0),
        DRUG_CLASS_ENC.get(trial_input.get("drug_class", "small_molecule"), 0.0),
        SAFETY_ENC.get(trial_input.get("prior_safety_data", "moderate"), 0.5),
    ]


def encode_trial_row(row) -> list[float]:
    return [
        PHASE_ENC.get(row["phase"] or "phase_2", 0.5),
        min(1.0, (row["n_patients"] or 100) / 500),
        min(1.0, (row["duration_weeks"] or 52) / 104),
        DOSAGE_ENC.get(row["dosage_level"] or "medium", 0.5),
        SELECTION_ENC.get(row["patient_selection"] or "targeted", 0.5),
        CONTROL_ENC.get(row["control_arm"] or "placebo", 1.0),
        DRUG_CLASS_ENC.get(row["drug_class"] or "small_molecule", 0.0),
        0.5,  # safety data not stored per trial
    ]


def euclidean_distance(a: list[float], b: list[float]) -> float:
    return math.sqrt(sum((x - y) ** 2 for x, y in zip(a, b)))


def cosine_similarity(a: list[float], b: list[float]) -> float:
    dot = sum(x * y for x, y in zip(a, b))
    mag_a = math.sqrt(sum(x ** 2 for x in a))
    mag_b = math.sqrt(sum(x ** 2 for x in b))
    if mag_a == 0 or mag_b == 0:
        return 0.0
    return dot / (mag_a * mag_b)


# ── Main retrieval functions ──────────────────────────────────────────────────

def retrieve_similar_trials(branch: dict, trial_input: dict, top_k: int = 5) -> list[dict]:
    """
    Find top-K most similar historical trials.
    Uses cosine similarity on feature vectors.
    Boosts trials with matching condition or drug class.
    """
    conn = get_conn()
    rows = conn.execute("""
        SELECT * FROM historical_trials
        WHERE phase IS NOT NULL
        ORDER BY start_year DESC
        LIMIT 500
    """).fetchall()
    conn.close()

    if not rows:
        return []

    query_vec = encode_branch(branch, trial_input)
    condition = trial_input.get("target_condition", "").lower()
    drug_class = trial_input.get("drug_class", "")

    scored = []
    for row in rows:
        row_vec = encode_trial_row(row)
        sim = cosine_similarity(query_vec, row_vec)

        # Boost for matching condition
        if condition and row["condition"] and any(
            word in row["condition"].lower() for word in condition.split()
            if len(word) > 3
        ):
            sim += 0.15

        # Boost for matching drug class
        if drug_class and row["drug_class"] == drug_class:
            sim += 0.1

        # Boost for same phase
        if row["phase"] == branch.get("phase"):
            sim += 0.05

        scored.append((min(1.0, sim), dict(row)))

    scored.sort(key=lambda x: x[0], reverse=True)
    results = []
    for sim, row in scored[:top_k]:
        row["similarity_score"] = round(min(1.0, sim), 3)
        # Parse safety signals
        try:
            row["safety_signals"] = json.loads(row["safety_signals"] or "[]")
        except Exception:
            row["safety_signals"] = []
        results.append(row)

    return results


def retrieve_drug_biology(drug_name: str, drug_class: str, target_condition: str = "") -> dict | None:
    """Retrieve drug biology from knowledge base, using condition overlap to avoid class fallback cross-contamination."""
    conn = get_conn()

    # Try exact match first
    row = conn.execute(
        "SELECT * FROM drug_biology WHERE LOWER(drug_name) = LOWER(?) LIMIT 1",
        (drug_name,)
    ).fetchone()

    # Fall back to drug class + indication similarity
    if not row:
        rows = conn.execute(
            "SELECT * FROM drug_biology WHERE drug_class = ?",
            (drug_class,)
        ).fetchall()
        
        if rows:
            cond_lower = target_condition.lower()
            scored = []
            for r in rows:
                ind = (r["indication"] or "").lower()
                score = 0
                if cond_lower and ind:
                    words = [w for w in cond_lower.split() if len(w) > 3]
                    for w in words:
                        if w in ind:
                            score += 1
                scored.append((score, r))
            scored.sort(key=lambda x: x[0], reverse=True)
            if scored[0][0] > 0:
                row = scored[0][1]
            else:
                row = None

    conn.close()

    if not row:
        return None

    result = dict(row)
    try:
        result["known_toxicities"] = json.loads(result["known_toxicities"] or "[]")
    except Exception:
        result["known_toxicities"] = []
    return result



def retrieve_regulatory_guidance(condition: str, phase: str) -> list[dict]:
    """Retrieve FDA guidance for this condition + phase."""
    conn = get_conn()
    condition_lower = condition.lower()

    # Find matching indication area
    all_guidance = conn.execute(
        "SELECT * FROM regulatory_guidance WHERE phase = ? OR phase = 'general'",
        (phase,)
    ).fetchall()
    conn.close()

    results = []
    seen_texts = set()
    for row in all_guidance:
        area = (row["indication_area"] or "").lower()
        # Match if any word in condition appears in indication area
        if area == "general" or any(
            word in area for word in condition_lower.split()
            if len(word) > 3
        ):
            text = row["guidance_text"]
            if text not in seen_texts:
                seen_texts.add(text)
                results.append(dict(row))

    return results[:4]


def build_evidence_context(
    branch: dict,
    trial_input: dict,
    similar_trials: list[dict],
    drug_biology: dict | None,
    regulatory: list[dict],
) -> str:
    """
    Build a rich evidence context string to inject into evaluator prompts.
    This is what replaces LLM hallucination with grounded evidence.
    """
    lines = []

    # Indication context — prevalence and patient pool reality
    condition = trial_input.get("target_condition", "").lower()
    lines.append("=== INDICATION CONTEXT ===")
    PREVALENCE = {
        "non-small cell lung cancer": "NSCLC affects ~2.2M new patients/year globally. Large addressable population — NOT a rare disease. Global trial sites readily available.",
        "lung cancer": "Lung cancer ~2.2M new cases/year globally. Large addressable population.",
        "breast cancer": "Breast cancer ~2.3M new cases/year globally. Large addressable population.",
        "type 2 diabetes": "T2D affects ~500M people globally. Largest addressable population in metabolic disease.",
        "rheumatoid arthritis": "RA affects ~18M people globally. Well-established trial infrastructure.",
        "multiple sclerosis": "MS affects ~2.8M people globally. Moderate addressable population.",
        "treatment-resistant depression": "TRD affects ~30-50M people globally (30% of MDD patients). Large but harder to screen population.",
        "spinal muscular atrophy": "SMA affects ~1 in 10,000 births. TRUE rare disease — global patient pool ~40,000-70,000. Enrollment is genuinely challenging.",
        "acute myeloid leukemia": "AML affects ~20,000 new cases/year in US. Moderate addressable population but short treatment windows.",
    }
    matched = next((v for k, v in PREVALENCE.items() if k in condition), None)
    if matched:
        lines.append(matched)
    else:
        lines.append(f"Indication: {trial_input.get('target_condition')} — prevalence data not in knowledge base.")

    if drug_biology:
        lines.append("=== DRUG BIOLOGY ===")
        lines.append(f"Mechanism: {drug_biology.get('mechanism_of_action', 'Unknown')}")
        lines.append(f"Target pathway: {drug_biology.get('target_pathway', 'Unknown')}")
        if drug_biology.get("biomarker"):
            lines.append(f"Predictive biomarker: {drug_biology['biomarker']}")
        if drug_biology.get("pk_distribution"):
            lines.append(f"PK distribution: {drug_biology['pk_distribution']}")
        toxicities = drug_biology.get("known_toxicities", [])
        if toxicities:
            lines.append(f"Known toxicities: {', '.join(toxicities[:4])}")
        if drug_biology.get("black_box_warning"):
            lines.append("⚠ BLACK BOX WARNING on file")
        if drug_biology.get("approval_status"):
            lines.append(f"Approval status: {drug_biology['approval_status']}")
    else:
        lines.append("=== DRUG BIOLOGY ===")
        lines.append("No matching biology data available in knowledge base for this drug class and condition.")

    if similar_trials:
        lines.append("\n=== SIMILAR HISTORICAL TRIALS ===")
        for t in similar_trials[:3]:
            outcome_str = t.get("outcome", "unknown")
            sim = t.get("similarity_score", 0)
            lines.append(
                f"• {t.get('nct_id', 'N/A')} [{t.get('condition', '')}] "
                f"{t.get('phase', '')} | {t.get('n_patients', '?')} pts | "
                f"{t.get('duration_weeks', '?')}wk | outcome: {outcome_str} "
                f"(similarity: {sim:.2f})"
            )
            if t.get("termination_reason"):
                lines.append(f"  Termination reason: {t['termination_reason']}")
            if t.get("dropout_rate"):
                lines.append(f"  Historical dropout rate: {t['dropout_rate']:.0%}")

    if regulatory:
        lines.append("\n=== FDA REGULATORY GUIDANCE ===")
        for r in regulatory[:2]:
            lines.append(f"[{r.get('guidance_type', '').upper()}] {r.get('guidance_text', '')[:300]}")
            lines.append(f"  Source: {r.get('source', '')} ({r.get('year', '')})")

    return "\n".join(lines)