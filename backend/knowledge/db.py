"""
SQLite schema and connection.
Tables:
  - historical_trials   : real trials from ClinicalTrials.gov
  - drug_biology        : MoA, PK/PD, toxicity from ChEMBL
  - branch_memory       : cached scored branches
  - regulatory_guidance : FDA guidance snippets per indication
"""
import sqlite3
import os

DB_PATH = os.environ.get("DB_PATH", "/data/trialsim.db")


def get_conn() -> sqlite3.Connection:
    os.makedirs(os.path.dirname(DB_PATH), exist_ok=True)
    conn = sqlite3.connect(DB_PATH, check_same_thread=False)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA journal_mode=WAL")
    conn.execute("PRAGMA foreign_keys=ON")
    return conn


def init_db():
    conn = get_conn()
    cur = conn.cursor()

    cur.executescript("""
    CREATE TABLE IF NOT EXISTS historical_trials (
        id                  TEXT PRIMARY KEY,
        nct_id              TEXT UNIQUE,
        title               TEXT,
        condition           TEXT,
        drug_name           TEXT,
        drug_class          TEXT,
        phase               TEXT,
        n_patients          INTEGER,
        duration_weeks      INTEGER,
        dosage_level        TEXT,
        patient_selection   TEXT,
        control_arm         TEXT,
        sponsor_type        TEXT,
        outcome             TEXT,       -- 'success', 'failure', 'ongoing', 'terminated'
        termination_reason  TEXT,
        success_rate        REAL,       -- primary endpoint met probability (0-1)
        dropout_rate        REAL,
        recruitment_months  INTEGER,
        actual_cost_millions REAL,
        country             TEXT,
        start_year          INTEGER,
        primary_endpoint    TEXT,
        safety_signals      TEXT,       -- JSON list of adverse events
        source              TEXT        -- 'clinicaltrials.gov' or 'synthetic'
    );

    CREATE TABLE IF NOT EXISTS drug_biology (
        id                  TEXT PRIMARY KEY,
        drug_name           TEXT,
        drug_class          TEXT,
        chembl_id           TEXT,
        mechanism_of_action TEXT,
        primary_target      TEXT,
        target_pathway      TEXT,
        biomarker           TEXT,
        pk_half_life_hours  REAL,
        pk_bioavailability  REAL,
        pk_distribution     TEXT,
        known_toxicities    TEXT,       -- JSON list
        max_tolerated_dose  TEXT,
        indication          TEXT,
        approval_status     TEXT,       -- 'approved', 'investigational', 'withdrawn'
        black_box_warning   INTEGER,    -- 0 or 1
        source              TEXT
    );

    CREATE TABLE IF NOT EXISTS branch_memory (
        id                  TEXT PRIMARY KEY,
        branch_hash         TEXT UNIQUE,
        phase               TEXT,
        n_patients          INTEGER,
        duration_weeks      INTEGER,
        dosage_level        TEXT,
        patient_selection   TEXT,
        control_arm         TEXT,
        drug_class          TEXT,
        prior_safety_data   TEXT,
        condition           TEXT,
        safety_score        REAL,
        speed_score         REAL,
        cost_score          REAL,
        recruitment_score   REAL,
        regulatory_score    REAL,
        timeline_score      REAL,
        negotiated_score    REAL,
        cmo_score           REAL,
        final_score         REAL,
        confidence_pct      REAL,
        confidence_breakdown TEXT,      -- JSON
        cmo_reasoning       TEXT,
        evidence_used       TEXT,       -- JSON list of nct_ids
        created_at          TEXT DEFAULT (datetime('now'))
    );

    CREATE TABLE IF NOT EXISTS regulatory_guidance (
        id                  TEXT PRIMARY KEY,
        indication_area     TEXT,
        phase               TEXT,
        guidance_type       TEXT,       -- 'endpoint', 'safety', 'design', 'statistical'
        guidance_text       TEXT,
        source              TEXT,
        year                INTEGER
    );

    CREATE INDEX IF NOT EXISTS idx_trials_condition  ON historical_trials(condition);
    CREATE INDEX IF NOT EXISTS idx_trials_phase      ON historical_trials(phase);
    CREATE INDEX IF NOT EXISTS idx_trials_drug_class ON historical_trials(drug_class);
    CREATE INDEX IF NOT EXISTS idx_memory_hash       ON branch_memory(branch_hash);
    CREATE INDEX IF NOT EXISTS idx_biology_drug      ON drug_biology(drug_name);
    CREATE INDEX IF NOT EXISTS idx_guidance_area     ON regulatory_guidance(indication_area);
    """)

    conn.commit()
    conn.close()
    print("DB initialized.")


if __name__ == "__main__":
    init_db()
