"""
Seed script — loads real data from local JSON files.
Place files in backend/data/:
  - trials_nsclc.json
  - trials_depression.json
  - trials_sma.json
  - bio_pembrolizumab.json
  - bio_osimertinib.json
  - bio_ketamine.json

Usage:
    podman exec -it trialsim-backend python seed.py
"""
import json
import uuid
import os
import sys

sys.path.insert(0, os.path.dirname(__file__))

from knowledge.db import init_db, get_conn
from knowledge.regulatory import seed_regulatory_guidance

DATA_DIR = os.path.join(os.path.dirname(__file__), "data")

PHASE_MAP = {
    "PHASE1": "phase_1", "PHASE2": "phase_2", "PHASE3": "phase_3",
    "PHASE1/PHASE2": "phase_1", "PHASE2/PHASE3": "phase_2",
}

def normalize_phase(phases: list) -> str | None:
    if not phases:
        return None
    raw = phases[0].upper()
    return PHASE_MAP.get(raw)

def infer_dosage(title: str, summary: str) -> str:
    text = (title + " " + (summary or "")).lower()
    if any(w in text for w in ["high dose", "high-dose", "escalation", "maximum tolerated"]):
        return "high"
    if any(w in text for w in ["low dose", "low-dose", "minimal", "microdose"]):
        return "low"
    return "medium"

def infer_selection(criteria: str) -> str:
    if not criteria:
        return "targeted"
    c = criteria.lower()
    if any(w in c for w in ["biomarker", "mutation", "expression", "positive", "negative",
                              "fusion", "amplification", "egfr", "pd-l1", "her2", "smn"]):
        return "ultra_targeted"
    if any(w in c for w in ["all patients", "any histology", "unselected", "no restriction"]):
        return "broad"
    return "targeted"

def infer_outcome(status: str, why_stopped: str) -> str:
    s = (status or "").upper()
    if why_stopped:
        return "terminated"
    if "COMPLETED" in s:
        return "success"
    if "TERMINATED" in s or "WITHDRAWN" in s:
        return "terminated"
    return "ongoing"

def infer_sponsor_type(cls: str) -> str:
    c = (cls or "").upper()
    if "INDUSTRY" in c:
        return "big_pharma"
    if "NIH" in c or "FED" in c:
        return "academic"
    return "biotech"

