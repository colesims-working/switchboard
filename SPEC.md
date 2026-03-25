# Switchboard

**A visual sandbox for building and orchestrating AI agents. Bring an API key. Everything else just works.**

Personal project by Cole Sims — born from building multi-agent systems professionally and wanting a single local tool where I could spin up agents, point them at each other, and watch them work without standing up separate services.

**Repository:** `github.com/colesims-working/switchboard`
**Live Demo:** `switchboard.colesims.dev` (Demo Mode — no API key required)

---

## The Problem

Building multi-agent systems today means running separate services, hard-coding endpoints between them, and staring at logs to figure out what happened. Want to see how two agents collaborate? Stand up both services, wire them together, write a test harness, and squint at JSON in your terminal.

There's no simple environment where you can say: "Here are my LLM endpoints. Here are the agents I want. Now drop them in a room and let them work."

## The Solution

Switchboard is a single self-hosted, single-user application built on three simple primitives:

1. **Endpoints** — Register any LLM API. Paste a key, test the connection, done.
2. **Agents** — Create agents on top of your endpoints. A name, a system prompt, a model. That's it.
3. **Sandbox** — Drop agents onto a canvas. Prompt them. Watch them work.

Everything else — spontaneous multi-agent conversation, model consensus, reusable agent teams — emerges from combining these three primitives in different ways. Switchboard doesn't prescribe how your agents should interact. It gives you the building blocks and gets out of the way.

### Design Philosophy

**Simple things should be simple. Complex things should be possible.**

Switchboard occupies a different niche than agent frameworks like CrewAI, AutoGen, and LangGraph. Those are code-first orchestration libraries for shipping products. Switchboard is a visual-first sandbox for interactively building, observing, and iterating on agent interactions. LangGraph defines the graph structure in code; Switchboard defines it visually at runtime.

An agent is just a system prompt pointed at a model. A sandbox is just a canvas where agents can see and talk to each other. Every "feature" is a natural consequence of these building blocks:

- Want two agents to debate? Drop them on a canvas and prompt one.
- Want three agents to just... chat? Drop them in, send a spark message, and let them go spontaneously.
- Want multiple models to reach consensus? Fan a prompt to all of them and let them score and synthesize each other's outputs.
- Want to reuse a working team? Save the sandbox config. Load it next time.

### Non-Goals

Switchboard is **not**: a production workflow engine, a long-running autonomous agent platform, a hosted SaaS, a no-code enterprise integration system, or a replacement for LangGraph/CrewAI/AutoGen. It **is**: single-user, local-first, and optimized for developer experience and visual feedback.

---

## v0.1 Scope

### In

- Endpoint registration (OpenAI first-class; LiteLLM abstraction in place for future providers)
- Agent creation (name, system prompt, model, optional tools)
- Agent testing in isolation ("Test Agent" button — sends a prompt, shows raw response + tokens + latency)
- Manual Mode sandbox with **auto-alternate** for the Debate Club preset and **Spontaneous Mode** for freeform multi-agent conversation
- React Flow canvas with animated message edges, streamed output preview, and WebSocket event streaming
- Debate Club preset, Spontaneous Chat preset
- Demo Mode (recorded API traces replayed — no API key required)
- Token budget tracking with pause at limit
- SQLite (WAL mode) with aiosqlite for async access
- Health and metrics endpoints
- Docker Compose + local dev with `uv`
- README with demo GIF
- Backend tests + Playwright E2E

### Out (deferred — see Future Roadmap)

- Auto Mode, Round Robin, Council Mode
- Agent Teams (saved sandbox configs)
- External agent registration
- Additional providers beyond OpenAI (abstraction is in place; adding is config, not code)
- Audio feedback, chain replay, keyboard shortcuts
- `web_search` tool, context summarization strategy

### v0.1 Definition of Done

1. User can register an OpenAI endpoint (paste key → test → green check → save).
2. User can create 2+ agents with distinct system prompts.
3. User can test an agent in isolation (send a prompt, see raw response + token count + latency + effective system prompt).
4. User can launch Debate Club preset, type a topic, and watch a live animated debate with streaming tokens and pulsing edges.
5. User can drop 3+ agents on a canvas in Spontaneous Mode and watch them converse without hard-coded turn order.
6. Demo Mode works identically with pre-recorded trace and no API key.
7. All listed WebSocket events fire correctly and the canvas renders from them.
8. Token budget pauses the session at the configured limit (verified: budget not exceeded by more than 1 call).
9. Retry button on failed messages works.
10. Full happy path (open app → paste key → debate running) completes in under 60 seconds.
11. No crashes, no infinite loops, no leaked API keys in logs or UI.
12. `GET /health` returns ok. `GET /metrics` returns valid stats.
13. Backend tests pass: encryption round-trip, tool cycle detection, context windowing, budget enforcement, WebSocket event emission, redaction.
14. Playwright E2E passes: happy path (add endpoint → Debate Club → canvas renders 2 nodes + detail panel updates with agent response text after turn completes). Demo Mode (canvas renders without API key). Demo Mode gate (when `DEMO_MODE=true`, endpoint creation returns 403).
15. Docker Compose builds and runs the full stack cleanly.
16. README has hero GIF, quickstart, live demo link, "vs X" section, and limitations.

---

## Implementation Order

**Claude Code Rule #0:** You are building *exactly* v0.1. Never implement anything marked "deferred" or in the Future Roadmap unless the human explicitly says "start v0.2." After every step, run `make test` and `make lint` and confirm the app still launches cleanly.

Claude Code builds v0.1 in this exact sequence. Each step must be working and tested before the next. **Write tests alongside each step, not at the end.** Commit after each step with conventional commits.

**As step 0, Claude Code should initialize the public GitHub repo (`switchboard`) under `colesims-working` with a README stub, MIT license, `.gitignore`, and the project skeleton.**

