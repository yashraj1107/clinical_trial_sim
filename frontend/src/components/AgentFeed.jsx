import React, { useEffect, useRef, useState } from "react";

const EVAL_COLORS = {
  cost: "#34d399", recruitment: "#60a5fa",
  safety: "#f87171", regulatory: "#fbbf24", timeline: "#a78bfa",
};

const PHASE_COLORS = { phase_1: "#60a5fa", phase_2: "#a78bfa", phase_3: "#34d399" };

export default function AgentFeed({ events }) {
  const bottomRef = useRef(null);
  const [collapsed, setCollapsed] = useState({ mcts: false, scoring: false });

  useEffect(() => {
    bottomRef.current?.scrollIntoView({ behavior: "smooth" });
  }, [events.length]);

  // Group events into phases
  const mctsEvents = events.filter(e =>
    ["mcts_start", "mcts_progress", "branch_killed", "tree_data", "cache_stats"].includes(e.event)
  );
  const scoringEvents = events.filter(e =>
    ["agent_start", "agent_scored", "cache_hit", "status"].includes(e.event) &&
    ["scoring_branch", "scoring", "selecting", "complete"].includes(e.data?.phase || "")
  );
  const statusEvents = events.filter(e =>
    e.event === "status" && !["scoring_branch", "scoring", "selecting", "complete"].includes(e.data?.phase || "")
  );
  const resultEvent = events.find(e => e.event === "results");

  const mctsProgress = mctsEvents.filter(e => e.event === "mcts_progress");
  const latest = mctsProgress[mctsProgress.length - 1]?.data;
  const killedEvents = mctsEvents.filter(e => e.event === "branch_killed");

  return (
    <div style={{
      background: "#0a0a0f", border: "1px solid #1e1e2e", borderRadius: "8px",
      height: "520px", overflowY: "auto", padding: "12px",
      fontFamily: "'JetBrains Mono', 'Fira Code', monospace", fontSize: "11px",
    }}>
      <div style={{ color: "#4a4a6a", marginBottom: "10px", fontSize: "10px", letterSpacing: "0.1em" }}>
        AGENT ACTIVITY
      </div>

      {events.length === 0 && (
        <div style={{ color: "#1e1e2e", padding: "20px 0", textAlign: "center" }}>
          Waiting for simulation...
        </div>
      )}

      {/* Init status */}
      {statusEvents.slice(0, 2).map((ev, i) => (
        <StatusRow key={i} ev={ev} />
      ))}

      {/* MCTS Phase */}
      {mctsEvents.length > 0 && (
        <PhaseBlock
          title="MCTS EXPLORATION"
          color="#a78bfa"
          collapsed={collapsed.mcts}
          onToggle={() => setCollapsed(p => ({ ...p, mcts: !p.mcts }))}
          summary={latest ? `${latest.iteration}/${latest.total} iters · ${latest.tree_nodes} nodes · ${killedEvents.length} killed` : "running..."}
        >
          {/* Progress bar */}
          {latest && (
            <div style={{ padding: "4px 0 6px" }}>
              <div style={{ height: "3px", background: "#1a1a2e", borderRadius: "2px", overflow: "hidden" }}>
                <div style={{
                  height: "100%", width: `${latest.progress || 0}%`,
                  background: "linear-gradient(90deg, #a78bfa, #60a5fa)",
                  transition: "width 0.4s ease",
                }} />
              </div>
            </div>
          )}

          {/* Killed branches */}
          {killedEvents.length > 0 && (
            <div style={{ marginBottom: "6px" }}>
              <div style={{ color: "#f87171", fontSize: "9px", marginBottom: "3px", opacity: 0.7 }}>
                KILLED BRANCHES ({killedEvents.length})
              </div>
              {killedEvents.slice(-5).map((ev, i) => (
                <div key={i} style={{ color: "#f8717160", fontSize: "9px", padding: "1px 0" }}>
                  ✗ {(ev.data.reason || "").slice(0, 65)}
                </div>
              ))}
              {killedEvents.length > 5 && (
                <div style={{ color: "#3a3a5a", fontSize: "9px" }}>
                  +{killedEvents.length - 5} more
                </div>
              )}
            </div>
          )}
        </PhaseBlock>
      )}

      {/* Scoring Phase */}
      {scoringEvents.length > 0 && (
        <PhaseBlock
          title="AGENT SCORING"
          color="#fbbf24"
          collapsed={collapsed.scoring}
          onToggle={() => setCollapsed(p => ({ ...p, scoring: !p.scoring }))}
          summary={`${scoringEvents.filter(e => e.event === "agent_scored").length} scored`}
        >
          {events.filter(e => ["agent_start", "agent_scored", "cache_hit"].includes(e.event)).map((ev, i) => {
            if (ev.event === "cache_hit") {
              return (
                <div key={i} style={{ display: "flex", gap: "6px", padding: "3px 0", alignItems: "center" }}>
                  <span style={{ color: "#34d399" }}>⚡</span>
                  <span style={{ color: "#34d39980", fontSize: "10px" }}>
                    CACHE HIT — {ev.data.confidence_pct}% confidence
                  </span>
                </div>
              );
            }
            if (ev.event === "agent_start") {
              const b = ev.data.branch || {};
              const phase = b.phase || "";
              return (
                <div key={i} style={{ display: "flex", gap: "6px", padding: "3px 0", alignItems: "center" }}>
                  <span style={{ color: "#3a3a5a" }}>▶</span>
                  <span style={{ color: PHASE_COLORS[phase] || "#fff", fontSize: "9px" }}>
                    {phase.replace("_", " ").toUpperCase()}
                  </span>
                  <span style={{ color: "#3a3a5a", fontSize: "9px" }}>
                    {b.n_patients}pts · {b.dosage_level} dose
                  </span>
                </div>
              );
            }
            if (ev.event === "agent_scored") {
              return <ScoredBlock key={i} data={ev.data} />;
            }
            return null;
          })}
        </PhaseBlock>
      )}

      {/* Result summary */}
      {resultEvent && (
        <div style={{
          marginTop: "8px", background: "#0f0f1a", border: "1px solid #fbbf2430",
          borderRadius: "6px", padding: "10px",
        }}>
          <div style={{ color: "#fbbf24", fontSize: "10px", letterSpacing: "0.08em", marginBottom: "6px" }}>
            🏆 SIMULATION COMPLETE
          </div>
          <div style={{ display: "flex", gap: "16px", fontSize: "10px", color: "#4a4a6a" }}>
            <span>Top score: <span style={{ color: "#34d399" }}>{resultEvent.data.top?.[0]?.confidence_pct}%</span></span>
            <span>Nodes: <span style={{ color: "#a78bfa" }}>{resultEvent.data.total_nodes}</span></span>
            <span>Pruned: <span style={{ color: "#f87171" }}>{resultEvent.data.total_killed}</span></span>
            <span>Cache: <span style={{ color: "#60a5fa" }}>{resultEvent.data.cache_hits}</span></span>
          </div>
        </div>
      )}

      <div ref={bottomRef} />
    </div>
  );
}

