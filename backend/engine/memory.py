"""
Branch memory — cache scored branches in SQLite.
Cache hit = skip all 5 evaluators + LLM call.
Cache key = hash of branch design + drug class + condition.
"""
import hashlib
import json
from knowledge.db import get_conn


def branch_hash(branch: dict, trial_input: dict) -> str:
    """Deterministic hash of branch design + context."""
    key_fields = {
        "phase": branch.get("phase"),
        "n_patients": branch.get("n_patients"),
        "duration_weeks": branch.get("duration_weeks"),
        "dosage_level": branch.get("dosage_level"),
        "patient_selection": branch.get("patient_selection"),
        "control_arm": branch.get("control_arm"),
        "drug_class": trial_input.get("drug_class"),
        "prior_safety_data": trial_input.get("prior_safety_data"),
        "condition": trial_input.get("target_condition", "").lower().strip(),
    }
    raw = json.dumps(key_fields, sort_keys=True)
    return hashlib.sha256(raw.encode()).hexdigest()[:16]


def get_cached(branch: dict, trial_input: dict) -> dict | None:
    """Return cached result if exists, else None."""
    h = branch_hash(branch, trial_input)
    conn = get_conn()
    row = conn.execute(
        "SELECT * FROM branch_memory WHERE branch_hash = ? LIMIT 1", (h,)
    ).fetchone()
    conn.close()

    if not row:
        return None

    result = dict(row)
    try:
        result["confidence_breakdown"] = json.loads(result["confidence_breakdown"] or "{}")
        result["evidence_used"] = json.loads(result["evidence_used"] or "[]")
    except Exception:
        pass

    result["from_cache"] = True
    return result


def store_cache(branch: dict, trial_input: dict, scored: dict):
    """Store a scored branch result in cache."""
    import uuid
    h = branch_hash(branch, trial_input)
    conn = get_conn()
    try:
        conn.execute("""
            INSERT OR REPLACE INTO branch_memory
            (id, branch_hash, phase, n_patients, duration_weeks, dosage_level,
             patient_selection, control_arm, drug_class, prior_safety_data, condition,
             safety_score, speed_score, cost_score, recruitment_score, regulatory_score,
             timeline_score, negotiated_score, cmo_score, final_score, confidence_pct,
             confidence_breakdown, cmo_reasoning, evidence_used)
            VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)
        """, (
            str(uuid.uuid4()), h,
            branch.get("phase"), branch.get("n_patients"),
            branch.get("duration_weeks"), branch.get("dosage_level"),
            branch.get("patient_selection"), branch.get("control_arm"),
            trial_input.get("drug_class"), trial_input.get("prior_safety_data"),
            trial_input.get("target_condition", "").lower().strip(),
            scored.get("safety_score"), scored.get("speed_score"),
            scored.get("cost_score"), scored.get("recruitment_score"),
            scored.get("regulatory_score"), scored.get("timeline_score"),
            scored.get("negotiated_score"), scored.get("cmo_score"),
            scored.get("final_score"), scored.get("confidence_pct"),
            json.dumps(scored.get("confidence_breakdown", {})),
            scored.get("cmo_reasoning"),
            json.dumps(scored.get("evidence_nct_ids", [])),
        ))
        conn.commit()
    except Exception as e:
        print(f"Cache store error: {e}")
    finally:
        conn.close()


def cache_stats() -> dict:
    """Return cache hit statistics."""
    conn = get_conn()
    total = conn.execute("SELECT COUNT(*) FROM branch_memory").fetchone()[0]
    conn.close()
    return {"total_cached": total}