```
1. Project Skeleton & Config
   └── pyproject.toml (uv), .env loading, Fernet key auto-gen, config.py (with feature flags, DEMO_MODE, TEST_MODE, AUTH_ENABLED)
   └── Alembic init, SQLite schema (WAL mode, aiosqlite, connection pooling), repository pattern
   └── Makefile: dev-backend, dev-frontend, dev, test, lint, migrate, reset-db, backup-db, record-trace
   └── AGENTS.md at repo root
   └── structlog setup with request_id binding
   └── Tests: test_config.py

2. Endpoint CRUD + Test Connection
   └── Register OpenAI endpoint, test via LiteLLM (wrapped behind LLMProvider protocol), list models, encrypt/decrypt API key
   └── Model detection flow: paste key → click test → fetch models → save
   └── Health endpoint: GET /health
   └── Tests: test_encryption.py, test_endpoints.py

3. Agent CRUD + Test in Isolation
   └── Create/read/update/delete agents, capability tags, agent templates
   └── POST /agents/{id}/test — creates temporary session (not persisted), runs single turn, returns response + metrics + effective system prompt
   └── Tests: test_agents.py

4. Agent Runtime
   └── LLMProvider protocol implementation (LiteLLMProvider)
   └── Execute single agent via LiteLLM, streaming, sliding window context management (tiktoken, cached for system prompts)
   └── Tool dispatch (discover_agents, call_agent), cycle detection (5-hop limit)
   └── Retry with backoff, secret redaction, stream cancellation
   └── Tests: test_runtime.py

5. Sandbox Session + Prompt Flow
   └── Create session, add agents, send prompt, get response
   └── Token budget: hybrid counter (in-memory pre-call check + SUM query reconciliation on session load)
   └── Auto-alternate turn logic, Spontaneous Mode turn logic
   └── Reset sandbox (clear messages, keep agents), session state hydration (last 50 messages + stats)
   └── Metrics endpoint: GET /metrics
   └── Graceful shutdown: cancel active LLM tasks, close WebSocket connections with 1001, close DB connections
   └── Tests: test_sandbox.py, test_budget.py

6. WebSocket Event Stream
   └── Event emission via asyncio Queue (ordering guarantee), streaming token relay
   └── Backpressure: max queue 1000, drop stream deltas if full, emit agent.stream_interrupted, never drop state events
   └── Tests: test_events.py

7. React Frontend: Core
   └── Sidebar navigation: three views (Endpoints, Agents, Sandbox) — sidebar swaps main content, no client-side router needed. Sandbox is default when session is active.
   └── Welcome screen, endpoint library, agent builder (with "Test Agent" modal), Zustand stores (canvas, messages, session)
   └── useWebSocket hook (reconnect with backoff, hydrate via /state on reconnect)
   └── React Error Boundary wrapping SandboxCanvas (catches React Flow errors, shows "Reset Canvas")
   └── TypeScript strict mode, ESLint + Prettier

8. React Frontend: Canvas
   └── React Flow canvas, AgentNode (state machine indicators, streamed output preview — "compact overlay, max 3 lines")
   └── MessageEdge (animated pulses), PromptBar, StatsBar (tokens + budget bar + avg latency)
   └── DetailPanel (threads, errors, retry/edit-retry, effective system prompt with injections)
   └── Toast (budget warnings, errors), ErrorOverlay
   └── Frontend renders purely from WebSocket events

9. Presets
   └── Debate Club: pre-configured Advocate + Skeptic, auto-alternate, suggested prompt
   └── Spontaneous Chat: 3 pre-configured agents, Spontaneous Mode, suggested spark prompt

10. Demo Mode
    └── Trace replay engine (DemoMode.tsx), recorded Debate Club trace (with metadata header + delay_ms + version field)
    └── "Demo Mode" banner, no-API-key welcome path
    └── Server-side gate: when DEMO_MODE=true, endpoints that write/modify API keys or start real LLM sessions return 403
    └── make record-trace: recording middleware captures WebSocket events with delay_ms, embeds agent metadata in trace header
    └── Record one Debate Club trace with real OpenAI key, commit to demo/traces/

11. Docker, Deployment & README
    └── Dockerfile (multi-stage: Node builder → Python runner, python:3.12-slim base, NOT alpine)
    └── docker-compose.yml (dev: hot-reload), docker-compose.prod.yml (optimized, runs alembic on start, healthcheck)
    └── fly.toml with [mounts] for /app/data, graceful shutdown signal
    └── .devcontainer (Python 3.12, Node 20, uv, Playwright browser deps)
    └── GitHub Actions CI: lint → test → build → deploy
    └── Keepalive cron job: ping /health every 5 min (prevents Fly.io cold starts on demo site)
    └── README with hero GIF, quickstart, live demo link, "vs X", limitations, license (MIT)

12. E2E + Final Polish
    └── Playwright: happy path (add endpoint → Debate Club → assert Detail Panel shows agent response text)
    └── Playwright: Demo Mode (canvas renders without API key)
    └── Playwright: Demo Mode gate (endpoint creation returns 403 / UI hidden)
    └── All tests use TEST_MODE=true (backend returns canned LLM responses without hitting OpenAI)
    └── Final pass: reconcile ports/URLs across local/dev/prod, verify make dev works cleanly
```

---

## Architecture

```
┌────────────────────────────────────────────────────────────┐
│                     SWITCHBOARD (v0.1)                      │
│                                                            │
│  ┌──────────────┐  ┌──────────────┐  ┌─────────────────┐  │
│  │   Endpoint    │  │    Agent     │  │    Sandbox      │  │
│  │   Library     │  │    Builder   │  │    (Canvas)     │  │
│  │              │  │              │  │                 │  │
│  │  - OpenAI    │─▶│  - Name      │─▶│  - Manual Mode  │  │
│  │  (+ LiteLLM  │  │  - Prompt    │  │  - Auto-Alt.    │  │
│  │   abstraction │  │  - Model     │  │  - Spontaneous  │  │
│  │   for future) │  │  - Tools     │  │  - Demo Mode    │  │
│  └──────────────┘  └──────────────┘  └─────────────────┘  │
│                                                            │
│  ┌──────────────────────────────────────────────────────┐  │
│  │               Gateway / Runtime Layer                 │  │
│  │  LLMProvider · Tool Dispatch · Token Tracking         │  │
│  │  Retry Logic · WebSocket Events · Structured Logging  │  │
│  └──────────────────────────────────────────────────────┘  │
└────────────────────────────────────────────────────────────┘
```

