"""
Fetcher — pulls real data from:
  1. ClinicalTrials.gov API v2
  2. ChEMBL REST API (public, no key needed)

Run via seed.py. Not called during simulation.
"""
import httpx
import json
import uuid
import asyncio
import re
from knowledge.db import get_conn

CTGOV_BASE  = "https://clinicaltrials.gov/api/v2/studies"
CHEMBL_BASE = "https://www.ebi.ac.uk/chembl/api/data"

# Conditions to fetch — matches our demo presets
FETCH_CONDITIONS = [
    "non-small cell lung cancer",
    "treatment-resistant depression",
    "spinal muscular atrophy",
    "breast cancer",
    "type 2 diabetes",
    "rheumatoid arthritis",
    "multiple sclerosis",
    "acute myeloid leukemia",
]

# ChEMBL drug queries matching our demo domains
FETCH_DRUGS = [
    ("pembrolizumab",  "biologic",       "non-small cell lung cancer"),
    ("osimertinib",    "small_molecule", "non-small cell lung cancer"),
    ("ketamine",       "small_molecule", "treatment-resistant depression"),
    ("esketamine",     "small_molecule", "treatment-resistant depression"),
    ("nusinersen",     "biologic",       "spinal muscular atrophy"),
    ("risdiplam",      "small_molecule", "spinal muscular atrophy"),
    ("trastuzumab",    "biologic",       "breast cancer"),
    ("metformin",      "small_molecule", "type 2 diabetes"),
    ("adalimumab",     "biologic",       "rheumatoid arthritis"),
    ("ocrelizumab",    "biologic",       "multiple sclerosis"),
]


def normalize_phase(raw: str) -> str | None:
    if not raw:
        return None
    raw = raw.upper()
    if "1" in raw and "2" not in raw:
        return "phase_1"
    if "2" in raw and "3" not in raw:
        return "phase_2"
    if "3" in raw:
        return "phase_3"
    return None


def infer_dosage(title: str, description: str) -> str:
    text = (title + " " + (description or "")).lower()
    if any(w in text for w in ["high dose", "high-dose", "escalation", "maximum"]):
        return "high"
    if any(w in text for w in ["low dose", "low-dose", "minimal", "microdose"]):
        return "low"
    return "medium"


def infer_selection(criteria: str) -> str:
    if not criteria:
        return "targeted"
    criteria = criteria.lower()
    if any(w in criteria for w in ["biomarker", "mutation", "expression", "positive", "negative", "fusion", "amplification"]):
        return "ultra_targeted"
    if any(w in criteria for w in ["all patients", "any histology", "unselected", "broad"]):
        return "broad"
    return "targeted"


def infer_outcome(status: str, has_results: bool) -> str:
    status = (status or "").upper()
    if "TERMINATED" in status:
        return "terminated"
    if "WITHDRAWN" in status:
        return "terminated"
    if "COMPLETED" in status and has_results:
        return "success"
    if "COMPLETED" in status:
        return "success"
    if "RECRUITING" in status or "ACTIVE" in status:
        return "ongoing"
    return "ongoing"


