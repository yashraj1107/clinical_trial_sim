"""
Regulatory guidance — FDA guidance documents summarized per indication.
Seeded statically from public FDA guidance documents.
"""
import uuid
from knowledge.db import get_conn

GUIDANCE = [
    # Oncology
    {
        "indication_area": "non-small cell lung cancer",
        "phase": "phase_3",
        "guidance_type": "endpoint",
        "guidance_text": "FDA accepts Overall Survival (OS) as primary endpoint for NSCLC Phase 3. Progression-Free Survival (PFS) acceptable as primary if OS data immature, with OS as key secondary. Objective Response Rate (ORR) acceptable for accelerated approval in biomarker-selected populations.",
        "source": "FDA Guidance: Clinical Trial Endpoints for the Approval of Non-Small Cell Lung Cancer Drugs",
        "year": 2021,
    },
    {
        "indication_area": "non-small cell lung cancer",
        "phase": "phase_2",
        "guidance_type": "design",
        "guidance_text": "Biomarker-selected Phase 2 trials in NSCLC should pre-specify companion diagnostic criteria. PD-L1 TPS thresholds must be validated prospectively. EGFR mutation testing should cover exon 19 deletions and L858R substitutions at minimum.",
        "source": "FDA Guidance: Biomarker-Driven Master Protocols for NSCLC",
        "year": 2022,
    },
    {
        "indication_area": "non-small cell lung cancer",
        "phase": "phase_1",
        "guidance_type": "safety",
        "guidance_text": "Phase 1 dose escalation in NSCLC immunotherapy should use modified 3+3 or BOIN design. DLT window minimum 21 days for checkpoint inhibitors. Monitor for immune-related adverse events (irAEs) including pneumonitis, colitis, hepatitis.",
        "source": "FDA Guidance: Immunotherapy Phase 1 Oncology Trials",
        "year": 2020,
    },
    # CNS / Depression
    {
        "indication_area": "treatment-resistant depression",
        "phase": "phase_3",
        "guidance_type": "endpoint",
        "guidance_text": "FDA requires MADRS or HAM-D as primary efficacy endpoint for MDD/TRD. Minimum 6-week acute treatment phase. Maintenance studies require randomized withdrawal design. Patient-reported outcomes (PRO) strongly encouraged as key secondary.",
        "source": "FDA Guidance: Major Depressive Disorder — Developing Drugs for Treatment",
        "year": 2018,
    },
    {
        "indication_area": "treatment-resistant depression",
        "phase": "phase_2",
        "guidance_type": "design",
        "guidance_text": "TRD definition requires failure of at least 2 adequate antidepressant treatments in current episode. Randomized withdrawal design preferred over parallel group for Phase 2. REMS program required for ketamine-class drugs due to dissociation and abuse potential.",
        "source": "FDA Guidance: Treatment-Resistant Depression",
        "year": 2019,
    },
    {
        "indication_area": "treatment-resistant depression",
        "phase": "phase_1",
        "guidance_type": "safety",
        "guidance_text": "CNS drugs targeting NMDA receptors require close monitoring for dissociative symptoms, blood pressure elevation, and potential abuse liability in Phase 1. Inpatient monitoring recommended for first 2 hours post-dose.",
        "source": "FDA Guidance: CNS Drugs Phase 1 Safety",
        "year": 2017,
    },
    # Rare Disease / SMA
    {
        "indication_area": "spinal muscular atrophy",
        "phase": "phase_3",
        "guidance_type": "endpoint",
        "guidance_text": "FDA accepts HFMSE (Hammersmith Functional Motor Scale Expanded) and RULM as co-primary endpoints for SMA Type 2/3. For SMA Type 1, event-free survival (death or permanent ventilation) acceptable. Patient Global Impression of Change (PGIC) recommended as PRO.",
        "source": "FDA Guidance: Spinal Muscular Atrophy — Endpoint Development",
        "year": 2020,
    },
    {
        "indication_area": "spinal muscular atrophy",
        "phase": "phase_2",
        "guidance_type": "statistical",
        "guidance_text": "SMA trials face small patient populations — FDA accepts Bayesian adaptive designs and master protocol approaches. Historical control comparisons acceptable with pre-specified external control methodology. Type I error rate relaxation to 0.1 considered in rare disease context.",
        "source": "FDA Rare Disease Drug Development Guidance",
        "year": 2019,
    },
    # Oncology — breast cancer
    {
        "indication_area": "breast cancer",
        "phase": "phase_3",
        "guidance_type": "endpoint",
        "guidance_text": "FDA accepts pCR (pathological complete response) as reasonably likely surrogate for EFS in neoadjuvant HER2+ breast cancer for accelerated approval. EFS and OS required for regular approval. HER2 status must be confirmed by FDA-approved companion diagnostic.",
        "source": "FDA Guidance: Breast Cancer Endpoint Guidance",
        "year": 2020,
    },
    # Metabolic — diabetes
    {
        "indication_area": "type 2 diabetes",
        "phase": "phase_3",
        "guidance_type": "endpoint",
        "guidance_text": "FDA requires cardiovascular outcomes trial (CVOT) for Type 2 diabetes drugs demonstrating non-inferiority on 3-point MACE. HbA1c reduction as primary efficacy endpoint. Minimum 2-year follow-up for metabolic endpoints. Renal outcomes increasingly required as key secondary.",
        "source": "FDA Guidance: Type 2 Diabetes Mellitus — Evaluating Safety",
        "year": 2020,
    },
    # Autoimmune — RA
    {
        "indication_area": "rheumatoid arthritis",
        "phase": "phase_3",
        "guidance_type": "endpoint",
        "guidance_text": "FDA accepts ACR20 response at week 24 as primary endpoint for RA. ACR50/70, DAS28, HAQ-DI required as key secondaries. Radiographic progression (mTSS) required for structural claims. Active comparator design preferred over placebo-only in established RA.",
        "source": "FDA Guidance: Rheumatoid Arthritis Drug Development",
        "year": 2013,
    },
    # Neurology — MS
    {
        "indication_area": "multiple sclerosis",
        "phase": "phase_3",
        "guidance_type": "endpoint",
        "guidance_text": "FDA requires Annualized Relapse Rate (ARR) as primary endpoint for RRMS. Confirmed Disability Progression (CDP) at 12 and 24 weeks required as key secondary for disability claims. Brain MRI lesion activity acceptable for accelerated approval pathway.",
        "source": "FDA Guidance: Multiple Sclerosis Drug Development",
        "year": 2018,
    },
    # General Phase guidance
    {
        "indication_area": "general",
        "phase": "phase_1",
        "guidance_type": "design",
        "guidance_text": "FDA requires minimum 28-day DLT observation window for oncology Phase 1. BOIN, mTPI-2, or EWOC designs preferred over 3+3 for dose escalation. At least 3 evaluable patients per dose level. Expansion cohorts require separate IND amendment.",
        "source": "FDA Guidance: Phase 1 Oncology Design",
        "year": 2021,
    },
    {
        "indication_area": "general",
        "phase": "phase_2",
        "guidance_type": "statistical",
        "guidance_text": "Randomized Phase 2 trials should be powered at 80% for go/no-go decisions. Single-arm Phase 2 acceptable with well-characterized historical control rate. Adaptive designs with pre-specified interim analyses encouraged to improve efficiency.",
        "source": "FDA Guidance: Adaptive Design Clinical Trials",
        "year": 2019,
    },
    {
        "indication_area": "general",
        "phase": "phase_3",
        "guidance_type": "statistical",
        "guidance_text": "Phase 3 confirmatory trials require alpha 0.05 (two-sided) or 0.025 (one-sided). Multiplicity adjustment required for multiple primary endpoints or multiple doses. Missing data handling pre-specified; MI or mixed-model approaches preferred over LOCF.",
        "source": "FDA Guidance: Statistical Principles for Clinical Trials",
        "year": 1998,
    },
]


def seed_regulatory_guidance():
    conn = get_conn()
    inserted = 0
    for g in GUIDANCE:
        try:
            conn.execute("""
                INSERT OR IGNORE INTO regulatory_guidance
                (id, indication_area, phase, guidance_type, guidance_text, source, year)
                VALUES (?, ?, ?, ?, ?, ?, ?)
            """, (
                str(uuid.uuid4()),
                g["indication_area"], g["phase"], g["guidance_type"],
                g["guidance_text"], g["source"], g["year"],
            ))
            inserted += 1
        except Exception as e:
            print(f"  Guidance insert error: {e}")
    conn.commit()
    conn.close()
    print(f"  Seeded {inserted} regulatory guidance entries")


if __name__ == "__main__":
    seed_regulatory_guidance()