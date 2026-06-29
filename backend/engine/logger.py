"""
Structured logger — captures simulation events, evaluator scores,
retrieval results, LLM calls, MCTS stats into SQLite + JSON logs.

Access via GET /logs/latest or GET /logs/simulation/{sim_id}
"""
import json
import uuid
import os
import time
import logging
from datetime import datetime
from knowledge.db import get_conn

# Standard Python logger for console
logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(name)s — %(message)s",
    datefmt="%H:%M:%S",
)
logger = logging.getLogger("trialsim")


def init_log_tables():
    conn = get_conn()
    conn.executescript("""
    CREATE TABLE IF NOT EXISTS simulation_runs (
        sim_id          TEXT PRIMARY KEY,
        drug_name       TEXT,
        drug_class      TEXT,
        target_condition TEXT,
        prior_safety    TEXT,
        budget          REAL,
        sponsor_type    TEXT,
        iterations      INTEGER,
        started_at      TEXT,
        completed_at    TEXT,
        duration_secs   REAL,
        status          TEXT,   -- 'running', 'complete', 'error'
        total_nodes     INTEGER,
        killed_nodes    INTEGER,
        candidates_scored INTEGER,
        cache_hits      INTEGER,
        top_score       REAL,
        top_confidence  REAL,
        top_phase       TEXT,
        error_message   TEXT
    );

    CREATE TABLE IF NOT EXISTS simulation_events (
        id              TEXT PRIMARY KEY,
        sim_id          TEXT,
        event_type      TEXT,   -- 'mcts_progress', 'branch_killed', 'evaluator_result', 'llm_call', 'retrieval', 'cache_hit'
        timestamp       TEXT,
        elapsed_secs    REAL,
        payload         TEXT,   -- JSON
        FOREIGN KEY (sim_id) REFERENCES simulation_runs(sim_id)
    );

    CREATE TABLE IF NOT EXISTS evaluator_logs (
        id              TEXT PRIMARY KEY,
        sim_id          TEXT,
        branch_id       TEXT,
        phase           TEXT,
        n_patients      INTEGER,
        dosage_level    TEXT,
        duration_weeks  INTEGER,
        patient_selection TEXT,
        control_arm     TEXT,
        cost_score      REAL,
        recruitment_score REAL,
        safety_score    REAL,
        regulatory_score REAL,
        timeline_score  REAL,
        negotiated_score REAL,
        cmo_score       REAL,
        final_score     REAL,
        confidence_pct  REAL,
        n_similar_trials INTEGER,
        avg_similarity  REAL,
        evaluator_spread REAL,
        negotiation_outcome TEXT,
        cmo_reasoning   TEXT,
        from_cache      INTEGER,
        timestamp       TEXT
    );

    CREATE TABLE IF NOT EXISTS llm_calls (
        id              TEXT PRIMARY KEY,
        sim_id          TEXT,
        branch_id       TEXT,
        model           TEXT,
        prompt_length   INTEGER,
        response_length INTEGER,
        score_returned  REAL,
        latency_ms      INTEGER,
        success         INTEGER,
        error           TEXT,
        timestamp       TEXT
    );

    CREATE TABLE IF NOT EXISTS retrieval_logs (
        id              TEXT PRIMARY KEY,
        sim_id          TEXT,
        branch_id       TEXT,
        query_phase     TEXT,
        query_condition TEXT,
        n_trials_found  INTEGER,
        top_similarity  REAL,
        avg_similarity  REAL,
        nct_ids_found   TEXT,   -- JSON list
        has_drug_biology INTEGER,
        has_regulatory  INTEGER,
        timestamp       TEXT
    );

    CREATE INDEX IF NOT EXISTS idx_sim_events ON simulation_events(sim_id);
    CREATE INDEX IF NOT EXISTS idx_eval_sim   ON evaluator_logs(sim_id);
    CREATE INDEX IF NOT EXISTS idx_llm_sim    ON llm_calls(sim_id);
    CREATE INDEX IF NOT EXISTS idx_ret_sim    ON retrieval_logs(sim_id);
    """)
    conn.commit()
    conn.close()