### How It Works Under the Hood

When you create an agent in the UI, Switchboard registers it internally. When Agent A calls Agent B via the `call_agent` tool, the call routes through the runtime's rate limiting and logging pipeline. Every call emits a WebSocket event that the canvas renders as an animated pulse. The **frontend renders purely from server-sent WebSocket events** — the canvas is a visual projection of the event stream, not an independent state machine.

### LLM Provider Abstraction

LiteLLM is never imported directly in business logic. All LLM access goes through a protocol:

```python
class LLMProvider(Protocol):
    async def complete(self, messages: list[dict], model: str, stream: bool = True, **kwargs) -> AsyncIterator[str]: ...
    def count_tokens(self, text: str, model: str) -> int: ...
    async def list_models(self, api_key: str, base_url: str | None = None) -> list[str]: ...
```

`LiteLLMProvider` implements this protocol. Tests use a `MockLLMProvider` that returns canned responses. When `TEST_MODE=true`, the app uses the mock provider — enabling Playwright E2E without hitting OpenAI.

---

## Runtime Semantics

### Single-User, Single-Process

Switchboard is single-user with no auth layer for the UI locally, no multi-tenancy, and no shared state. The live hosted demo adds a simple auth gate (see Deployment).

### Agent State Machine

```
idle → thinking → streaming → idle
         ↕            ↓
   tool_executing    error → idle (after retry or dismiss)
         ↕
      thinking (re-enters after tool result injected)
```

- **idle** — Default. Node is dimmed slightly on canvas.
- **thinking** — LLM call initiated, waiting for first token. Node pulses. Agents can cycle between thinking and tool_executing multiple times in a single turn (e.g., think → call tool → think again with tool result → call another tool → think → final response).
- **streaming** — Tokens arriving. Compact streamed output preview above the node (max 3 lines, ellipsis; full response in detail panel after turn completes).
- **tool_executing** — Agent returned a tool call; backend is executing it. Node shows tool icon. After execution, agent re-enters thinking with the tool result injected.
- **error** — LLM call failed after retries. Red badge with tooltip. Click opens detail panel with retry/edit-retry buttons.

State exists only in WebSocket events and the `/state` hydration endpoint — no separate DB table for runtime state.

### Turn Model

**Manual Mode:** User sends a message → one agent processes it (may loop through thinking ↔ tool_executing multiple times) → all processing completes → turn ends. User sends another message.

**Auto-Alternate (Debate Club):** After the user's initial prompt to Agent A, Switchboard automatically alternates: A responds → A's response forwarded to B → B responds → B's response forwarded to A → repeat.

**Message role mapping for auto-alternate:** Each agent sees a valid OpenAI chat completions context. The original user prompt is `role: user`. For each agent, their own previous responses are `role: assistant`. The other agent's responses are `role: user` with a prefix: `"[Advocate]: ..."`. This keeps the context valid per the chat completions format while making it clear who said what.

**Spontaneous Mode (v0.1):** For 2+ agents with no hard-coded turn order. The user sends an initial "spark" message to any agent (or to the room — addressed to all). After each agent responds, the orchestrator selects the next speaker by:
1. Asking a lightweight LLM call (using the cheapest available model): *"Given this conversation, which agent should speak next? Choose from: [agent names]. Respond with only the name."* This costs ~50 tokens per turn.
2. Fallback (if LLM selector fails or for lower cost): weighted random selection — agents who haven't spoken recently have higher probability.

Spontaneous Mode has the same turn limit (default: 20 turns) and pause/stop controls as auto-alternate. The canvas shows which agent is "up next" with a subtle highlight. Any agent can address any other agent, respond to the room, or choose to stay quiet (the LLM selector accounts for this). The user can interject at any time, which pauses the spontaneous loop.

**One agent acts at a time.** This eliminates concurrency conflicts.

### Context Window Management

Each agent maintains a **per-session message history**. When the history approaches the model's context limit:

- **Sliding window** (only strategy in v0.1): Drop the oldest messages, keeping the system prompt and the most recent N messages. N is calculated by **token count** using `tiktoken` for OpenAI models. (Future providers fall back to `len(text) // 4`.) Cache token counts for system prompts via LRU cache to avoid redundant tiktoken calls.

### Tool Execution

Built-in tools (`discover_agents`, `call_agent`) execute server-side. The agent's LLM call returns a tool-use response; the backend executes the tool, injects the result, and the agent re-enters thinking to process the result (thinking ↔ tool_executing can loop multiple times per turn).

**Custom function definitions** (JSON schema) are **pass-through only**: Switchboard sends the schema to the LLM, receives the tool call, and surfaces it in the UI detail panel. No sandboxed code execution.

**Recursion limits:** `call_agent` chains capped at **5 hops** per turn. Orchestrator tracks the call graph and rejects cycles (A → B → A). Exceeding returns: `"Maximum call depth exceeded"` or `"Cycle detected: [A → B → A]"`.

**Tool Schemas:**

