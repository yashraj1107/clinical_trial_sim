import React, { useEffect, useRef, useState, useCallback } from "react";
import * as d3 from "d3";

const PHASE_COLORS = { phase_1: "#60a5fa", phase_2: "#a78bfa", phase_3: "#34d399" };

export default function TreeViz({ events, onNodeClick }) {
  const svgRef = useRef(null);
  const animFrameRef = useRef(null);
  const [nodeCount, setNodeCount] = useState(0);
  const [killedCount, setKilledCount] = useState(0);
  const [selectedNode, setSelectedNode] = useState(null);
  const [liveNodes, setLiveNodes] = useState([]);
  const nodesMapRef = useRef({});

  // Accumulate nodes live from events
  useEffect(() => {
    const killed = events.filter(e => e.event === "branch_killed");
    const progress = events.filter(e => e.event === "mcts_progress");
    const latestProgress = progress[progress.length - 1];

    setKilledCount(killed.length);
    if (latestProgress) setNodeCount(latestProgress.data.tree_nodes);

    // Build live node map from events
    const map = { ...nodesMapRef.current };

    killed.forEach(e => {
      map[e.data.id] = {
        id: e.data.id,
        parent_id: e.data.parent_id,
        is_killed: true,
        kill_reason: e.data.reason,
        decisions: e.data.decisions || {},
        visits: 0,
        avg_score: 0,
        decision_key: null,
        decision_value: null,
      };
    });

    const treeData = events.findLast ? events.findLast(e => e.event === "tree_data")
      : [...events].reverse().find(e => e.event === "tree_data");

    if (treeData) {
      treeData.data.nodes.forEach(n => { map[n.id] = n; });
    }

    nodesMapRef.current = map;
    setLiveNodes(Object.values(map));
  }, [events.length]);

  const renderTree = useCallback(() => {
    const nodes = liveNodes;
    if (!svgRef.current || nodes.length === 0) return;

    const container = svgRef.current.parentElement;
    const width = container?.clientWidth || 800;
    const height = 400;

    const svg = d3.select(svgRef.current);
    svg.attr("viewBox", `0 0 ${width} ${height}`);

    // Build hierarchy
    const nodeMap = {};
    nodes.forEach(n => { nodeMap[n.id] = { ...n, children: [] }; });
    const roots = [];
    nodes.forEach(n => {
      if (n.parent_id && nodeMap[n.parent_id]) {
        nodeMap[n.parent_id].children.push(nodeMap[n.id]);
      } else if (!n.parent_id) {
        roots.push(nodeMap[n.id]);
      }
    });

    if (roots.length === 0) return;
    const rootData = roots[0];

    const root = d3.hierarchy(rootData, d => d.children);
    const treeLayout = d3.tree()
      .size([width - 60, height - 80])
      .separation((a, b) => a.parent === b.parent ? 1 : 1.5);
    treeLayout(root);

    // Links
    const links = svg.selectAll(".link").data(root.links(), d => `${d.source.data.id}-${d.target.data.id}`);
    links.enter().append("path")
      .attr("class", "link")
      .attr("fill", "none")
      .attr("stroke-opacity", 0)
      .attr("d", d3.linkVertical().x(d => d.x + 30).y(d => d.y + 40))
      .merge(links)
      .transition().duration(300)
      .attr("stroke", d => d.target.data.is_killed ? "#f8717115" : "#ffffff08")
      .attr("stroke-width", 0.8)
      .attr("stroke-opacity", 1)
      .attr("d", d3.linkVertical().x(d => d.x + 30).y(d => d.y + 40));
    links.exit().remove();

    // Nodes
    const nodeColor = d => {
      if (d.data.is_killed) return "#f87171";
      const s = d.data.avg_score || 0;
      if (s >= 0.75) return "#34d399";
      if (s >= 0.55) return "#fbbf24";
      if (s >= 0.35) return "#a78bfa";
      return "#3a3a5a";
    };

    const nodeRadius = d => {
      if (d.depth === 0) return 7;
      const v = d.data.visits || 0;
      return Math.min(7, Math.max(2, 2 + v * 0.4));
    };

    const nodeGroups = svg.selectAll(".node-g").data(root.descendants(), d => d.data.id);

    const enterGroups = nodeGroups.enter()
      .append("g")
      .attr("class", "node-g")
      .attr("transform", d => `translate(${(d.x || 0) + 30}, ${(d.y || 0) + 40})`)
      .style("cursor", "pointer")
      .on("click", (event, d) => {
        event.stopPropagation();
        setSelectedNode(d.data);
        if (onNodeClick) onNodeClick(d.data);
      });

    enterGroups.append("circle")
      .attr("r", 0)
      .attr("fill", nodeColor)
      .attr("opacity", d => d.data.is_killed ? 0.2 : 0.85)
      .attr("stroke", d => (d.data.visits || 0) > 3 ? "#ffffff30" : "none")
      .attr("stroke-width", 0.8)
      .transition().duration(400)
      .attr("r", nodeRadius);

    enterGroups.append("title").text(d => {
      if (d.depth === 0) return "Root — simulation start";
      const dec = d.data.decisions || {};
      const decStr = Object.entries(dec).map(([k, v]) => `${k}: ${v}`).join("\n");
      if (d.data.is_killed) return `✗ KILLED\n${d.data.kill_reason}\n\n${decStr}`;
      return `visits: ${d.data.visits} | score: ${d.data.avg_score?.toFixed(3)}\n${decStr}`;
    });

    const mergedGroups = nodeGroups.merge(enterGroups);
    mergedGroups.transition().duration(200)
      .attr("transform", d => `translate(${(d.x || 0) + 30}, ${(d.y || 0) + 40})`);

    mergedGroups.select("circle")
      .transition().duration(200)
      .attr("r", nodeRadius)
      .attr("fill", nodeColor)
      .attr("opacity", d => d.data.is_killed ? 0.2 : 0.85);

    nodeGroups.exit().transition().duration(200)
      .attr("opacity", 0).remove();

    // Selected node highlight
    svg.selectAll(".selected-ring").remove();
    if (selectedNode) {
      const selNode = root.descendants().find(d => d.data.id === selectedNode.id);
      if (selNode) {
        svg.append("circle")
          .attr("class", "selected-ring")
          .attr("cx", selNode.x + 30)
          .attr("cy", selNode.y + 40)
          .attr("r", nodeRadius(selNode) + 4)
          .attr("fill", "none")
          .attr("stroke", "#fff")
          .attr("stroke-width", 1.5)
          .attr("stroke-opacity", 0.6);
      }
    }

    // Legend
    svg.selectAll(".legend").remove();
    const legend = svg.append("g").attr("class", "legend")
      .attr("transform", `translate(30, ${height - 16})`);
    [
      { color: "#f87171", label: "Killed" },
      { color: "#34d399", label: "High (≥0.75)" },
      { color: "#fbbf24", label: "Medium (≥0.55)" },
      { color: "#a78bfa", label: "Low (≥0.35)" },
      { color: "#3a3a5a", label: "Unexplored" },
    ].forEach((item, i) => {
      legend.append("circle").attr("cx", i * 115).attr("cy", 0).attr("r", 4).attr("fill", item.color);
      legend.append("text").attr("x", i * 115 + 10).attr("y", 4)
        .attr("fill", "#3a3a5a").attr("font-size", "9px").attr("font-family", "monospace")
        .text(item.label);
    });
  }, [liveNodes, selectedNode, onNodeClick]);

  useEffect(() => {
    animFrameRef.current = requestAnimationFrame(renderTree);
    return () => cancelAnimationFrame(animFrameRef.current);
  }, [renderTree]);

  const progress = events.filter(e => e.event === "mcts_progress");
  const latest = progress[progress.length - 1]?.data;
  const isRunning = events.some(e => e.event === "mcts_start") &&
    !events.some(e => e.event === "tree_data");

  return (
    <div style={{ background: "#0a0a0f", border: "1px solid #1e1e2e", borderRadius: "8px", padding: "16px" }}>
      {/* Header */}
      <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center", marginBottom: "8px" }}>
        <div style={{ color: "#4a4a6a", fontSize: "11px", letterSpacing: "0.1em", fontFamily: "monospace" }}>
          MCTS DECISION TREE
          {nodeCount > 0 && <span style={{ color: "#a78bfa", marginLeft: "8px" }}>{nodeCount} nodes</span>}
          {killedCount > 0 && <span style={{ color: "#f87171", marginLeft: "8px" }}>{killedCount} killed</span>}
        </div>
        <div style={{ display: "flex", gap: "12px", fontSize: "10px", fontFamily: "monospace" }}>
          {isRunning && latest && (
            <span style={{ color: "#60a5fa" }}>
              iter {latest.iteration}/{latest.total}
            </span>
          )}
          {selectedNode && (
            <button onClick={() => setSelectedNode(null)} style={{
              background: "none", border: "1px solid #2a2a4a", color: "#4a4a6a",
              padding: "1px 8px", borderRadius: "3px", cursor: "pointer", fontSize: "9px",
            }}>
              ✕ deselect
            </button>
          )}
        </div>
      </div>

      {/* Live progress bar */}
      {isRunning && latest && (
        <div style={{ height: "2px", background: "#1a1a2e", borderRadius: "1px", marginBottom: "8px", overflow: "hidden" }}>
          <div style={{
            height: "100%", background: "linear-gradient(90deg, #a78bfa, #60a5fa)",
            width: `${latest.progress || 0}%`, transition: "width 0.5s ease",
          }} />
        </div>
      )}

      {liveNodes.length === 0 ? (
        <div style={{ color: "#1e1e2e", textAlign: "center", padding: "60px 0", fontFamily: "monospace", fontSize: "12px" }}>
          Tree renders live as simulation runs — click any node to inspect
        </div>
      ) : (
        <svg ref={svgRef} style={{ width: "100%", height: "400px", overflow: "visible" }}
          onClick={() => setSelectedNode(null)} />
      )}

      {/* Node detail panel */}
      {selectedNode && (
        <NodeDetailPanel node={selectedNode} onClose={() => setSelectedNode(null)} />
      )}
    </div>
  );
}

