import React, { useState, useEffect, useRef } from "react";

const PHASE_COLORS  = { phase_1: "#60a5fa", phase_2: "#a78bfa", phase_3: "#34d399" };
const DOSE_COLORS   = { low: "#34d399", medium: "#fbbf24", high: "#f87171" };
const EVAL_COLORS   = { cost: "#34d399", recruitment: "#60a5fa", safety: "#f87171", regulatory: "#fbbf24", timeline: "#a78bfa" };

export default function ResultsPanel({ results }) {
  const [expanded, setExpanded]   = useState(null);
  const [activeTab, setActiveTab] = useState({});
  const [visible, setVisible]     = useState([]);
  const prevTopRef                = useRef([]);

  // Progressive reveal — animate cards in one by one
  useEffect(() => {
    if (!results?.top) return;
    const top = results.top;
    if (top.length === prevTopRef.current.length) return;
    prevTopRef.current = top;
    setVisible([]);
    top.forEach((_, i) => {
      setTimeout(() => setVisible(v => [...v, i]), i * 180);
    });
  }, [results]);

  if (!results) return (
    <div style={{
      background: "#0a0a0f", border: "1px solid #1e1e2e", borderRadius: "8px",
      padding: "40px", textAlign: "center", color: "#2a2a4a",
      fontFamily: "monospace", fontSize: "12px", height: "460px",
      display: "flex", alignItems: "center", justifyContent: "center",
    }}>
      <div>
        <div style={{ fontSize: "24px", marginBottom: "8px", opacity: 0.3 }}>◈</div>
        <div>Results appear after simulation</div>
      </div>
    </div>
  );

  const { top, total_nodes, total_killed, total_scored, iterations, cache_hits } = results;

  return (
    <div style={{ display: "flex", flexDirection: "column", gap: "10px", height: "460px", overflowY: "auto" }}>

      {/* Stats row */}
      <div style={{ display: "grid", gridTemplateColumns: "repeat(4, 1fr)", gap: "6px" }}>
        {[
          { label: "Iterations", value: iterations,    color: "#a78bfa" },
          { label: "Nodes",      value: total_nodes,   color: "#60a5fa" },
          { label: "Killed",     value: total_killed,  color: "#f87171" },
          { label: "Cache",      value: cache_hits||0, color: "#34d399" },
        ].map(s => (
          <div key={s.label} style={{
            background: "#0a0a0f", border: "1px solid #1e1e2e",
            borderRadius: "5px", padding: "8px", textAlign: "center",
          }}>
            <div style={{ color: s.color, fontSize: "18px", fontWeight: "700", fontFamily: "monospace" }}>{s.value}</div>
            <div style={{ color: "#3a3a5a", fontSize: "9px", letterSpacing: "0.06em" }}>{s.label}</div>
          </div>
        ))}
      </div>

      <div style={{ color: "#4a4a6a", fontSize: "9px", letterSpacing: "0.1em", fontFamily: "monospace" }}>TOP TRIAL DESIGNS</div>

      {top.map((branch, i) => {
        const isVisible  = visible.includes(i);
        const isExpanded = expanded === i;
        const tab        = activeTab[i] || "evaluators";
        const phaseColor = PHASE_COLORS[branch.phase] || "#fff";

        return (
          <div key={branch.id || i} style={{
            background: "#0a0a0f",
            border: `1px solid ${i === 0 ? "#fbbf24" : "#1e1e2e"}`,
            borderRadius: "7px", padding: "12px",
            opacity: isVisible ? 1 : 0,
            transform: isVisible ? "translateY(0)" : "translateY(8px)",
            transition: "opacity 0.3s ease, transform 0.3s ease",
          }}>

            {/* Header — click to expand */}
            <div onClick={() => setExpanded(isExpanded ? null : i)} style={{ cursor: "pointer" }}>
              <div style={{ display: "flex", alignItems: "center", gap: "8px", marginBottom: "8px" }}>
                <RankBadge rank={i} />
                <div style={{ flex: 1, display: "flex", gap: "4px", flexWrap: "wrap" }}>
                  <Tag color={phaseColor}>{branch.phase?.replace("_", " ").toUpperCase()}</Tag>
                  <Tag color="#fff">{branch.n_patients} pts</Tag>
                  <Tag color={DOSE_COLORS[branch.dosage_level]}>{branch.dosage_level}</Tag>
                  <Tag color="#94a3b8">{branch.duration_weeks}wk</Tag>
                  <Tag color="#94a3b8">{branch.patient_selection?.replace(/_/g, " ")}</Tag>
                  {branch.from_cache && <Tag color="#34d399">⚡ cached</Tag>}
                </div>
                <ConfidenceRing pct={branch.confidence_pct} rank={i} />
              </div>

              {/* 5 evaluator bars */}
              <EvalBars branch={branch} />

              {/* Negotiation pill */}
              <div style={{
                fontSize: "9px", color: "#4a4a6a", fontFamily: "monospace",
                background: "#0f0f1a", padding: "3px 7px", borderRadius: "3px",
                borderLeft: `2px solid ${hasConflict(branch) ? "#f8717130" : "#a78bfa20"}`,
                display: "flex", justifyContent: "space-between", marginTop: "6px",
              }}>
                <span style={{ color: hasConflict(branch) ? "#f8717180" : "#3a3a5a" }}>
                  {hasConflict(branch) ? "⚡ " : "⚖ "}
                  {(branch.negotiation_outcome || "").slice(0, 72)}
                  {(branch.negotiation_outcome || "").length > 72 ? "..." : ""}
                </span>
                <span style={{ color: "#2a2a4a", marginLeft: "8px" }}>{isExpanded ? "▲" : "▼"}</span>
              </div>
            </div>

            {/* Expanded tabs */}
            {isExpanded && (
              <div style={{ marginTop: "10px", borderTop: "1px solid #1a1a2e", paddingTop: "10px" }}>
                <div style={{ display: "flex", gap: "3px", marginBottom: "10px" }}>
                  {["evaluators", "evidence", "confidence", "cmo"].map(t => (
                    <button key={t} onClick={() => setActiveTab(p => ({ ...p, [i]: t }))} style={{
                      background: tab === t ? "#1a1a2e" : "transparent",
                      border: `1px solid ${tab === t ? "#a78bfa40" : "#1a1a2e"}`,
                      color: tab === t ? "#a78bfa" : "#3a3a5a",
                      padding: "2px 9px", borderRadius: "3px", cursor: "pointer",
                      fontSize: "8px", fontFamily: "monospace", letterSpacing: "0.06em",
                    }}>{t.toUpperCase()}</button>
                  ))}
                </div>

                {tab === "evaluators" && <EvalTab branch={branch} />}
                {tab === "evidence"   && <EvidenceTab branch={branch} />}
                {tab === "confidence" && <ConfidenceTab branch={branch} />}
                {tab === "cmo"        && <CmoTab branch={branch} />}
              </div>
            )}
          </div>
        );
      })}
    </div>
  );
}

