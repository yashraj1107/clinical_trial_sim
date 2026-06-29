# TrialSim — Multi-Agent Clinical Trial Design Engine

A MCTS-style multi-agent system that simulates thousands of clinical trial design decisions, kills branches that violate FDA hard constraints, scores survivors with hybrid rule-based + LLM reasoning, and ranks the top designs with confidence scores and full reasoning trails.

## Architecture

```
Frontend (React + D3)
    ↕ WebSocket (live streaming)
Backend (FastAPI)
    ├── Simulation Engine   — MCTS-style branch generator + explorer
    ├── Constraint Engine   — Hard FDA rules (instant kill) + soft rules (penalty scoring)
    ├── Scorer              — Hybrid: soft rules (40%) + Claude LLM judgment (60%)
    └── WebSocket Server    — Streams agent events live to frontend
```

## Decision Dimensions

Each trial design branch is a combination of:
- **Phase**: phase_1, phase_2, phase_3
- **Patients**: 30, 60, 100, 200, 300, 500
- **Dosage**: low, medium, high
- **Duration**: 12, 24, 36, 52, 78, 104 weeks
- **Patient selection**: broad, targeted, ultra_targeted

Total branches explored: ~972 per simulation (before pruning)

## Scoring Pipeline

1. **Hard constraints** (instant kill, no exceptions):
   - Phase 1 > 80 patients → dead
   - Phase 3 < 300 patients → dead
   - High dose + limited safety data → dead
   - Gene therapy skipping to Phase 3 → dead
   - Duration below FDA minimums → dead

2. **Soft constraints** (penalty scoring, 0-1):
   - Budget overrun penalty
   - Academic sponsor capacity limits
   - Recruitment feasibility for ultra-targeted selection
   - Missing control arm in Phase 3

3. **LLM judgment** (Claude, 0-1):
   - Expert clinical reasoning about the specific drug + condition + design combination
   - Weighted 60% in final score

## Setup

### Prerequisites
- Python 3.11+
- Node.js 18+
- Anthropic API key

### Backend

```bash
cd backend
pip install -r requirements.txt
export ANTHROPIC_API_KEY=your_key_here
python main.py
```

Backend runs on `http://localhost:8000`

### Frontend

```bash
cd frontend
npm install
npm start
```

Frontend runs on `http://localhost:3000`

### Environment variables

Backend:
```
ANTHROPIC_API_KEY=sk-ant-...
```

Frontend (optional, defaults to localhost):
```
REACT_APP_WS_URL=ws://localhost:8000/ws/simulate
```

## Project Structure

```
clinical-trial-sim/
├── backend/
│   ├── main.py                  # FastAPI app + WebSocket endpoint
│   ├── requirements.txt
│   ├── engine/
│   │   ├── simulator.py         # MCTS-style tree explorer
│   │   ├── scorer.py            # Hybrid scoring engine
│   │   └── constraints.py      # Hard + soft constraint rules
│   └── models/
│       └── schemas.py           # Pydantic input schemas
└── frontend/
    ├── package.json
    └── src/
        ├── App.jsx              # Main layout + WebSocket orchestration
        └── components/
            ├── TreeViz.jsx      # D3 decision tree visualization
            ├── AgentFeed.jsx    # Live agent activity stream
            └── ResultsPanel.jsx # Ranked results with reasoning
```

## Phase 2 (coming next)

- True MCTS with UCB1 selection (explore vs exploit tradeoff)
- Agent memory — agents learn from killed branches and avoid similar patterns
- Competing agents with different objectives (speed vs safety vs cost)
- Persistent simulation history
- Export top design as PDF report
