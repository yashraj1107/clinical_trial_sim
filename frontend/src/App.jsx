import React, { useState, useRef, useCallback } from "react";
import AgentFeed from "./components/AgentFeed";
import TreeViz from "./components/TreeViz";
import ResultsPanel from "./components/ResultsPanel";

const WS_URL = process.env.REACT_APP_WS_URL ||
  `ws://${window.location.host}/ws/simulate`;

const DRUG_PRESETS = [
  {
    label: "Oncology Biologic",
    drug_name: "Nexavitab",
    target_condition: "Non-small cell lung cancer",
    drug_class: "biologic",
    prior_safety_data: "moderate",
    budget_millions: 80,
    sponsor_type: "big_pharma",
  },
  {
    label: "Rare Disease Gene Therapy",
    drug_name: "Genavex-1",
    target_condition: "Spinal muscular atrophy",
    drug_class: "gene_therapy",
    prior_safety_data: "limited",
    budget_millions: 120,
    sponsor_type: "biotech",
  },
  {
    label: "CNS Small Molecule",
    drug_name: "Cortivane",
    target_condition: "Treatment-resistant depression",
    drug_class: "small_molecule",
    prior_safety_data: "strong",
    budget_millions: 45,
    sponsor_type: "academic",
  },
];

export default function App() {
  const [form, setForm]         = useState(DRUG_PRESETS[0]);
  const [events, setEvents]     = useState([]);
  const [results, setResults]   = useState(null);
  const [running, setRunning]   = useState(false);
  const [progress, setProgress] = useState(0);
  const [simMeta, setSimMeta]   = useState(null);
  const [selectedNode, setSelectedNode] = useState(null);
  const wsRef = useRef(null);

  const addEvent = useCallback((event, data) => {
    const now = new Date();
    const timestamp = `${String(now.getMinutes()).padStart(2, "0")}:${String(now.getSeconds()).padStart(2, "0")}.${String(now.getMilliseconds()).padStart(3, "0").slice(0, 2)}`;
    setEvents(prev => [...prev, { event, data, timestamp }]);

    if (event === "mcts_progress") setProgress(data.progress || 0);
    if (event === "status" && data.progress) setProgress(data.progress);
    if (event === "mcts_start") setSimMeta(prev => ({ ...prev, iterations: data.iterations, sim_id: data.sim_id }));
    if (event === "results") {
      setResults(data);
      setRunning(false);
      setProgress(100);
      setSimMeta(prev => ({
        ...prev,
        sim_id: data.sim_id,
        total_nodes: data.total_nodes,
        killed: data.total_killed,
        scored: data.total_scored,
        cache_hits: data.cache_hits,
      }));
    }
    if (event === "error") setRunning(false);
  }, []);

  const runSimulation = useCallback(() => {
    setEvents([]);
    setResults(null);
    setProgress(0);
    setSimMeta(null);
    setSelectedNode(null);
    setRunning(true);

    const ws = new WebSocket(WS_URL);
    wsRef.current = ws;

    ws.onopen = () => ws.send(JSON.stringify(form));
    ws.onmessage = (msg) => {
      try {
        const { event, data } = JSON.parse(msg.data);
        addEvent(event, data);
      } catch (e) { console.error("Parse error", e); }
    };
    ws.onerror = () => {
      addEvent("error", { message: "WebSocket connection failed. Is the backend running?" });
      setRunning(false);
    };
    ws.onclose = () => { if (running) setRunning(false); };
  }, [form, addEvent, running]);

  const stopSimulation = () => { wsRef.current?.close(); setRunning(false); };

  return (
    <div style={{ minHeight: "100vh", background: "#05050a", color: "#e2e8f0", fontFamily: "'Inter', system-ui, sans-serif" }}>

      {/* Header */}
      <div style={{
        borderBottom: "1px solid #0f0f1f", padding: "14px 28px",
        display: "flex", alignItems: "center", justifyContent: "space-between",
        background: "#07070e",
      }}>
        <div>
          <div style={{ fontSize: "16px", fontWeight: "700", letterSpacing: "-0.02em", color: "#fff" }}>
            <span style={{ color: "#a78bfa" }}>⬡</span> TrialSim
          </div>
          <div style={{ fontSize: "10px", color: "#3a3a5a", letterSpacing: "0.08em" }}>
            MULTI-AGENT CLINICAL TRIAL DESIGN ENGINE
          </div>
        </div>

        {/* Sim meta bar */}
        {simMeta && (
          <div style={{ display: "flex", gap: "16px", fontSize: "10px", fontFamily: "monospace" }}>
            {simMeta.sim_id && (
              <span style={{ color: "#3a3a5a" }}>
                SIM <span style={{ color: "#4a4a6a" }}>{simMeta.sim_id}</span>
              </span>
            )}
            {simMeta.total_nodes && (
              <>
                <span style={{ color: "#3a3a5a" }}>nodes <span style={{ color: "#a78bfa" }}>{simMeta.total_nodes}</span></span>
                <span style={{ color: "#3a3a5a" }}>killed <span style={{ color: "#f87171" }}>{simMeta.killed}</span></span>
                <span style={{ color: "#3a3a5a" }}>scored <span style={{ color: "#34d399" }}>{simMeta.scored}</span></span>
                <span style={{ color: "#3a3a5a" }}>cache <span style={{ color: "#60a5fa" }}>{simMeta.cache_hits}</span></span>
              </>
            )}
          </div>
        )}

        <div style={{ display: "flex", gap: "6px" }}>
          {["phase_1", "phase_2", "phase_3"].map(p => (
            <div key={p} style={{
              fontSize: "9px", fontFamily: "monospace",
              color: p === "phase_1" ? "#60a5fa" : p === "phase_2" ? "#a78bfa" : "#34d399",
              background: p === "phase_1" ? "#60a5fa18" : p === "phase_2" ? "#a78bfa18" : "#34d39918",
              border: `1px solid ${p === "phase_1" ? "#60a5fa30" : p === "phase_2" ? "#a78bfa30" : "#34d39930"}`,
              padding: "3px 7px", borderRadius: "4px",
            }}>
              {p.replace("_", " ").toUpperCase()}
            </div>
          ))}
        </div>
      </div>

      <div style={{ display: "grid", gridTemplateColumns: "300px 1fr", minHeight: "calc(100vh - 62px)" }}>

        {/* Left panel */}
        <div style={{ borderRight: "1px solid #0f0f1f", padding: "20px", display: "flex", flexDirection: "column", gap: "16px", overflowY: "auto" }}>

          {/* Presets */}
          <div>
            <div style={{ color: "#4a4a6a", fontSize: "9px", letterSpacing: "0.12em", marginBottom: "8px" }}>QUICK PRESETS</div>
            {DRUG_PRESETS.map(p => (
              <button key={p.label} onClick={() => setForm(p)} style={{
                display: "block", width: "100%",
                background: form.drug_name === p.drug_name ? "#1a1a2e" : "transparent",
                border: `1px solid ${form.drug_name === p.drug_name ? "#a78bfa40" : "#1a1a2e"}`,
                color: form.drug_name === p.drug_name ? "#a78bfa" : "#4a4a6a",
                padding: "7px 10px", borderRadius: "5px", cursor: "pointer",
                textAlign: "left", fontSize: "11px", marginBottom: "4px",
              }}>{p.label}</button>
            ))}
          </div>

          <div style={{ height: "1px", background: "#0f0f1f" }} />

          {/* Form */}
          <div style={{ display: "flex", flexDirection: "column", gap: "12px" }}>
            {[{ key: "drug_name", label: "DRUG NAME" }, { key: "target_condition", label: "TARGET CONDITION" }].map(f => (
              <div key={f.key}>
                <label style={{ color: "#4a4a6a", fontSize: "9px", letterSpacing: "0.1em", display: "block", marginBottom: "4px" }}>{f.label}</label>
                <input value={form[f.key]} onChange={e => setForm(p => ({ ...p, [f.key]: e.target.value }))}
                  style={{ width: "100%", background: "#0a0a0f", border: "1px solid #1e1e2e", borderRadius: "5px", padding: "7px 9px", color: "#e2e8f0", fontSize: "12px", outline: "none", boxSizing: "border-box" }} />
              </div>
            ))}

            {[
              { key: "drug_class", label: "DRUG CLASS", options: [["small_molecule", "Small Molecule"], ["biologic", "Biologic"], ["gene_therapy", "Gene Therapy"]] },
              { key: "prior_safety_data", label: "PRIOR SAFETY DATA", options: [["strong", "Strong"], ["moderate", "Moderate"], ["limited", "Limited"]] },
              { key: "sponsor_type", label: "SPONSOR TYPE", options: [["big_pharma", "Big Pharma"], ["biotech", "Biotech"], ["academic", "Academic"]] },
            ].map(f => (
              <div key={f.key}>
                <label style={{ color: "#4a4a6a", fontSize: "9px", letterSpacing: "0.1em", display: "block", marginBottom: "4px" }}>{f.label}</label>
                <select value={form[f.key]} onChange={e => setForm(p => ({ ...p, [f.key]: e.target.value }))}
                  style={{ width: "100%", background: "#0a0a0f", border: "1px solid #1e1e2e", borderRadius: "5px", padding: "7px 9px", color: "#e2e8f0", fontSize: "12px", outline: "none", boxSizing: "border-box" }}>
                  {f.options.map(([v, l]) => <option key={v} value={v}>{l}</option>)}
                </select>
              </div>
            ))}

            <div>
              <label style={{ color: "#4a4a6a", fontSize: "9px", letterSpacing: "0.1em", display: "block", marginBottom: "4px" }}>BUDGET (MILLIONS $)</label>
              <input type="number" value={form.budget_millions} onChange={e => setForm(p => ({ ...p, budget_millions: parseFloat(e.target.value) }))}
                style={{ width: "100%", background: "#0a0a0f", border: "1px solid #1e1e2e", borderRadius: "5px", padding: "7px 9px", color: "#e2e8f0", fontSize: "12px", outline: "none", boxSizing: "border-box" }} />
            </div>
          </div>

          <div style={{ height: "1px", background: "#0f0f1f" }} />

          <button onClick={running ? stopSimulation : runSimulation} style={{
            background: running ? "#1a0a0a" : "#1a0a2e",
            border: `1px solid ${running ? "#f8717140" : "#a78bfa40"}`,
            color: running ? "#f87171" : "#a78bfa",
            padding: "11px", borderRadius: "7px", cursor: "pointer",
            fontSize: "12px", fontWeight: "600", letterSpacing: "0.05em",
          }}>
            {running ? "⏹ STOP" : "▶ RUN SIMULATION"}
          </button>

          {/* Progress bar */}
          {(running || progress > 0) && (
            <div>
              <div style={{ height: "2px", background: "#1a1a2e", borderRadius: "1px", overflow: "hidden" }}>
                <div style={{
                  height: "100%", width: `${progress}%`,
                  background: progress === 100 ? "#34d399" : "linear-gradient(90deg, #a78bfa, #60a5fa)",
                  transition: "width 0.3s ease",
                }} />
              </div>
              <div style={{ color: "#3a3a5a", fontSize: "9px", textAlign: "center", marginTop: "3px", fontFamily: "monospace" }}>
                {progress === 100 ? "complete" : `${progress}%`}
              </div>
            </div>
          )}

          {/* Logs link */}
          <div style={{ marginTop: "auto", paddingTop: "8px", borderTop: "1px solid #0f0f1f" }}>
            <a href="http://localhost:8000/logs/simulations" target="_blank" rel="noreferrer"
              style={{ color: "#3a3a5a", fontSize: "9px", fontFamily: "monospace", textDecoration: "none" }}>
              → view simulation logs
            </a>
            {simMeta?.sim_id && (
              <a href={`http://localhost:8000/logs/simulation/${simMeta.sim_id}`} target="_blank" rel="noreferrer"
                style={{ display: "block", color: "#3a3a5a", fontSize: "9px", fontFamily: "monospace", textDecoration: "none", marginTop: "4px" }}>
                → this simulation detail
              </a>
            )}
          </div>
        </div>

        {/* Right panel */}
        <div style={{ padding: "20px", display: "flex", flexDirection: "column", gap: "16px", overflowY: "auto" }}>
          <TreeViz events={events} onNodeClick={setSelectedNode} />

          {/* Node detail overlay */}
          {selectedNode && (
            <div style={{
              background: "#0a0a0f", border: "1px solid #a78bfa30",
              borderRadius: "8px", padding: "14px",
            }}>
              <div style={{ display: "flex", justifyContent: "space-between", marginBottom: "8px" }}>
                <span style={{ color: "#a78bfa", fontSize: "10px", fontFamily: "monospace", letterSpacing: "0.08em" }}>
                  SELECTED NODE — {selectedNode.is_killed ? "KILLED" : `score ${selectedNode.avg_score?.toFixed(3)}`}
                </span>
                <button onClick={() => setSelectedNode(null)} style={{ background: "none", border: "none", color: "#3a3a5a", cursor: "pointer" }}>✕</button>
              </div>
              {selectedNode.is_killed && (
                <div style={{ color: "#f87171", fontSize: "11px", fontFamily: "monospace", marginBottom: "8px", background: "#1a0a0a", padding: "6px 8px", borderRadius: "4px" }}>
                  ✗ {selectedNode.kill_reason}
                </div>
              )}
              <div style={{ display: "flex", flexWrap: "wrap", gap: "8px" }}>
                {Object.entries(selectedNode.decisions || {})
                  .filter(([k]) => !["prior_safety_data", "drug_class"].includes(k))
                  .map(([k, v]) => (
                    <div key={k} style={{ fontSize: "10px", fontFamily: "monospace" }}>
                      <span style={{ color: "#3a3a5a" }}>{k}: </span>
                      <span style={{ color: "#a0aec0" }}>{v}</span>
                    </div>
                  ))}
                {!selectedNode.is_killed && (
                  <>
                    <div style={{ fontSize: "10px", fontFamily: "monospace" }}>
                      <span style={{ color: "#3a3a5a" }}>visits: </span>
                      <span style={{ color: "#a78bfa" }}>{selectedNode.visits}</span>
                    </div>
                    <div style={{ fontSize: "10px", fontFamily: "monospace" }}>
                      <span style={{ color: "#3a3a5a" }}>avg score: </span>
                      <span style={{ color: "#34d399" }}>{selectedNode.avg_score?.toFixed(3)}</span>
                    </div>
                  </>
                )}
              </div>
            </div>
          )}

          <div style={{ display: "grid", gridTemplateColumns: "1fr 1fr", gap: "16px" }}>
            <AgentFeed events={events} />
            <ResultsPanel results={results} />
          </div>
        </div>
      </div>
    </div>
  );
}