function hasConflict(branch) {
  return (branch.negotiation_outcome || "").includes("dissents") ||
    (branch.negotiation_outcome || "").includes("veto");
}

function EvalBars({ branch }) {
  const evals = [
    { key: "cost_score",        label: "Cost" },
    { key: "recruitment_score", label: "Recruit" },
    { key: "safety_score",      label: "Safety" },
    { key: "regulatory_score",  label: "Reg." },
    { key: "timeline_score",    label: "Time" },
  ];
  return (
    <div style={{ display: "flex", flexDirection: "column", gap: "2px" }}>
      {evals.map(ev => {
        const color = EVAL_COLORS[ev.key.replace("_score", "")];
        const val   = branch[ev.key] || 0;
        return (
          <div key={ev.key} style={{ display: "flex", alignItems: "center", gap: "6px" }}>
            <span style={{ color, fontSize: "8px", minWidth: "42px", fontFamily: "monospace" }}>{ev.label}</span>
            <div style={{ flex: 1, height: "3px", background: "#1a1a2e", borderRadius: "2px", overflow: "hidden" }}>
              <div style={{ height: "100%", width: `${val * 100}%`, background: color, borderRadius: "2px", transition: "width 0.5s ease" }} />
            </div>
            <span style={{ color, fontSize: "8px", minWidth: "24px", fontFamily: "monospace", textAlign: "right" }}>
              {(val * 100).toFixed(0)}%
            </span>
          </div>
        );
      })}
    </div>
  );
}

function EvalTab({ branch }) {
  const evals = [
    { key: "cost",        label: "COST",        notesKey: "cost_notes" },
    { key: "recruitment", label: "RECRUITMENT",  notesKey: "recruitment_notes" },
    { key: "safety",      label: "SAFETY",       notesKey: "safety_notes" },
    { key: "regulatory",  label: "REGULATORY",   notesKey: "regulatory_notes" },
    { key: "timeline",    label: "TIMELINE",     notesKey: "timeline_notes" },
  ];
  return (
    <div style={{ display: "flex", flexDirection: "column", gap: "8px" }}>
      {evals.map(ev => {
        const notes = branch[ev.notesKey] || [];
        const score = branch[`${ev.key}_score`] || 0;
        if (!notes.length) return null;
        return (
          <div key={ev.key}>
            <div style={{ color: EVAL_COLORS[ev.key], fontSize: "8px", letterSpacing: "0.08em", marginBottom: "3px" }}>
              {ev.label} — {(score * 100).toFixed(0)}%
            </div>
            {notes.map((note, j) => (
              <div key={j} style={{ color: "#5a5a7a", fontSize: "9px", fontFamily: "monospace", padding: "1px 0" }}>
                → {note}
              </div>
            ))}
          </div>
        );
      })}
    </div>
  );
}