async def fetch_trials_for_condition(condition: str, max_results: int = 20) -> list[dict]:
    """Fetch trials from ClinicalTrials.gov v2 API."""
    params = {
        "query.cond": condition,
        "pageSize": max_results,
        "format": "json",
    }

    try:
        async with httpx.AsyncClient(timeout=30) as client:
            resp = await client.get(CTGOV_BASE, params=params)
            resp.raise_for_status()
            data = resp.json()
    except Exception as e:
        print(f"  ClinicalTrials.gov fetch failed for '{condition}': {e}")
        return []

    trials = []
    studies = data.get("studies", [])

    for study in studies:
        proto = study.get("protocolSection", {})
        ident = proto.get("identificationModule", {})
        status = proto.get("statusModule", {})
        design = proto.get("designModule", {})
        eligib = proto.get("eligibilityModule", {})
        sponsor = proto.get("sponsorCollaboratorsModule", {})
        desc = proto.get("descriptionModule", {})
        arms = proto.get("armsInterventionsModule", {})

        nct_id = ident.get("nctId", "")
        title = ident.get("briefTitle", "")
        phase_raw = design.get("phases", [""])[0] if design.get("phases") else ""
        phase = normalize_phase(phase_raw)
        if not phase:
            continue

        enrollment = design.get("enrollmentInfo", {}).get("count", 0) or 0
        overall_status = status.get("overallStatus", "")
        has_results = study.get("hasResults", False)

        # Sponsor type
        sponsor_class = sponsor.get("leadSponsor", {}).get("class", "").upper()
        if "INDUSTRY" in sponsor_class:
            sponsor_type = "big_pharma"
        elif "NIH" in sponsor_class or "FEDERAL" in sponsor_class:
            sponsor_type = "academic"
        else:
            sponsor_type = "biotech"

        # Duration estimate from dates
        start = status.get("startDateStruct", {}).get("date", "")
        end = status.get("primaryCompletionDateStruct", {}).get("date", "")
        duration_weeks = 52  # default
        if start and end:
            try:
                from datetime import datetime
                fmt = "%Y-%m-%d" if len(start) > 7 else "%Y-%m"
                s = datetime.strptime(start[:10], "%Y-%m-%d" if "-" in start[4:] else "%Y-%m")
                e = datetime.strptime(end[:10], "%Y-%m-%d" if "-" in end[4:] else "%Y-%m")
                duration_weeks = max(4, int((e - s).days / 7))
            except Exception:
                pass

        criteria = eligib.get("eligibilityCriteria", "")
        summary = desc.get("briefSummary", "")
        dosage = infer_dosage(title, summary)
        selection = infer_selection(criteria)
        outcome = infer_outcome(overall_status, has_results)

        # Control arm detection
        allocation = design.get("designInfo", {}).get("allocation", "")
        control_arm = "placebo" if "RANDOMIZED" in allocation.upper() else "none"

        # Start year
        start_year = None
        if start:
            try:
                start_year = int(start[:4])
            except Exception:
                pass

        trials.append({
            "id": str(uuid.uuid4()),
            "nct_id": nct_id,
            "title": title[:200],
            "condition": condition,
            "drug_name": None,
            "drug_class": None,
            "phase": phase,
            "n_patients": min(int(enrollment), 5000),
            "duration_weeks": min(duration_weeks, 520),
            "dosage_level": dosage,
            "patient_selection": selection,
            "control_arm": control_arm,
            "sponsor_type": sponsor_type,
            "outcome": outcome,
            "termination_reason": None,
            "success_rate": 0.6 if outcome == "success" else 0.2 if outcome == "terminated" else None,
            "dropout_rate": 0.15,
            "recruitment_months": max(1, duration_weeks // 8),
            "actual_cost_millions": None,
            "country": "US",
            "start_year": start_year,
            "primary_endpoint": None,
            "safety_signals": json.dumps([]),
            "source": "clinicaltrials.gov",
        })

    print(f"  Fetched {len(trials)} trials for '{condition}'")
    return trials


async def fetch_drug_biology(drug_name: str, drug_class: str, indication: str) -> dict | None:
    """Fetch drug biology from ChEMBL REST API."""
    try:
        async with httpx.AsyncClient(timeout=20) as client:
            # Search for molecule
            search_resp = await client.get(
                f"{CHEMBL_BASE}/molecule.json",
                params={"pref_name__iexact": drug_name, "limit": 1},
            )
            search_resp.raise_for_status()
            search_data = search_resp.json()

            molecules = search_data.get("molecules", [])
            if not molecules:
                # Try fuzzy search
                search_resp2 = await client.get(
                    f"{CHEMBL_BASE}/molecule.json",
                    params={"pref_name__icontains": drug_name, "limit": 1},
                )
                molecules = search_resp2.json().get("molecules", [])

            if not molecules:
                print(f"  ChEMBL: no molecule found for '{drug_name}'")
                return _fallback_biology(drug_name, drug_class, indication)

            mol = molecules[0]
            chembl_id = mol.get("molecule_chembl_id", "")

            # Fetch mechanisms
            mech_resp = await client.get(
                f"{CHEMBL_BASE}/mechanism.json",
                params={"molecule_chembl_id": chembl_id, "limit": 5},
            )
            mechanisms = mech_resp.json().get("mechanisms", [])
            moa = mechanisms[0].get("mechanism_of_action", "") if mechanisms else ""
            target = mechanisms[0].get("target_chembl_id", "") if mechanisms else ""

            # Fetch drug indications
            ind_resp = await client.get(
                f"{CHEMBL_BASE}/drug_indication.json",
                params={"molecule_chembl_id": chembl_id, "limit": 5},
            )
            indications = ind_resp.json().get("drug_indications", [])
            approval = "approved" if any(
                int(i.get("max_phase_for_ind") or 0) >= 4 for i in indications
            ) else "investigational"

            # Properties
            props = mol.get("molecule_properties") or {}
            half_life = None
            bioavail = None

            # Black box warning from mol hierarchy
            bbw = 1 if mol.get("black_box_warning", 0) else 0

            print(f"  ChEMBL: found {chembl_id} for '{drug_name}' — {moa[:60] if moa else 'no MoA'}")

            return {
                "id": str(uuid.uuid4()),
                "drug_name": drug_name,
                "drug_class": drug_class,
                "chembl_id": chembl_id,
                "mechanism_of_action": moa or f"{drug_class} targeting {indication}",
                "primary_target": target,
                "target_pathway": infer_pathway(moa, drug_class),
                "biomarker": infer_biomarker(moa, drug_name, indication),
                "pk_half_life_hours": half_life,
                "pk_bioavailability": bioavail,
                "pk_distribution": infer_distribution(drug_class),
                "known_toxicities": json.dumps(infer_toxicities(drug_class, bbw)),
                "max_tolerated_dose": None,
                "indication": indication,
                "approval_status": approval,
                "black_box_warning": bbw,
                "source": "chembl",
            }

    except Exception as e:
        print(f"  ChEMBL fetch failed for '{drug_name}': {e}")
        return _fallback_biology(drug_name, drug_class, indication)


def infer_pathway(moa: str, drug_class: str) -> str:
    moa_lower = (moa or "").lower()
    if "pd-1" in moa_lower or "pd-l1" in moa_lower:
        return "PD-1/PD-L1 checkpoint pathway"
    if "egfr" in moa_lower:
        return "EGFR signaling pathway"
    if "her2" in moa_lower or "erbb2" in moa_lower:
        return "HER2/ERBB2 pathway"
    if "nmda" in moa_lower or "glutamate" in moa_lower:
        return "NMDA glutamate receptor pathway"
    if "smn" in moa_lower or "splicing" in moa_lower:
        return "SMN splicing pathway"
    if "tnf" in moa_lower:
        return "TNF-alpha inflammatory pathway"
    if "cd20" in moa_lower:
        return "CD20 B-cell depletion pathway"
    if drug_class == "biologic":
        return "Immune modulation pathway"
    if drug_class == "gene_therapy":
        return "Gene expression pathway"
    return "Unknown pathway"


def infer_biomarker(moa: str, drug_name: str, indication: str) -> str:
    moa_lower = (moa or "").lower()
    name_lower = drug_name.lower()
    if "pd-l1" in moa_lower:
        return "PD-L1 expression (TPS ≥1%)"
    if "egfr" in moa_lower or "osimertinib" in name_lower:
        return "EGFR mutation (ex19del/L858R/T790M)"
    if "her2" in moa_lower or "trastuzumab" in name_lower:
        return "HER2 overexpression (IHC 3+ or FISH+)"
    if "smn" in moa_lower or "nusinersen" in name_lower or "risdiplam" in name_lower:
        return "SMN1 gene deletion/mutation"
    if "cd20" in moa_lower:
        return "CD20+ B-cells"
    return None


def infer_distribution(drug_class: str) -> str:
    return {
        "biologic": "Limited to vascular/lymphatic compartments, low CNS penetration",
        "small_molecule": "Wide tissue distribution, potential CNS penetration",
        "gene_therapy": "Target tissue specific, limited systemic distribution",
    }.get(drug_class, "Unknown distribution")


def infer_toxicities(drug_class: str, bbw: int) -> list[str]:
    base = {
        "biologic": ["infusion reactions", "immunogenicity", "opportunistic infections", "autoimmune events"],
        "small_molecule": ["hepatotoxicity", "QTc prolongation", "GI toxicity", "myelosuppression"],
        "gene_therapy": ["immunogenicity", "insertional mutagenesis", "off-target editing", "cytokine release syndrome"],
    }.get(drug_class, ["general toxicity"])
    if bbw:
        base.append("BLACK BOX WARNING — see full prescribing information")
    return base


def _fallback_biology(drug_name: str, drug_class: str, indication: str) -> dict:
    """Fallback when ChEMBL has no data — uses class-level inference."""
    return {
        "id": str(uuid.uuid4()),
        "drug_name": drug_name,
        "drug_class": drug_class,
        "chembl_id": None,
        "mechanism_of_action": f"Novel {drug_class} mechanism for {indication}",
        "primary_target": None,
        "target_pathway": infer_pathway("", drug_class),
        "biomarker": None,
        "pk_half_life_hours": {"biologic": 336, "small_molecule": 12, "gene_therapy": None}.get(drug_class),
        "pk_bioavailability": {"biologic": 0.6, "small_molecule": 0.75, "gene_therapy": 0.3}.get(drug_class),
        "pk_distribution": infer_distribution(drug_class),
        "known_toxicities": json.dumps(infer_toxicities(drug_class, 0)),
        "max_tolerated_dose": None,
        "indication": indication,
        "approval_status": "investigational",
        "black_box_warning": 0,
        "source": "inferred",
    }


def store_trials(trials: list[dict]):
    conn = get_conn()
    cur = conn.cursor()
    inserted = 0
    for t in trials:
        try:
            cur.execute("""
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
            inserted += cur.rowcount
        except Exception as e:
            print(f"  Insert error for {t.get('nct_id')}: {e}")
    conn.commit()
    conn.close()
    print(f"  Stored {inserted} new trials")


def store_biology(bio: dict):
    if not bio:
        return
    conn = get_conn()
    try:
        conn.execute("""
            INSERT OR REPLACE INTO drug_biology
            (id, drug_name, drug_class, chembl_id, mechanism_of_action, primary_target,
             target_pathway, biomarker, pk_half_life_hours, pk_bioavailability,
             pk_distribution, known_toxicities, max_tolerated_dose, indication,
             approval_status, black_box_warning, source)
            VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)
        """, (
            bio["id"], bio["drug_name"], bio["drug_class"], bio["chembl_id"],
            bio["mechanism_of_action"], bio["primary_target"], bio["target_pathway"],
            bio["biomarker"], bio["pk_half_life_hours"], bio["pk_bioavailability"],
            bio["pk_distribution"], bio["known_toxicities"], bio["max_tolerated_dose"],
            bio["indication"], bio["approval_status"], bio["black_box_warning"], bio["source"],
        ))
        conn.commit()
        print(f"  Stored biology for {bio['drug_name']}")
    except Exception as e:
        print(f"  Biology insert error: {e}")
    finally:
        conn.close()


async def run_fetch():
    from knowledge.db import init_db
    init_db()

    print("\n=== Fetching ClinicalTrials.gov data ===")
    for condition in FETCH_CONDITIONS:
        print(f"\nCondition: {condition}")
        trials = await fetch_trials_for_condition(condition, max_results=15)
        store_trials(trials)
        await asyncio.sleep(1)  # rate limit

    print("\n=== Fetching ChEMBL drug biology ===")
    for drug_name, drug_class, indication in FETCH_DRUGS:
        print(f"\nDrug: {drug_name}")
        bio = await fetch_drug_biology(drug_name, drug_class, indication)
        store_biology(bio)
        await asyncio.sleep(0.5)

    # Summary
    conn = get_conn()
    trial_count = conn.execute("SELECT COUNT(*) FROM historical_trials").fetchone()[0]
    bio_count = conn.execute("SELECT COUNT(*) FROM drug_biology").fetchone()[0]
    conn.close()
    print(f"\n=== Done. {trial_count} trials, {bio_count} drug biology records ===")


if __name__ == "__main__":
    asyncio.run(run_fetch())