class SimulationLogger:
    """
    Per-simulation logger. Create one per WebSocket session.
    Logs everything to SQLite + console.
    """

    def __init__(self, trial_input: dict, iterations: int):
        self.sim_id = str(uuid.uuid4())[:12]
        self.trial_input = trial_input
        self.iterations = iterations
        self.started_at = datetime.utcnow().isoformat()
        self.start_time = time.time()
        self.log = logging.getLogger(f"trialsim.sim.{self.sim_id}")

        self._init_run()
        self.log.info(f"[{self.sim_id}] Simulation started — {trial_input.get('drug_name')} for {trial_input.get('target_condition')}")

    def _init_run(self):
        conn = get_conn()
        conn.execute("""
            INSERT INTO simulation_runs
            (sim_id, drug_name, drug_class, target_condition, prior_safety,
             budget, sponsor_type, iterations, started_at, status)
            VALUES (?,?,?,?,?,?,?,?,?,?)
        """, (
            self.sim_id,
            self.trial_input.get("drug_name"),
            self.trial_input.get("drug_class"),
            self.trial_input.get("target_condition"),
            self.trial_input.get("prior_safety_data"),
            self.trial_input.get("budget_millions"),
            self.trial_input.get("sponsor_type"),
            self.iterations,
            self.started_at,
            "running",
        ))
        conn.commit()
        conn.close()

    def _elapsed(self) -> float:
        return round(time.time() - self.start_time, 3)

    def _log_event(self, event_type: str, payload: dict):
        conn = get_conn()
        try:
            conn.execute("""
                INSERT INTO simulation_events (id, sim_id, event_type, timestamp, elapsed_secs, payload)
                VALUES (?,?,?,?,?,?)
            """, (
                str(uuid.uuid4()), self.sim_id, event_type,
                datetime.utcnow().isoformat(), self._elapsed(),
                json.dumps(payload),
            ))
            conn.commit()
        except Exception as e:
            self.log.warning(f"Event log error: {e}")
        finally:
            conn.close()

    def log_mcts_progress(self, iteration: int, total: int, nodes: int, killed: int):
        if iteration % 100 == 0 or iteration == total:
            self.log.info(f"[{self.sim_id}] MCTS {iteration}/{total} — {nodes} nodes, {killed} killed")
            self._log_event("mcts_progress", {
                "iteration": iteration, "total": total,
                "nodes": nodes, "killed": killed,
                "elapsed": self._elapsed(),
            })

    def log_branch_killed(self, branch_id: str, reason: str, decisions: dict):
        self.log.debug(f"[{self.sim_id}] KILLED {branch_id}: {reason}")
        self._log_event("branch_killed", {
            "branch_id": branch_id, "reason": reason, "decisions": decisions
        })

    def log_retrieval(self, branch_id: str, branch: dict, similar_trials: list,
                      drug_biology: dict | None, regulatory: list):
        n = len(similar_trials)
        sims = [t.get("similarity_score", 0) for t in similar_trials]
        avg_sim = sum(sims) / len(sims) if sims else 0
        top_sim = max(sims) if sims else 0
        nct_ids = [t.get("nct_id") for t in similar_trials if t.get("nct_id")]

        self.log.info(
            f"[{self.sim_id}] RETRIEVAL {branch_id} — "
            f"{n} similar trials (avg sim: {avg_sim:.2f}), "
            f"bio: {'yes' if drug_biology else 'no'}, "
            f"regulatory: {len(regulatory)} entries"
        )

        conn = get_conn()
        try:
            conn.execute("""
                INSERT INTO retrieval_logs
                (id, sim_id, branch_id, query_phase, query_condition,
                 n_trials_found, top_similarity, avg_similarity, nct_ids_found,
                 has_drug_biology, has_regulatory, timestamp)
                VALUES (?,?,?,?,?,?,?,?,?,?,?,?)
            """, (
                str(uuid.uuid4()), self.sim_id, branch_id,
                branch.get("phase"), self.trial_input.get("target_condition"),
                n, round(top_sim, 3), round(avg_sim, 3),
                json.dumps(nct_ids),
                1 if drug_biology else 0,
                1 if regulatory else 0,
                datetime.utcnow().isoformat(),
            ))
            conn.commit()
        except Exception as e:
            self.log.warning(f"Retrieval log error: {e}")
        finally:
            conn.close()

    def log_evaluator_result(self, branch_id: str, branch: dict, scored: dict):
        import statistics
        scores = [
            scored.get("cost_score", 0),
            scored.get("recruitment_score", 0),
            scored.get("safety_score", 0),
            scored.get("regulatory_score", 0),
            scored.get("timeline_score", 0),
        ]
        spread = max(scores) - min(scores)
        avg_sim = scored.get("avg_similarity", 0)

        self.log.info(
            f"[{self.sim_id}] SCORED {branch_id} — "
            f"{branch.get('phase')} / {branch.get('n_patients')}pts / {branch.get('dosage_level')} — "
            f"final: {scored.get('final_score', 0):.3f} "
            f"confidence: {scored.get('confidence_pct', 0)}% "
            f"evaluator_spread: {spread:.2f} "
            f"{'[CACHE]' if scored.get('from_cache') else '[FRESH]'}"
        )

        conn = get_conn()
        try:
            conn.execute("""
                INSERT INTO evaluator_logs
                (id, sim_id, branch_id, phase, n_patients, dosage_level,
                 duration_weeks, patient_selection, control_arm,
                 cost_score, recruitment_score, safety_score, regulatory_score, timeline_score,
                 negotiated_score, cmo_score, final_score, confidence_pct,
                 n_similar_trials, avg_similarity, evaluator_spread,
                 negotiation_outcome, cmo_reasoning, from_cache, timestamp)
                VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)
            """, (
                str(uuid.uuid4()), self.sim_id, branch_id,
                branch.get("phase"), branch.get("n_patients"), branch.get("dosage_level"),
                branch.get("duration_weeks"), branch.get("patient_selection"), branch.get("control_arm"),
                scored.get("cost_score"), scored.get("recruitment_score"),
                scored.get("safety_score"), scored.get("regulatory_score"), scored.get("timeline_score"),
                scored.get("negotiated_score"), scored.get("cmo_score"),
                scored.get("final_score"), scored.get("confidence_pct"),
                scored.get("n_similar_trials", 0), round(avg_sim, 3), round(spread, 3),
                scored.get("negotiation_outcome"), scored.get("cmo_reasoning"),
                1 if scored.get("from_cache") else 0,
                datetime.utcnow().isoformat(),
            ))
            conn.commit()
        except Exception as e:
            self.log.warning(f"Evaluator log error: {e}")
        finally:
            conn.close()

    def log_llm_call(self, branch_id: str, prompt: str, response: str,
                     score: float, latency_ms: int, success: bool, error: str = None):
        status = "✓" if success else "✗"
        self.log.info(
            f"[{self.sim_id}] LLM {status} {branch_id} — "
            f"score: {score:.2f} latency: {latency_ms}ms "
            f"prompt: {len(prompt)}chars response: {len(response)}chars"
        )
        conn = get_conn()
        try:
            conn.execute("""
                INSERT INTO llm_calls
                (id, sim_id, branch_id, model, prompt_length, response_length,
                 score_returned, latency_ms, success, error, timestamp)
                VALUES (?,?,?,?,?,?,?,?,?,?,?)
            """, (
                str(uuid.uuid4()), self.sim_id, branch_id,
                os.environ.get("LLM_PROVIDER", "anthropic"),
                len(prompt), len(response), score, latency_ms,
                1 if success else 0, error,
                datetime.utcnow().isoformat(),
            ))
            conn.commit()
        except Exception as e:
            self.log.warning(f"LLM log error: {e}")
        finally:
            conn.close()

    def log_cache_hit(self, branch_id: str, confidence_pct: float):
        self.log.info(f"[{self.sim_id}] CACHE HIT {branch_id} — confidence: {confidence_pct}%")
        self._log_event("cache_hit", {"branch_id": branch_id, "confidence_pct": confidence_pct})

    def complete(self, total_nodes: int, killed: int, scored: int,
                 cache_hits: int, top_result: dict | None):
        duration = self._elapsed()
        self.log.info(
            f"[{self.sim_id}] COMPLETE — "
            f"{total_nodes} nodes, {killed} killed, {scored} scored, "
            f"{cache_hits} cache hits, {duration:.1f}s total"
        )
        if top_result:
            self.log.info(
                f"[{self.sim_id}] TOP RESULT — "
                f"{top_result.get('phase')} / {top_result.get('n_patients')}pts / "
                f"{top_result.get('dosage_level')} — "
                f"score: {top_result.get('final_score')} "
                f"confidence: {top_result.get('confidence_pct')}%"
            )

        conn = get_conn()
        try:
            conn.execute("""
                UPDATE simulation_runs SET
                    completed_at=?, duration_secs=?, status=?,
                    total_nodes=?, killed_nodes=?, candidates_scored=?,
                    cache_hits=?, top_score=?, top_confidence=?, top_phase=?
                WHERE sim_id=?
            """, (
                datetime.utcnow().isoformat(), duration, "complete",
                total_nodes, killed, scored, cache_hits,
                top_result.get("final_score") if top_result else None,
                top_result.get("confidence_pct") if top_result else None,
                top_result.get("phase") if top_result else None,
                self.sim_id,
            ))
            conn.commit()
        except Exception as e:
            self.log.warning(f"Complete log error: {e}")
        finally:
            conn.close()

    def error(self, message: str):
        self.log.error(f"[{self.sim_id}] ERROR — {message}")
        conn = get_conn()
        try:
            conn.execute(
                "UPDATE simulation_runs SET status=?, error_message=? WHERE sim_id=?",
                ("error", message, self.sim_id)
            )
            conn.commit()
        except Exception:
            pass
        finally:
            conn.close()