function EvidenceTab({ branch }) {
  return (
    <div style={{ display: "flex", flexDirection: "column", gap: "10px" }}>
      {branch.drug_biology && (
        <div>
          <div style={{ color: "#60a5fa", fontSize: "8px", letterSpacing: "0.08em", marginBottom: "4px" }}>DRUG BIOLOGY</div>
          {[
            ["Mechanism", branch.drug_biology.mechanism_of_action],
            ["Pathway",   branch.drug_biology.target_pathway],
            ["Biomarker", branch.drug_biology.biomarker],
            ["PK",        branch.drug_biology.pk_distribution],
            ["Status",    branch.drug_biology.approval_status],
          ].filter(([, v]) => v).map(([k, v]) => (
            <div key={k} style={{ fontSize: "9px", fontFamily: "monospace", padding: "1px 0" }}>
              <span style={{ color: "#3a3a5a" }}>{k}: </span>
              <span style={{ color: "#8a8aaa" }}>{String(v).slice(0, 80)}</span>
            </div>
          ))}
          {branch.drug_biology.known_toxicities?.length > 0 && (
            <div style={{ fontSize: "9px", fontFamily: "monospace", marginTop: "3px" }}>
              <span style={{ color: "#f87171" }}>Toxicities: </span>
              <span style={{ color: "#8a8aaa" }}>{(branch.drug_biology.known_toxicities || []).join(", ")}</span>
            </div>
          )}
        </div>
      )}

      {branch.similar_trials?.length > 0 && (
        <div>
          <div style={{ color: "#fbbf24", fontSize: "8px", letterSpacing: "0.08em", marginBottom: "4px" }}>
            SIMILAR TRIALS ({branch.n_similar_trials})
          </div>
          {branch.similar_trials.map((t, j) => (
            <div key={j} style={{ background: "#060609", padding: "5px 7px", borderRadius: "4px", marginBottom: "3px", borderLeft: "2px solid #fbbf2420" }}>
              <div style={{ display: "flex", justifyContent: "space-between" }}>
                <span style={{ color: "#fbbf24", fontSize: "9px", fontFamily: "monospace" }}>{t.nct_id}</span>
                <span style={{ color: "#3a3a5a", fontSize: "8px" }}>sim: {t.similarity_score?.toFixed(2)}</span>
              </div>
              <div style={{ color: "#5a5a7a", fontSize: "8px", marginTop: "1px" }}>
                {t.condition} | {t.phase} | {t.n_patients}pts | {t.duration_weeks}wk |
                <span style={{ color: t.outcome === "success" ? "#34d399" : t.outcome === "terminated" ? "#f87171" : "#fbbf24", marginLeft: "4px" }}>
                  {t.outcome}
                </span>
              </div>
            </div>
          ))}
        </div>
      )}

      {branch.regulatory_guidance?.length > 0 && (
        <div>
          <div style={{ color: "#a78bfa", fontSize: "8px", letterSpacing: "0.08em", marginBottom: "4px" }}>FDA GUIDANCE</div>
          {branch.regulatory_guidance.slice(0, 2).map((g, j) => (
            <div key={j} style={{ background: "#060609", padding: "5px 7px", borderRadius: "4px", marginBottom: "3px", borderLeft: "2px solid #a78bfa20" }}>
              <div style={{ color: "#a78bfa", fontSize: "8px" }}>[{g.guidance_type?.toUpperCase()}] {g.source?.slice(0, 50)}</div>
              <div style={{ color: "#5a5a7a", fontSize: "8px", lineHeight: "1.4", marginTop: "2px" }}>{g.guidance_text?.slice(0, 150)}...</div>
            </div>
          ))}
        </div>
      )}
    </div>
  );
}