function PhaseBlock({ title, color, collapsed, onToggle, summary, children }) {
  return (
    <div style={{ marginBottom: "8px" }}>
      <div
        onClick={onToggle}
        style={{
          display: "flex", justifyContent: "space-between", alignItems: "center",
          padding: "5px 8px", background: `${color}10`, border: `1px solid ${color}25`,
          borderRadius: "4px", cursor: "pointer", marginBottom: collapsed ? 0 : "6px",
        }}
      >
        <span style={{ color, fontSize: "9px", letterSpacing: "0.1em" }}>{title}</span>
        <div style={{ display: "flex", gap: "8px", alignItems: "center" }}>
          <span style={{ color: "#3a3a5a", fontSize: "9px" }}>{summary}</span>
          <span style={{ color: "#3a3a5a", fontSize: "10px" }}>{collapsed ? "▶" : "▼"}</span>
        </div>
      </div>
      {!collapsed && (
        <div style={{ paddingLeft: "8px" }}>
          {children}
        </div>
      )}
    </div>
  );
}

function ScoredBlock({ data }) {
  const evals = [
    { key: "cost",        label: "Cost" },
    { key: "recruitment", label: "Recruit" },
    { key: "safety",      label: "Safety" },
    { key: "regulatory",  label: "Reg." },
    { key: "timeline",    label: "Time" },
  ];

  const hasConflict = data.negotiation_outcome?.includes("dissents") ||
    data.negotiation_outcome?.includes("veto");

  return (
    <div style={{
      padding: "6px 8px", background: "#060609",
      border: `1px solid ${hasConflict ? "#f8717120" : "#1a1a2e"}`,
      borderRadius: "4px", marginBottom: "4px",
    }}>
      <div style={{ display: "flex", justifyContent: "space-between", marginBottom: "5px" }}>
        <span style={{ color: "#fbbf24", fontSize: "10px" }}>
          ★ {data.confidence_pct}% confidence
        </span>
        {data.n_similar_trials > 0 && (
          <span style={{ color: "#3a3a5a", fontSize: "9px" }}>
            {data.n_similar_trials} historical trials
          </span>
        )}
      </div>

      {/* Mini evaluator bars */}
      <div style={{ display: "flex", gap: "4px", marginBottom: "4px" }}>
        {evals.map(ev => (
          <div key={ev.key} style={{ flex: 1 }}>
            <div style={{ color: EVAL_COLORS[ev.key], fontSize: "7px", marginBottom: "1px", textAlign: "center" }}>
              {ev.label}
            </div>
            <div style={{ height: "3px", background: "#1a1a2e", borderRadius: "2px", overflow: "hidden" }}>
              <div style={{
                height: "100%",
                width: `${(data[ev.key] || 0) * 100}%`,
                background: EVAL_COLORS[ev.key],
                borderRadius: "2px",
                transition: "width 0.6s ease",
              }} />
            </div>
            <div style={{ color: EVAL_COLORS[ev.key], fontSize: "7px", textAlign: "center", marginTop: "1px" }}>
              {((data[ev.key] || 0) * 100).toFixed(0)}
            </div>
          </div>
        ))}
      </div>

      {/* Negotiation outcome */}
      {hasConflict ? (
        <div style={{
          fontSize: "9px", color: "#f87171", background: "#1a0a0a",
          padding: "2px 6px", borderRadius: "3px", borderLeft: "2px solid #f8717140",
        }}>
          ⚡ {(data.negotiation_outcome || "").slice(0, 70)}
        </div>
      ) : (
        <div style={{ fontSize: "9px", color: "#3a3a5a" }}>
          ⚖ {(data.negotiation_outcome || "").slice(0, 60)}
        </div>
      )}
    </div>
  );
}

function StatusRow({ ev }) {
  return (
    <div style={{
      display: "flex", gap: "8px", padding: "2px 0",
      borderBottom: "1px solid #0a0a12", alignItems: "flex-start",
    }}>
      <span style={{ color: "#60a5fa", minWidth: "12px" }}>⚙</span>
      <span style={{ color: "#2a2a4a", minWidth: "55px", fontSize: "9px" }}>{ev.timestamp}</span>
      <span style={{ color: "#4a4a6a", flex: 1, fontSize: "10px" }}>{ev.data?.message}</span>
    </div>
  );
}