import json
import os
from fastapi import FastAPI, WebSocket, WebSocketDisconnect
from fastapi.middleware.cors import CORSMiddleware
from models.schemas import TrialInput
from engine.simulator import run_simulation
from engine.logger import init_log_tables
from knowledge.db import init_db, get_conn

app = FastAPI(title="Clinical Trial Simulation Engine")

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_methods=["*"],
    allow_headers=["*"],
)


@app.on_event("startup")
async def startup():
    init_db()
    init_log_tables()


@app.get("/health")
async def health():
    conn = get_conn()
    trial_count  = conn.execute("SELECT COUNT(*) FROM historical_trials").fetchone()[0]
    bio_count    = conn.execute("SELECT COUNT(*) FROM drug_biology").fetchone()[0]
    cache_count  = conn.execute("SELECT COUNT(*) FROM branch_memory").fetchone()[0]
    sim_count    = conn.execute("SELECT COUNT(*) FROM simulation_runs").fetchone()[0]
    conn.close()
    return {
        "status": "ok",
        "knowledge_base": {
            "historical_trials": trial_count,
            "drug_biology": bio_count,
            "cached_branches": cache_count,
        },
        "simulations_run": sim_count,
    }


@app.get("/logs/simulations")
async def list_simulations(limit: int = 20):
    conn = get_conn()
    rows = conn.execute("""
        SELECT sim_id, drug_name, drug_class, target_condition,
               prior_safety, budget, sponsor_type, iterations,
               started_at, completed_at, duration_secs, status,
               total_nodes, killed_nodes, candidates_scored, cache_hits,
               top_score, top_confidence, top_phase, error_message
        FROM simulation_runs
        ORDER BY started_at DESC
        LIMIT ?
    """, (limit,)).fetchall()
    conn.close()
    return {"simulations": [dict(r) for r in rows]}


@app.get("/logs/simulation/{sim_id}")
async def get_simulation(sim_id: str):
    conn = get_conn()

    run = conn.execute(
        "SELECT * FROM simulation_runs WHERE sim_id=?", (sim_id,)
    ).fetchone()
    if not run:
        return {"error": "Simulation not found"}

    evaluators = conn.execute("""
        SELECT branch_id, phase, n_patients, dosage_level, duration_weeks,
               patient_selection, control_arm, cost_score, recruitment_score,
               safety_score, regulatory_score, timeline_score, negotiated_score,
               cmo_score, final_score, confidence_pct, n_similar_trials,
               avg_similarity, evaluator_spread, negotiation_outcome,
               cmo_reasoning, from_cache, timestamp
        FROM evaluator_logs WHERE sim_id=?
        ORDER BY final_score DESC
    """, (sim_id,)).fetchall()

    llm_calls = conn.execute("""
        SELECT branch_id, model, prompt_length, response_length,
               score_returned, latency_ms, success, error, timestamp
        FROM llm_calls WHERE sim_id=?
        ORDER BY timestamp
    """, (sim_id,)).fetchall()

    retrievals = conn.execute("""
        SELECT branch_id, query_phase, query_condition, n_trials_found,
               top_similarity, avg_similarity, nct_ids_found,
               has_drug_biology, has_regulatory, timestamp
        FROM retrieval_logs WHERE sim_id=?
        ORDER BY timestamp
    """, (sim_id,)).fetchall()

    events = conn.execute("""
        SELECT event_type, timestamp, elapsed_secs, payload
        FROM simulation_events WHERE sim_id=?
        ORDER BY timestamp
        LIMIT 100
    """, (sim_id,)).fetchall()

    conn.close()

    return {
        "run": dict(run),
        "evaluator_results": [dict(r) for r in evaluators],
        "llm_calls": [dict(r) for r in llm_calls],
        "retrievals": [dict(r) for r in retrievals],
        "events": [dict(r) for r in events],
    }


@app.get("/logs/latest")
async def latest_simulation():
    conn = get_conn()
    row = conn.execute(
        "SELECT sim_id FROM simulation_runs ORDER BY started_at DESC LIMIT 1"
    ).fetchone()
    conn.close()
    if not row:
        return {"error": "No simulations run yet"}
    from fastapi.responses import RedirectResponse
    return RedirectResponse(url=f"/logs/simulation/{row['sim_id']}")


@app.get("/logs/stats")
async def log_stats():
    conn = get_conn()

    total_sims = conn.execute("SELECT COUNT(*) FROM simulation_runs").fetchone()[0]
    complete   = conn.execute("SELECT COUNT(*) FROM simulation_runs WHERE status='complete'").fetchone()[0]
    avg_dur    = conn.execute("SELECT AVG(duration_secs) FROM simulation_runs WHERE status='complete'").fetchone()[0]
    avg_nodes  = conn.execute("SELECT AVG(total_nodes) FROM simulation_runs WHERE status='complete'").fetchone()[0]
    avg_killed = conn.execute("SELECT AVG(killed_nodes) FROM simulation_runs WHERE status='complete'").fetchone()[0]

    llm_total  = conn.execute("SELECT COUNT(*) FROM llm_calls").fetchone()[0]
    llm_ok     = conn.execute("SELECT COUNT(*) FROM llm_calls WHERE success=1").fetchone()[0]
    avg_lat    = conn.execute("SELECT AVG(latency_ms) FROM llm_calls WHERE success=1").fetchone()[0]

    top_phases = conn.execute("""
        SELECT top_phase, COUNT(*) as cnt
        FROM simulation_runs WHERE top_phase IS NOT NULL
        GROUP BY top_phase ORDER BY cnt DESC
    """).fetchall()

    avg_scores_by_phase = conn.execute("""
        SELECT phase, AVG(final_score), AVG(confidence_pct), COUNT(*)
        FROM evaluator_logs
        GROUP BY phase
    """).fetchall()

    conn.close()

    return {
        "simulations": {
            "total": total_sims,
            "complete": complete,
            "avg_duration_secs": round(avg_dur or 0, 1),
            "avg_nodes": round(avg_nodes or 0),
            "avg_killed_pct": round((avg_killed or 0) / (avg_nodes or 1) * 100, 1),
        },
        "llm": {
            "total_calls": llm_total,
            "success_rate": round((llm_ok / llm_total * 100) if llm_total else 0, 1),
            "avg_latency_ms": round(avg_lat or 0),
        },
        "top_phases": [{"phase": r[0], "count": r[1]} for r in top_phases],
        "scores_by_phase": [
            {"phase": r[0], "avg_score": round(r[1] or 0, 3),
             "avg_confidence": round(r[2] or 0, 1), "count": r[3]}
            for r in avg_scores_by_phase
        ],
    }


@app.websocket("/ws/simulate")
async def simulate_ws(websocket: WebSocket):
    await websocket.accept()
    try:
        raw = await websocket.receive_text()
        data = json.loads(raw)
        trial_input = TrialInput(**data)
        iterations = int(os.environ.get("MCTS_ITERATIONS", 500))

        async def emit(event_type: str, payload: dict):
            await websocket.send_text(json.dumps({
                "event": event_type,
                "data": payload,
            }))

        await run_simulation(trial_input.model_dump(), emit, iterations=iterations)

    except WebSocketDisconnect:
        pass
    except Exception as e:
        try:
            await websocket.send_text(json.dumps({
                "event": "error",
                "data": {"message": str(e)},
            }))
        except:
            pass


if __name__ == "__main__":
    import uvicorn
    uvicorn.run("main:app", host="0.0.0.0", port=8000, reload=True)