function ConfidenceTab({ branch }) {
  const cb = branch.confidence_breakdown || {};
  return (
    <div>
      <div style={{ color: "#4a4a6a", fontSize: "8px", letterSpacing: "0.08em", marginBottom: "8px" }}>
        CONFIDENCE: {branch.confidence_pct}% — how much to trust this score
      </div>
      {[
        { label: "Evidence coverage",  val: cb.evidence_confidence,  color: "#fbbf24" },
        { label: "Evaluator agreement",val: cb.agreement_confidence, color: "#34d399" },
        { label: "Score stability",    val: cb.stability_confidence, color: "#60a5fa" },
      ].map(c => (
        <div key={c.label} style={{ display: "flex", alignItems: "center", gap: "8px", marginBottom: "5px" }}>
          <span style={{ color: c.color, fontSize: "8px", minWidth: "110px", fontFamily: "monospace" }}>{c.label}</span>
          <div style={{ flex: 1, height: "4px", background: "#1a1a2e", borderRadius: "2px", overflow: "hidden" }}>
            <div style={{ height: "100%", width: `${c.val || 0}%`, background: c.color }} />
          </div>
          <span style={{ color: c.color, fontSize: "8px", minWidth: "28px", fontFamily: "monospace" }}>{(c.val || 0).toFixed(0)}%</span>
        </div>
      ))}
      <div style={{ color: "#5a5a7a", fontSize: "9px", lineHeight: "1.6", background: "#060609", padding: "7px 8px", borderRadius: "4px", borderLeft: "2px solid #fbbf2420", marginTop: "8px" }}>
        {cb.explanation}
      </div>
      <div style={{ display: "flex", gap: "14px", marginTop: "8px", fontSize: "8px", color: "#3a3a5a", fontFamily: "monospace" }}>
        <span>trials: <span style={{ color: "#fbbf24" }}>{cb.n_similar_trials}</span></span>
        <span>avg sim: <span style={{ color: "#60a5fa" }}>{cb.avg_similarity?.toFixed(2)}</span></span>
        <span>eval σ: <span style={{ color: "#a78bfa" }}>{cb.evaluator_std?.toFixed(2)}</span></span>
      </div>
    </div>
  );
}

function CmoTab({ branch }) {
  return (
    <div>
      <div style={{ color: "#fbbf24", fontSize: "8px", letterSpacing: "0.08em", marginBottom: "8px" }}>
        CMO JUDGMENT — {((branch.cmo_score || 0) * 100).toFixed(0)}%
      </div>
      <div style={{ color: "#9a9ab0", fontSize: "10px", lineHeight: "1.7", background: "#060609", padding: "10px", borderRadius: "4px", borderLeft: "2px solid #fbbf24" }}>
        {branch.cmo_reasoning}
      </div>
      <div style={{ display: "flex", gap: "14px", marginTop: "8px", fontSize: "8px", color: "#3a3a5a", fontFamily: "monospace" }}>
        <span>MCTS visits: <span style={{ color: "#a78bfa" }}>{branch.mcts_visits}</span></span>
        <span>heuristic: <span style={{ color: "#60a5fa" }}>{((branch.mcts_avg_score || 0) * 100).toFixed(0)}%</span></span>
        <span>negotiated: <span style={{ color: "#34d399" }}>{((branch.negotiated_score || 0) * 100).toFixed(0)}%</span></span>
        <span>CMO: <span style={{ color: "#fbbf24" }}>{((branch.cmo_score || 0) * 100).toFixed(0)}%</span></span>
      </div>
    </div>
  );
}

function RankBadge({ rank }) {
  return (
    <div style={{
      width: "24px", height: "24px", borderRadius: "50%",
      background: rank === 0 ? "#fbbf24" : "#1e1e2e",
      color: rank === 0 ? "#000" : "#4a4a6a",
      display: "flex", alignItems: "center", justifyContent: "center",
      fontSize: "10px", fontWeight: "700", fontFamily: "monospace", flexShrink: 0,
    }}>#{rank + 1}</div>
  );
}

function Tag({ color, children }) {
  return (
    <span style={{
      background: `${color}15`, border: `1px solid ${color}35`, color,
      padding: "1px 6px", borderRadius: "3px", fontSize: "8px",
      fontFamily: "monospace", letterSpacing: "0.04em",
    }}>{children}</span>
  );
}

function ConfidenceRing({ pct, rank }) {
  const color = rank === 0 ? "#fbbf24" : (pct||0) > 70 ? "#34d399" : (pct||0) > 40 ? "#a78bfa" : "#f87171";
  const r = 14, stroke = 3;
  const circ = 2 * Math.PI * r;
  const filled = circ * ((pct || 0) / 100);
  return (
    <div style={{ position: "relative", width: "38px", height: "38px", flexShrink: 0 }}>
      <svg width="38" height="38" style={{ transform: "rotate(-90deg)" }}>
        <circle cx="19" cy="19" r={r} fill="none" stroke="#1a1a2e" strokeWidth={stroke} />
        <circle cx="19" cy="19" r={r} fill="none" stroke={color} strokeWidth={stroke}
          strokeDasharray={`${filled} ${circ - filled}`} strokeLinecap="round"
          style={{ transition: "stroke-dasharray 0.6s ease" }} />
      </svg>
      <div style={{
        position: "absolute", inset: 0, display: "flex", alignItems: "center", justifyContent: "center",
        color, fontSize: "8px", fontWeight: "700", fontFamily: "monospace",
      }}>{pct}%</div>
    </div>
  );
}