`discover_agents`:
```json
{
  "name": "discover_agents",
  "description": "Find other agents in the current sandbox by capability tag or name.",
  "parameters": {
    "type": "object",
    "properties": {
      "capability": {"type": "string", "description": "Capability tag to search for"},
      "name": {"type": "string", "description": "Exact agent name to look up"}
    }
  }
}
```
Returns: JSON array of `{name, capabilities, model}` for matching agents **in the current sandbox session** (all agents, regardless of whether they have tools enabled — they're callable targets).

`call_agent`:
```json
{
  "name": "call_agent",
  "description": "Send a message to another agent in the sandbox and receive their response.",
  "parameters": {
    "type": "object",
    "properties": {
      "agent_name": {"type": "string", "description": "Name of the agent to call"},
      "message": {"type": "string", "description": "The message to send"}
    },
    "required": ["agent_name", "message"]
  }
}
```

**System prompt auto-injection:** When an agent has `call_agent` or `discover_agents` enabled, the runtime prepends:
> "You are in a sandbox with other agents. Agents in this session: [name (capabilities: tag1, tag2), ...]. Use `discover_agents` to search by capability, and `call_agent` to communicate with them."

### Error Handling & Retries

1. **Transient errors (429, 500, 502, 503, timeout):** Retry with exponential backoff (1s, 2s, 4s). Max 3 retries. Each retry emits `agent.error`. If all fail, turn ends with `agent.failed`.
2. **Permanent errors (401, 403, malformed response):** No retry. `agent.failed` immediately.
3. **Error surfacing:** Red badge on node. Detail panel shows error, **"Retry"** and **"Edit & Retry"** buttons. In auto-alternate/spontaneous, an error pauses the loop.
4. **Malformed tool output:** Runtime injects error into conversation: *"Tool call failed: [reason]. Please try again."* Part of current turn.
5. **Stream cancellation:** "Stop" cancels the active `litellm.acompletion()` async task. No orphaned streams.

### Cost Controls

- **Hybrid budget counter:** An in-memory counter is incremented immediately after each LLM call returns token counts. This enables **pre-call checks** (reject the call before it starts if budget is within one `max_tokens` of the limit). The `SUM()` query against the messages table is used as a reconciliation check on session load/hydration. This prevents runaway loops from exceeding the budget by more than one call.
- **Session token budget:** Default 100,000 tokens. Stats bar shows progress. At 80%, yellow warning. At 100%, auto-pause.
- **Per-call limit:** Agent's `max_tokens` setting (default 4,096).

### Security

- **API key encryption:** Fernet symmetric encryption. Key in `.env`. Auto-generated on first run if missing (logs warning: "Generated new encryption key — save this for production use"). For production (Fly.io), the key must be set via `fly secrets set` — auto-generated keys won't survive container restarts.
- **Log redaction:** Runtime strips `api_key`, `authorization`, `token`, `secret` from all payloads before DB writes or WebSocket emission.
- **Input validation:** Strict Pydantic models. Max message size: 10KB. Max agents per sandbox: 10. Max system prompt: 50KB.
- **Demo Mode gate (server-side):** When `DEMO_MODE=true`, the backend returns **403 Forbidden** on any endpoint that writes API keys or starts real LLM sessions. The frontend also hides these UI elements, but security is enforced server-side — never rely on frontend hiding alone.
- **CORS:** Dev: `["http://localhost:3000", "http://localhost:5173"]`. Production: `["https://switchboard.colesims.dev"]` (or configured domain). Never `*`.
- **Rate limiting:** In-memory `SlidingWindowCounter` per session on `/prompt` endpoint (60 req/min). Prevents accidental loops. No Redis dependency for single-user.
- **WebSocket auth (hosted):** WebSocket connection validates a short-lived token (generated on sandbox create) via query param `?token=xxx`. Prevents session hijacking on the shared demo.

### Performance Budgets

- **Switchboard overhead per turn: <50ms.** Everything Switchboard adds (event emission, DB write, WebSocket relay) must be under 50ms. If >100ms, something is wrong.
- **First token to screen: streaming relay is immediate.** `async for chunk in response` → emit event → next chunk. No buffering.
- **Message writes happen after a turn completes** (one write for `message.received`), not on every stream delta. Stream deltas are ephemeral WebSocket events — fire-and-forget for performance. Only final messages are persisted. This is an explicit trade-off documented here.
- **WebSocket backpressure:** asyncio Queue per session, max 1,000 events. If full, drop `agent.stream` deltas and emit one `agent.stream_interrupted` event (frontend shows spinning ellipsis until `message.received` arrives). Never drop state-change events.
- **Canvas: 60fps during streaming.** Zustand store split prevents React Flow re-renders on every token.

---

## User Experience

> **v0.1 scope only.** Auto Mode, Round Robin, and Council Mode are deferred to v0.2+.

### 1. Endpoint Library

1. Click "+ Add Endpoint." Provider grid: OpenAI (highlighted, first-class), greyed-out logos for future providers ("Coming soon").
2. Paste API key. Click "Test Connection" → fetches available models → green check. Optionally override model list for private deployments. Save.

### 2. Agent Builder

**Required (three fields):** Name, Endpoint + Model, System Prompt (default placeholder pre-filled: *"You are a helpful assistant. Your job is to..."*).

**Optional (expand "Advanced"):** Capability Tags, Tools (`discover_agents`, `call_agent`, custom function schemas), Temperature, Max Tokens.

**"Test Agent" button:** Each agent card has a "Test" button → modal with prompt input. Sends `POST /agents/{id}/test`. Shows: raw LLM response, tokens in/out, latency, and the **effective system prompt** (with auto-injected content and enabled tools visible). Uses the same runtime path as the sandbox (same context windowing, tools, redaction) so results are 100% consistent. This is the primary loop for iterating on agent prompts.

**Templates:** Researcher, Editor, Planner, Critic, Custom (blank).

### 3. Sandbox

**Navigation:** Sidebar with three views: Endpoints, Agents, Sandbox. Sidebar swaps the main content area — no client-side router needed. Sandbox is the default view once a session is active.

#### Canvas

- **Agent Nodes** — Drag from library. Card: name, model badge, capability pills, state indicator.
- **Layout** — Force-directed auto-layout. Draggable, pannable, zoomable.
- **Communication Edges** — Animated pulse A → B on send, B → A on response. Green/yellow/red.
- **Streamed Output Preview** — Compact overlay above node (max 3 lines, ellipsis). Full response in detail panel after turn.
- **React Error Boundary** wraps the canvas — catches React Flow crashes, shows "Reset Canvas" button instead of white screen.

#### Interaction: Manual Mode

Prompt bar at bottom. Select agent, type, send. Agent processes (may loop thinking ↔ tool_executing). Results animate on canvas.

#### Interaction: Auto-Alternate (Debate Club)

User prompts Agent A → A responds → forwarded to B → B responds → forwarded to A → repeat. Round counter, pause, stop. Default: 10 rounds.

#### Interaction: Spontaneous Mode

Drop 2+ agents on canvas. Send a "spark" message to any agent or to the room. After each response, the orchestrator selects the next speaker (lightweight LLM call or weighted random fallback). No hard-coded order — agents respond naturally. Turn limit (default: 20), pause, stop. Canvas highlights the "up next" agent.

#### Detail Panel

Click node/edge/pulse:
- **Node** — Agent config, **effective system prompt** (with all injections visible), session stats (messages, tokens in/out, avg latency), full history.
- **Edge** — Conversation thread with tool calls and results.
- **Error** — Error message, "Retry" and "Edit & Retry" buttons.

#### Stats Bar (top HUD)

Messages exchanged, active agents, tokens consumed (budget progress bar), avg latency per turn, elapsed time.

#### Reset Sandbox

"Reset" clears messages and resets state but keeps agents and positions. Primary loop: run → observe → reset → tweak → run again.

---

## Tech Stack

| Layer | Choice | Rationale |
|-------|--------|-----------|
| Backend | Python 3.12+ (FastAPI) | Async-native, OpenAPI at `/docs` |
| Package Mgmt | **uv** | 10-100x faster than pip. `pyproject.toml` + `uv.lock`. |
| Database | SQLite (WAL mode) via **aiosqlite** | Async, zero-config. Max 1 writer + pooled readers. Repository pattern for future PostgreSQL. Single-instance only — no horizontal scaling with SQLite. |
| Migrations | **Alembic** | Every PR touching models includes a migration. |
| Agent Runtime | **LiteLLM** (version-pinned) behind `LLMProvider` protocol | Never imported directly in business logic. `MockLLMProvider` for tests. |
| Token Counting | **tiktoken** (with LRU cache) | Use `python:3.12-slim` Docker base (not alpine) for pre-compiled wheels. |
| Logging | **structlog** (JSON to stdout) | `request_id` binding for chain correlation. |
| Linting | **Ruff** (Python), **ESLint + Prettier** (TS) | Enforced in pre-commit hooks + CI. |
| Type Checking | **pyright** (basic mode for v0.1), **TypeScript** (strict) | pyright basic avoids incomplete stub friction; upgrade to strict post-v0.1. |
| Live Events | WebSocket (FastAPI) | Event-driven frontend. |
| Frontend | React (Vite) + TypeScript (strict) + React Flow | Draggable nodes, animated edges, zoom/pan. |
| Frontend State | **Zustand** | Canvas and streaming stores **strictly decoupled**. |
| Testing | **pytest + pytest-asyncio** (backend), **Playwright** (E2E) | Assert on DOM state, not animations. |
| Containerization | Docker Compose | Dev and prod configs. |
| CI/CD | GitHub Actions | lint → test → build → deploy on push to main. |
| Deployment | **Fly.io** | Docker, SQLite volume persistence, WebSocket support, free tier. |
| Observability | structlog + `/metrics` + `/health` | Structured logs + Prometheus-ready metrics. |

---

## API Design

OpenAPI at `/docs` from day one.

### Endpoints

```
POST   /api/v1/endpoints              # Register
GET    /api/v1/endpoints              # List (keys redacted)
GET    /api/v1/endpoints/{id}         # Get (key redacted)
PUT    /api/v1/endpoints/{id}         # Update
DELETE /api/v1/endpoints/{id}         # Remove (fails if agents reference it)
POST   /api/v1/endpoints/{id}/test    # Test connection, return models
```

### Agents

```
POST   /api/v1/agents                 # Create
GET    /api/v1/agents                 # List
GET    /api/v1/agents/{id}            # Get
PUT    /api/v1/agents/{id}            # Update
DELETE /api/v1/agents/{id}            # Remove (app-level: blocked if in active sandbox, then CASCADE)
GET    /api/v1/agents/discover?capability=research
POST   /api/v1/agents/{id}/test       # Test in isolation (see schema below)
```

**`POST /agents/{id}/test` schema:**
```json
// Request
{"prompt": "string", "max_tokens": 1024}  // max_tokens optional, defaults to agent config

// Response
{"response": "string", "tokens_in": 240, "tokens_out": 890, "latency_ms": 1842.5, "effective_system_prompt": "You are a helpful assistant..."}
```
Creates a temporary session (not persisted to `sandbox_sessions`), runs a single turn through the same runtime path as the sandbox, returns results. No canvas, no WebSocket — simple request/response.

### Sandbox Sessions

```
POST   /api/v1/sandbox                # Create
GET    /api/v1/sandbox                # List
GET    /api/v1/sandbox/{id}           # Get state
GET    /api/v1/sandbox/{id}/state     # Full graph state for hydration (last 50 messages + stats + positions)
POST   /api/v1/sandbox/{id}/agents    # Add agent(s)
DELETE /api/v1/sandbox/{id}/agents/{agent_id}
POST   /api/v1/sandbox/{id}/prompt    # Send message
POST   /api/v1/sandbox/{id}/stop      # Stop (cancels LLM streams)
POST   /api/v1/sandbox/{id}/reset     # Clear messages, keep agents + positions
POST   /api/v1/sandbox/{id}/retry/{message_id}
PUT    /api/v1/sandbox/{id}/budget    # Update token budget
GET    /api/v1/sandbox/{id}/messages  # Full message log
```

### System

```
GET    /api/v1/health                 # {"status": "ok", "db": "connected", "uptime_s": N}
GET    /api/v1/metrics                # {total_sessions, total_messages, total_tokens, avg_latency_ms, error_rate, errors_by_type, active_ws_connections}
GET    /api/v1/features               # {enable_spontaneous: true, enable_auto_mode: false, ...} — frontend reads this to show/hide UI
```

### WebSocket

```
WS /api/v1/sandbox/{id}/events?token=xxx
```

Reconnection: exponential backoff. On reconnect, call `/state` to hydrate canvas, then resume live events.

**Event ordering:** asyncio Queue per session. `message.sent` → `agent.thinking` → `agent.stream` deltas → `agent.stream_done` → `message.received`. Frontend relies on this.

**Events:**
```json
{"type": "message.sent",        "from": "user", "to": "advocate", "content": "...", "request_id": "req_001"}
{"type": "agent.thinking",      "agent": "advocate", "request_id": "req_001"}
{"type": "agent.state_change",  "agent": "advocate", "from_state": "thinking", "to_state": "streaming"}
{"type": "agent.stream",        "agent": "advocate", "delta": "Remote work offers", "request_id": "req_001"}
{"type": "agent.stream_done",   "agent": "advocate", "request_id": "req_001"}
{"type": "agent.stream_interrupted", "agent": "advocate", "request_id": "req_001"}
{"type": "message.received",    "from": "advocate", "to": "user", "content": "...", "request_id": "req_001", "latency_ms": 1842, "tokens_in": 240, "tokens_out": 890}
{"type": "tool.called",         "agent": "planner", "tool": "call_agent", "args": {...}, "request_id": "req_002"}
{"type": "tool.result",         "agent": "planner", "tool": "call_agent", "result": "...", "request_id": "req_002"}
{"type": "agent.error",         "agent": "researcher", "error": "429 rate limited, retrying (2/3)", "request_id": "req_003"}
{"type": "agent.failed",        "agent": "researcher", "error": "Timeout after 3 retries", "request_id": "req_003", "message_id": "msg_456"}
{"type": "session.budget_warning", "tokens_used": 80000, "token_budget": 100000, "percent": 80}
{"type": "session.budget_reached", "tokens_used": 100000, "token_budget": 100000}
{"type": "session.paused",      "reason": "budget_reached | error | user"}
{"type": "alternate.turn",      "round": 3, "max_rounds": 10, "current_agent": "advocate", "next_agent": "skeptic"}
{"type": "spontaneous.next",    "selected_agent": "critic", "method": "llm_selector | weighted_random", "turn": 5, "max_turns": 20}
```

**Demo Mode trace format:**
```json
{
  "version": "1.0",
  "metadata": {
    "preset": "debate_club",
    "agents": [
      {"name": "Advocate", "model": "gpt-4o", "system_prompt": "You argue in favor..."},
      {"name": "Skeptic", "model": "gpt-4o", "system_prompt": "You argue against..."}
    ]
  },
  "events": [
    {"delay_ms": 0,   "type": "message.sent", "from": "user", "to": "advocate", "content": "...", "request_id": "req_001"},
    {"delay_ms": 200, "type": "agent.thinking", "agent": "advocate", "request_id": "req_001"},
    {"delay_ms": 800, "type": "agent.stream", "agent": "advocate", "delta": "Remote", "request_id": "req_001"}
  ]
}
```

Recording middleware captures WebSocket events, computes `delay_ms` from `time.monotonic()` deltas, and embeds agent metadata. Replay engine reads events, applies delays via `setTimeout`, and emits through the same frontend handler as live mode.

---

## Frontend State Architecture

```typescript
interface CanvasStore {
  agents: Record<string, AgentNode>;    // id → {name, model, caps, position, state}
  edges: Record<string, EdgeData>;      // edgeId → {from, to, messagePreview, status}
  // ... mutations
}

interface MessageStore {
  streams: Record<string, string>;       // requestId → accumulated delta text
  conversations: Record<string, Message[]>;
  // ... mutations
}

interface SessionStore {
  sessionId: string | null;
  mode: 'manual' | 'auto_alternate' | 'spontaneous';
  tokensUsed: number;
  tokenBudget: number;
  roundCurrent: number;
  roundMax: number;
  status: 'active' | 'paused' | 'completed' | 'budget_reached';
  avgLatencyMs: number;
}
```

`useWebSocket` dispatches to the appropriate store. React Flow subscribes only to `CanvasStore`. Streamed preview subscribes only to `MessageStore.streams`.

---

## Data Model (SQLite, WAL mode, aiosqlite)

Async via `aiosqlite`. Schema managed by Alembic. Connection pooling: max 1 writer, 5 readers.

```sql
PRAGMA journal_mode=WAL;
PRAGMA foreign_keys=ON;

CREATE TABLE endpoints (
    id          TEXT PRIMARY KEY,
    name        TEXT NOT NULL,
    provider    TEXT NOT NULL,
    base_url    TEXT,
    api_key_enc TEXT,
    extra_config TEXT,
    models      TEXT,
    created     DATETIME DEFAULT CURRENT_TIMESTAMP,
    updated_at  DATETIME DEFAULT CURRENT_TIMESTAMP
);

CREATE TABLE agents (
    id              TEXT PRIMARY KEY,
    name            TEXT UNIQUE NOT NULL,
    endpoint_id     TEXT REFERENCES endpoints(id) ON DELETE RESTRICT,
    model           TEXT NOT NULL,
    system_prompt   TEXT,
    tools           TEXT,
    temperature     REAL DEFAULT 0.7,
    max_tokens      INTEGER DEFAULT 4096,
    context_strategy TEXT DEFAULT 'sliding_window',
    created         DATETIME DEFAULT CURRENT_TIMESTAMP,
    updated_at      DATETIME DEFAULT CURRENT_TIMESTAMP
);

CREATE TABLE capabilities (
    agent_id    TEXT REFERENCES agents(id) ON DELETE CASCADE,
    tag         TEXT NOT NULL,
    PRIMARY KEY (agent_id, tag)
);

CREATE TABLE sandbox_sessions (
    id           TEXT PRIMARY KEY,
    name         TEXT,
    mode         TEXT DEFAULT 'manual',
    config       TEXT,
    token_budget INTEGER DEFAULT 100000,
    status       TEXT DEFAULT 'active',
    created      DATETIME DEFAULT CURRENT_TIMESTAMP,
    updated_at   DATETIME DEFAULT CURRENT_TIMESTAMP
);

CREATE TABLE sandbox_agents (
    session_id  TEXT REFERENCES sandbox_sessions(id) ON DELETE CASCADE,
    agent_id    TEXT REFERENCES agents(id) ON DELETE CASCADE,
    position_x  REAL,
    position_y  REAL,
    PRIMARY KEY (session_id, agent_id)
);

CREATE TABLE messages (
    id           INTEGER PRIMARY KEY AUTOINCREMENT,
    session_id   TEXT REFERENCES sandbox_sessions(id) ON DELETE CASCADE,
    request_id   TEXT,
    from_type    TEXT NOT NULL,
    from_agent   TEXT,              -- stores name (known limitation: rename after logging causes inconsistency; acceptable for v0.1)
    to_agent     TEXT NOT NULL,
    content      TEXT,
    tool_calls   TEXT,
    tool_results TEXT,
    tokens_in    INTEGER,
    tokens_out   INTEGER,
    latency_ms   REAL,
    status       TEXT DEFAULT 'success',
    error_detail TEXT,
    timestamp    DATETIME DEFAULT CURRENT_TIMESTAMP
);
```

---

## Testing Strategy

### Backend (pytest + pytest-asyncio)

**Fixtures (conftest.py):** async test DB (in-memory SQLite with WAL, schema via Alembic), `MockLLMProvider` returning canned streaming responses, FastAPI `TestClient`.

Tests written alongside each implementation step:
- **Config:** `.env` loading, key auto-gen, feature flags.
- **Encryption:** Fernet round-trip. Redaction strips secrets from payloads.
- **Runtime:** Tool dispatch, cycle detection, depth limit, context windowing (tiktoken accuracy), retry logic.
- **Budget:** Pre-call check prevents exceeding by more than 1 call. Warning at 80%.
- **Endpoints/Agents:** CRUD, test connection (mocked), deletion semantics.
- **Sandbox:** Prompt flow, reset, state hydration.
- **Events:** Ordering guarantee, backpressure (stream deltas dropped, state events preserved).

### E2E (Playwright)

- **Happy path:** Add endpoint → Debate Club → assert Detail Panel shows agent response text after turn. (Assert DOM state, not animations.)
- **Demo Mode:** Canvas renders from trace without API key.
- **Demo Mode security:** `DEMO_MODE=true` → endpoint creation returns 403 / UI hidden.
- All E2E runs with `TEST_MODE=true` (MockLLMProvider).

### CI Pipeline

```yaml
on: push
steps: checkout → uv sync → make lint → make test → npm run build → docker build → fly deploy (main only)
```

Includes `pip-audit` / `safety` check for dependency vulnerabilities.

---

## Happy Path: First-Time User (under 60 seconds)

1. `localhost:3000`. Welcome: "Add an Endpoint" or "Try Demo Mode."
2. Add Endpoint: OpenAI → paste key → Test → green check → Save. (~15s)
3. Preset screen: "Debate Club" highlighted. Click. (~5s)
4. Two agents auto-created. Canvas loads. Prompt bar: *"Enter a debate topic..."* (~5s)
5. Type topic. Hit enter. Advocate thinks → streams → pulse to Skeptic → Skeptic responds → auto-alternate. (~30s)

### Demo Mode

Click "Try Demo Mode." Trace replays with original timing. Full animations. Banner: *"Demo Mode — replaying recorded session."*

---

## Development & Operations

### Dev Environment

**Default path:** `make dev` (runs backend + frontend via `npx concurrently`).
**Clean try-it:** `docker-compose up`.
**Zero-friction alt:** VS Code dev container.

```bash
# Backend
uv sync && uv run uvicorn backend.main:app --reload --port 9000

# Frontend
cd frontend && npm install && npm run dev

# Both
make dev

# Tests, lint, migrations
make test          make lint          make migrate
make reset-db      make backup-db     make record-trace preset=debate_club
```

**`backend/main.py` startup:** Checks if `data/` directory exists, creates if not. Runs Alembic migrations. Initializes DB connection with WAL pragma. Logs startup with structlog.

### Claude Code Working Agreement

1. **One step at a time.** Complete and test current step before next. No jumping ahead.
2. **Each step leaves the app runnable.** After step 5, `curl POST /sandbox/{id}/prompt` works.
3. **No future-roadmap building.** Don't build anything marked v0.2+ unless explicitly asked.
4. **Tests alongside code.** Step 4 includes `test_runtime.py`.
5. **Update AGENTS.md after each step.** Summarize what was built, key decisions, how to run.
6. **Small conventional commits.** `feat:`, `test:`, `fix:`. One logical change per commit.
7. **Respect abstractions.** LLM behind `LLMProvider`. SQL behind repository. Frontend from events.
8. **`make lint` before every commit.** Ruff + pyright + ESLint must pass.
9. **After step 10, run `make record-trace preset=debate_club` with a real OpenAI key and commit the trace.**

**AGENTS.md** (created in step 0): Claude Code's persistent context. Purpose, stack, commands, architecture decisions, current step status. Updated after every step.

**Context management:** Don't paste the full spec. Reference the file, point at the relevant section for the current step.

### Deployment

**Environments:**

| Env | Purpose | Config |
|-----|---------|--------|
| Local | Development, real API keys | `DEMO_MODE=false`, `LOG_LEVEL=debug` |
| Live Demo | Public portfolio, Demo Mode only | `DEMO_MODE=true`, `AUTH_ENABLED=false`, `LOG_LEVEL=info` |
| Personal | Cole's hosted instance, real keys | `DEMO_MODE=false`, `AUTH_ENABLED=true` (HTTP Basic Auth via env vars) |

**Fly.io config:**
```toml
# fly.toml
[mounts]
  source = "switchboard_data"
  destination = "/app/data"
```

Single container: multi-stage Dockerfile (Node builder → Python `3.12-slim` runner). FastAPI serves React build via `StaticFiles`. `docker-compose.prod.yml` runs `alembic upgrade head` on start + `/health` healthcheck. Graceful shutdown signal so FastAPI closes DB and WebSocket connections before Fly kills the container.

**Secrets:** `fly secrets set ENCRYPTION_KEY=... AUTH_USER=... AUTH_PASS=...`. Never in repo.

**Cold start mitigation:** GitHub Actions cron pings `/health` every 5 min for the demo site.

**Backup:** `make backup-db` copies `switchboard.db` to `backups/switchboard-{timestamp}.db`. For Fly.io, periodic backup via deploy hook or manual `fly ssh console` + `sqlite3 .backup`.

**Rollback:** Previous Docker image tag. `fly releases rollback`.

### Observability

**Structured logging (structlog):**
```python
log = structlog.get_logger().bind(request_id=req_id, agent=agent_name)
log.info("agent_thinking", model=model_name)
log.info("agent_response", latency_ms=latency, tokens_in=tin, tokens_out=tout)
```

**Health + Metrics:** `/health` (liveness, DB check, uptime). `/metrics` (total sessions/messages/tokens, avg latency per model, error rate by type, active WebSocket connections, retry rate). All computed from messages table + in-memory counters.

**All timings are measured and logged in `orchestrator.py` under the `request_id` for easy profiling.**

### Iteration Strategy (Post-v0.1)

1. Feature as GitHub Issue (each v0.2+ bullet → issue).
2. Claude Code implements in feature branch.
3. `make test` + `make lint` pass locally.
4. Deploy to personal instance. Test with real keys.
5. If new preset, `make record-trace`.
6. Merge to main. CI deploys.

**Feature flags** in `config.py`:
```python
class Features(BaseSettings):
    enable_spontaneous: bool = True    # v0.1
    enable_auto_mode: bool = False     # v0.2
    enable_council_mode: bool = False  # v0.2
    enable_teams: bool = False         # v0.3
```
Frontend reads `GET /api/v1/features` to show/hide UI. Deploy code with flags off, enable when ready.

**Dogfooding:** Once v0.2 lands, use Switchboard's sandbox to brainstorm features (Planner + Reviewer agents). Use agents to analyze session traces and propose prompt improvements. Don't use agents for autonomous live changes.

---

## README Outline

1. **One-liner** — "A visual sandbox for building and orchestrating AI agents. Bring an API key. Everything else just works."
2. **Hero GIF** — 30 seconds: open → paste key → Debate Club → live animated debate.
3. **Try it** — `docker-compose up` or `make dev`. "No API key? Click 'Demo Mode.'"
4. **Live Demo** — Link to `switchboard.colesims.dev`. "Live demo coming soon" if not yet deployed.
5. **Why** — "I build multi-agent systems professionally and got tired of wiring services together. Switchboard: API key to live orchestration in under a minute."
6. **Switchboard vs. X** — "Unlike LangGraph/CrewAI/AutoGen, Switchboard is visual-first (live animated canvas), framework-agnostic (any LLM via LiteLLM), and runtime-defined (build the graph in the UI, not in code). LangGraph defines graph structure in code; Switchboard defines it visually at runtime. It's not a framework — it's a sandbox."
7. **Screenshots** — Canvas, agent builder, detail panel, stats bar.
8. **How it works** — 3-layer diagram (Endpoints → Agents → Sandbox).
9. **Engineering highlights** — Token budgeting, context window management, Fernet encryption, retry with backoff, cycle detection, structured logging, health/metrics, event-driven architecture.
10. **Limitations** — "Single-user, local-first. Not a production orchestration platform. API keys encrypted at rest (defense-in-depth for a local tool). Built as a portfolio project to showcase real-time React Flow + FastAPI + LiteLLM orchestration."
11. **Built with** — Python, FastAPI, aiosqlite, LiteLLM, tiktoken, structlog, React, TypeScript, React Flow, Zustand, Playwright, Docker.
12. **License** — MIT.

---

## Future Roadmap

Features beyond v0.1. Each gets its own spec when implementation begins.

### v0.2 — Interaction Modes + Presets (Sprint 3-4)
- **Auto Mode:** Full orchestrator with lead agent, objective, turn limit, pause/stop, pause-for-approval gate.
- **Round Robin:** Fixed agent order, standalone or Auto Mode config.
- **Council Mode:** Fan prompt to all agents simultaneously. Each agent reviews and rates all other outputs (structured `submit_rating` tool: `{agent_name, score: 1-10, critique}`). Agent with highest average score synthesizes all outputs, weighting by scores. Manual accept override. Hub node on canvas.
- **Presets:** Model Council, Research Pipeline, Code Review Loop.
- **Cost estimation:** Token × pricing from `pricing.json`.
- **Keyboard shortcuts:** Cmd+K, Space, Escape.
- **Context summarization strategy.**
- **Additional providers tested:** Anthropic, Google, xAI (Grok), Ollama.
- **Session export:** JSON + markdown.

### v0.3 — Teams + Polish (Sprint 5-6)
- **Agent Teams:** Save sandbox config with agent snapshots (including positions). Load flattens to individual agents.
- **Presets:** Red Team/Blue Team, Prompt Lab.
- **`web_search` tool.**
- **Session history browser.**
- **Additional providers:** Qwen, Z.AI, Kimi, Azure OpenAI, AWS Bedrock.
- **Agent performance comparison view** (per-agent latency, tokens, error rate).

### v0.4 — External Agents + Advanced (Sprint 7-8)
- **External agent registration:** OpenAI-compatible endpoints only. Bearer token auth.
- **Eval harness:** Upload test cases, run agents against them, compare results.
- **Audio feedback** (togglable).
- **Activity heat, chain completion animations, chain replay.**

### Future Exploration (unscheduled)
- Nested Compositions (agents-of-agents with sub-canvas). Deferred until flat Teams proves its UX.
- Multi-user support.
- PostgreSQL migration (persistence layer already abstracted).
- Prometheus metrics export.
- Sentry error tracking.
- Litestream for SQLite streaming backups.