function NodeDetailPanel({ node, onClose }) {
  const dec = node.decisions || {};
  const isKilled = node.is_killed;
  const phase = dec.phase;
  const phaseColor = PHASE_COLORS[phase] || "#fff";

  return (
    <div style={{
      marginTop: "12px", background: "#060609", border: `1px solid ${isKilled ? "#f8717130" : "#1e1e2e"}`,
      borderRadius: "6px", padding: "12px",
    }}>
      <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center", marginBottom: "10px" }}>
        <div style={{ display: "flex", gap: "8px", alignItems: "center" }}>
          <div style={{
            width: "8px", height: "8px", borderRadius: "50%",
            background: isKilled ? "#f87171" : node.avg_score >= 0.75 ? "#34d399" : node.avg_score >= 0.55 ? "#fbbf24" : "#a78bfa",
          }} />
          <span style={{ color: isKilled ? "#f87171" : "#fff", fontSize: "11px", fontFamily: "monospace", fontWeight: "600" }}>
            {isKilled ? "KILLED BRANCH" : `NODE — score ${node.avg_score?.toFixed(3)}`}
          </span>
        </div>
        <button onClick={onClose} style={{
          background: "none", border: "none", color: "#3a3a5a", cursor: "pointer", fontSize: "14px",
        }}>✕</button>
      </div>

      {isKilled && (
        <div style={{
          background: "#1a0a0a", border: "1px solid #f8717130", borderRadius: "4px",
          padding: "8px", marginBottom: "10px", color: "#f87171", fontSize: "11px", fontFamily: "monospace",
        }}>
          ✗ {node.kill_reason}
        </div>
      )}

      <div style={{ display: "grid", gridTemplateColumns: "repeat(2, 1fr)", gap: "6px" }}>
        {Object.entries(dec).filter(([k]) => !["prior_safety_data", "drug_class"].includes(k)).map(([k, v]) => (
          <div key={k} style={{ fontSize: "10px", fontFamily: "monospace" }}>
            <span style={{ color: "#3a3a5a" }}>{k}: </span>
            <span style={{ color: k === "phase" ? phaseColor : "#a0aec0" }}>{v}</span>
          </div>
        ))}
      </div>

      {!isKilled && (
        <div style={{ display: "flex", gap: "16px", marginTop: "8px", fontSize: "10px", fontFamily: "monospace" }}>
          <span style={{ color: "#3a3a5a" }}>visits: <span style={{ color: "#a78bfa" }}>{node.visits}</span></span>
          <span style={{ color: "#3a3a5a" }}>avg score: <span style={{ color: "#34d399" }}>{node.avg_score?.toFixed(3)}</span></span>
        </div>
      )}
    </div>
  );
}