def parse_trials(filepath: str, condition: str) -> list[dict]:
    with open(filepath) as f:
        data = json.load(f)

    trials = []
    for study in data.get("studies", []):
        proto = study.get("protocolSection", {})
        ident  = proto.get("identificationModule", {})
        status = proto.get("statusModule", {})
        design = proto.get("designModule", {})
        eligib = proto.get("eligibilityModule", {})
        sponsor = proto.get("sponsorCollaboratorsModule", {})
        desc   = proto.get("descriptionModule", {})

        phase = normalize_phase(design.get("phases", []))
        if not phase:
            continue

        nct_id = ident.get("nctId", "")
        title  = ident.get("briefTitle", "")[:200]
        n_patients = (design.get("enrollmentInfo") or {}).get("count", 0) or 0
        overall_status = status.get("overallStatus", "")
        why_stopped    = status.get("whyStopped", "")
        summary = desc.get("briefSummary", "")
        criteria = eligib.get("eligibilityCriteria", "")

        sponsor_class = (sponsor.get("leadSponsor") or {}).get("class", "")
        sponsor_type  = infer_sponsor_type(sponsor_class)

        # Duration from dates
        start = (status.get("startDateStruct") or {}).get("date", "")
        end   = (status.get("primaryCompletionDateStruct") or {}).get("date", "")
        duration_weeks = 52
        if start and end:
            try:
                from datetime import datetime
                s = datetime.strptime(start[:7], "%Y-%m")
                e = datetime.strptime(end[:7], "%Y-%m")
                duration_weeks = max(4, int((e - s).days / 7))
            except Exception:
                pass

        start_year = None
        if start:
            try:
                start_year = int(start[:4])
            except Exception:
                pass

        allocation = (design.get("designInfo") or {}).get("allocation", "")
        control_arm = "placebo" if "RANDOMIZED" in (allocation or "").upper() else "none"

        trials.append({
            "id": str(uuid.uuid4()),
            "nct_id": nct_id,
            "title": title,
            "condition": condition,
            "drug_name": None,
            "drug_class": None,
            "phase": phase,
            "n_patients": min(int(n_patients), 5000),
            "duration_weeks": min(duration_weeks, 520),
            "dosage_level": infer_dosage(title, summary),
            "patient_selection": infer_selection(criteria),
            "control_arm": control_arm,
            "sponsor_type": sponsor_type,
            "outcome": infer_outcome(overall_status, why_stopped),
            "termination_reason": why_stopped or None,
            "success_rate": 0.65 if "COMPLETED" in overall_status.upper() else 0.2 if why_stopped else None,
            "dropout_rate": 0.15,
            "recruitment_months": max(1, duration_weeks // 8),
            "actual_cost_millions": None,
            "country": "US",
            "start_year": start_year,
            "primary_endpoint": None,
            "safety_signals": json.dumps([]),
            "source": "clinicaltrials.gov",
        })

    return trials


def store_trials(trials: list[dict]):
    conn = get_conn()
    inserted = 0
    for t in trials:
        try:
            conn.execute("""
                INSERT OR IGNORE INTO historical_trials
                (id, nct_id, title, condition, drug_name, drug_class, phase,
                 n_patients, duration_weeks, dosage_level, patient_selection,
                 control_arm, sponsor_type, outcome, termination_reason,
                 success_rate, dropout_rate, recruitment_months, actual_cost_millions,
                 country, start_year, primary_endpoint, safety_signals, source)
                VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)
            """, (
                t["id"], t["nct_id"], t["title"], t["condition"], t["drug_name"],
                t["drug_class"], t["phase"], t["n_patients"], t["duration_weeks"],
                t["dosage_level"], t["patient_selection"], t["control_arm"],
                t["sponsor_type"], t["outcome"], t["termination_reason"],
                t["success_rate"], t["dropout_rate"], t["recruitment_months"],
                t["actual_cost_millions"], t["country"], t["start_year"],
                t["primary_endpoint"], t["safety_signals"], t["source"],
            ))
            inserted += 1
        except Exception as e:
            print(f"  Insert error {t.get('nct_id')}: {e}")
    conn.commit()
    conn.close()
    print(f"  Stored {inserted} trials")


DRUG_BIOLOGY = [
    {
        "file": "bio_pembrolizumab.json",
        "drug_name": "pembrolizumab",
        "drug_class": "biologic",
        "indication": "non-small cell lung cancer",
        "mechanism_of_action": "PD-1 receptor blocking antibody — prevents PD-L1/PD-L2 binding, restoring anti-tumor T-cell immunity",
        "target_pathway": "PD-1/PD-L1 checkpoint pathway",
        "biomarker": "PD-L1 expression (TPS ≥1%)",
        "pk_half_life_hours": 504,
        "pk_bioavailability": 1.0,
        "pk_distribution": "Limited to vascular/lymphatic compartments, low CNS penetration",
        "known_toxicities": ["immune-related pneumonitis", "colitis", "hepatitis", "endocrinopathies", "infusion reactions"],
        "approval_status": "approved",
        "black_box_warning": 0,
    },
    {
        "file": "bio_osimertinib.json",
        "drug_name": "osimertinib",
        "drug_class": "small_molecule",
        "indication": "non-small cell lung cancer",
        "mechanism_of_action": "Third-generation EGFR tyrosine kinase inhibitor — irreversibly binds EGFR including T790M resistance mutation",
        "target_pathway": "EGFR signaling pathway",
        "biomarker": "EGFR mutation (ex19del/L858R/T790M)",
        "pk_half_life_hours": 48,
        "pk_bioavailability": 0.77,
        "pk_distribution": "Wide tissue distribution including CNS penetration",
        "known_toxicities": ["diarrhea", "rash", "dry skin", "QTc prolongation", "interstitial lung disease"],
        "approval_status": "approved",
        "black_box_warning": 0,
    },
    {
        "file": "bio_ketamine.json",
        "drug_name": "ketamine",
        "drug_class": "small_molecule",
        "indication": "treatment-resistant depression",
        "mechanism_of_action": "NMDA glutamate receptor antagonist — rapid antidepressant effect via glutamatergic modulation and AMPA receptor potentiation",
        "target_pathway": "NMDA glutamate receptor pathway",
        "biomarker": None,
        "pk_half_life_hours": 2.5,
        "pk_bioavailability": 0.93,
        "pk_distribution": "Rapid CNS penetration, high lipid solubility, wide tissue distribution",
        "known_toxicities": ["dissociation", "blood pressure elevation", "abuse potential", "cognitive impairment", "bladder toxicity (chronic use)"],
        "approval_status": "approved",
        "black_box_warning": 0,
    },
]


def store_biology(bio_list: list[dict]):
    conn = get_conn()
    inserted = 0
    for b in bio_list:
        try:
            conn.execute("""
                INSERT OR REPLACE INTO drug_biology
                (id, drug_name, drug_class, chembl_id, mechanism_of_action, primary_target,
                 target_pathway, biomarker, pk_half_life_hours, pk_bioavailability,
                 pk_distribution, known_toxicities, max_tolerated_dose, indication,
                 approval_status, black_box_warning, source)
                VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)
            """, (
                str(uuid.uuid4()),
                b["drug_name"], b["drug_class"],
                None,
                b["mechanism_of_action"], None,
                b["target_pathway"], b.get("biomarker"),
                b.get("pk_half_life_hours"), b.get("pk_bioavailability"),
                b["pk_distribution"],
                json.dumps(b["known_toxicities"]),
                None,
                b["indication"], b["approval_status"], b["black_box_warning"],
                "manual+chembl",
            ))
            inserted += 1
            print(f"  Stored biology: {b['drug_name']}")
        except Exception as e:
            print(f"  Biology error {b['drug_name']}: {e}")
    conn.commit()
    conn.close()
    print(f"  {inserted} biology records stored")


TRIAL_FILES = [
    ("trials_nsclc.json",       "non-small cell lung cancer"),
    ("trials_depression.json",  "treatment-resistant depression"),
    ("trials_sma.json",         "spinal muscular atrophy"),
]


def main():
    print("=== TrialSim Knowledge Base Seeder ===\n")

    print("Step 1: Initializing database...")
    init_db()

    print("\nStep 2: Loading trial data from local files...")
    for filename, condition in TRIAL_FILES:
        path = os.path.join(DATA_DIR, filename)
        if not os.path.exists(path):
            print(f"  MISSING: {path} — skipping")
            continue
        print(f"\n  {condition}:")
        trials = parse_trials(path, condition)
        print(f"  Parsed {len(trials)} trials")
        store_trials(trials)

    print("\nStep 3: Loading drug biology...")
    store_biology(DRUG_BIOLOGY)

    print("\nStep 4: Seeding regulatory guidance...")
    seed_regulatory_guidance()

    # Summary
    conn = get_conn()
    t = conn.execute("SELECT COUNT(*) FROM historical_trials").fetchone()[0]
    b = conn.execute("SELECT COUNT(*) FROM drug_biology").fetchone()[0]
    r = conn.execute("SELECT COUNT(*) FROM regulatory_guidance").fetchone()[0]
    conn.close()

    print(f"\n=== Done ===")
    print(f"  Historical trials : {t}")
    print(f"  Drug biology      : {b}")
    print(f"  Regulatory guidance: {r}")


if __name__ == "__main__":
    main()