# Intelligent Vendor Management — Architecture

This document explains **what the solution is for**, **which AI agents exist**, and **how the pieces fit together**. Technical sections below cover APIs, storage, and workflows in more detail.

---

## Overview — the big picture (read this first)

### What problem does this solve?

Procurement and vendor-management teams track many suppliers: contracts, deliveries, quality issues, compliance documents, and payments. Issues spread across systems and inboxes. **Intelligent Vendor Management (IVM)** is a demo-ready application that:

- Holds a **single vendor ledger** (who you buy from, how they perform, what is expiring).
- Runs **AI-assisted reviews** on that ledger on demand or on a schedule.
- Surfaces **findings** (risks, gaps, SLA breaches) with severity and recommendations.
- Drafts **follow-up emails** for humans to review—**nothing is sent automatically**.

It is built for **Microsoft Azure**: data in **Cosmos DB** and **Blob Storage**, optional language polish via **Microsoft Foundry** chat models.

### What does a person actually do?

| You want to… | Where in the app | What happens |
| --- | --- | --- |
| Ask a plain-language question (“Which vendors are high risk?”) | Home → **Ask an agent** | The app routes the question to the right specialist logic and returns a table or summary. |
| Run a full portfolio review | **Monitor** → **Run monitoring cycle** | The **supervisor** runs all specialists, then prepares email drafts and a cycle summary. |
| Approve a drafted email (record only) | Monitor → cycle → **Approve** on an action | Marks the draft approved in the database; **no mailbox is connected**. |
| Onboard from a contract file | **Intake** | Reads `contract.txt` from blob storage, reviews gaps, optionally adds the vendor to the ledger. |
| Browse contract files | **Blobs** | Lists and views files under `vendor-contracts`. |
| Reset the demo | Monitor → **Reset demo data** | Reloads eight sample vendors and clears past cycles. |

### How do the agents fit together?

Think of one **coordinator** and several **specialists**, plus a **communications** role:

```mermaid
flowchart TB
  subgraph People["People"]
    USER[Procurement / vendor manager]
  end

  subgraph Orchestration["Orchestration"]
    SUP[Supervisor<br/>Runs the review cycle]
  end

  subgraph Specialists["Specialist agents — analyze the ledger"]
    ONB[Intelligent onboarding]
    RISK[Vendor risk prediction]
    PERF[Performance monitoring]
    CON[Contract intelligence]
    PROC[Procurement optimization]
  end

  subgraph Output["Output agent"]
    COM[Autonomous communication<br/>Email drafts — held for approval]
  end

  subgraph Data["Shared data"]
    LEDGER[(Vendor ledger in Cosmos DB)]
  end

  USER -->|Ask a question| ASK[Ask routing — uses specialists as needed]
  USER -->|Run cycle| SUP
  SUP --> ONB & RISK & PERF & CON & PROC
  ONB & RISK & PERF & CON & PROC --> LEDGER
  SUP --> COM
  COM -->|Findings in| LEDGER
  ASK --> LEDGER
```

- **Specialists** only **read** the ledger and return **findings** (structured alerts).
- The **supervisor** runs every specialist in a monitoring cycle, sorts findings, asks **communication** to draft emails, and writes an executive **summary**.
- **Microsoft Foundry** (when configured) **rewords** summaries and emails for clarity; **business rules** still produce the facts— the model must not invent data.

**Ask an agent** does not always run the full supervisor. It **classifies the question** (rules, or Foundry-assisted JSON) and invokes the relevant specialist behavior—for example risk scores only, or contracts expiring in 90 days.

### Agent roster

| ID (technical) | Display name | Role in one sentence | Example finding |
| --- | --- | --- | --- |
| `supervisor` | Supervisor | Coordinates a full cycle, summary, and handoff to communications. | “Reviewed 8 vendors; 12 findings; 5 drafts held for release.” |
| `onboarding` | Intelligent onboarding | Checks required documents and certifications. | “ISO certificate expired for Vendor X.” |
| `risk` | Vendor risk prediction | Computes a disruption score (delivery, quality, compliance, contract, payment, concentration). | “Vendor Y is **high** risk at 78/100.” |
| `performance` | Performance monitoring | Compares delivery and quality to SLA; lists open issues. | “On-time delivery below SLA; 2 open critical quality issues.” |
| `contract` | Contract intelligence | Flags renewals and non-standard terms. | “Contract ends in 45 days; 90-day payment terms exceed policy.” |
| `procurement` | Procurement optimization | Suggests alternates in the same category. | “Qualified alternate Z: better on-time rate and lower unit price.” |
| `communication` | Autonomous communication | Turns findings into email drafts (follow-up, reminder, escalation, sourcing). | Draft to vendor contact—**status: not sent**. |

There are **five specialists** in code (`onboarding`, `risk`, `performance`, `contract`, `procurement`). **Supervisor** and **communication** are separate components; communication runs **after** specialists during a cycle.

### End-to-end monitoring cycle (non-technical)

1. Load current vendor data from Cosmos DB for the **review date** (`AS_OF` or today).
2. Each **specialist** scans the data and reports **findings** (title, severity, recommendation).
3. **Communication** groups findings by vendor and creates **draft emails**.
4. Optional **Foundry** pass improves wording of emails and the cycle summary.
5. Results are **saved** as a **cycle** (findings + drafts + assessments).
6. A person **reviews** in the UI and may **approve** drafts (audit trail only).

### What this solution deliberately does **not** do

- Send email, Teams messages, or tickets to external systems.
- Replace your ERP or source-of-truth master data—it uses the ledger stored in this app.
- Guarantee legal or procurement sign-off—findings are decision support.
- Use Google Gemini (removed); primary cloud AI path is **Microsoft Foundry**.

### Where to read next in this document

| Audience | Start here |
| --- | --- |
| Business / product | [Overview](#overview--the-big-picture-read-this-first) (above), then [Agent architecture](#agent-architecture) |
| Developers | [High-level architecture](#high-level-architecture), [Application bootstrap](#application-bootstrap-startup-sequence), [HTTP API](#http-api-surface-summary) |
| Azure / ops | [Data architecture](#data-architecture), [Configuration](#configuration), [Local development prerequisites](#local-development-prerequisites) |

A shorter summary also lives in the repo [README.md](README.md#what-this-solution-does).

---

## Goals and constraints

| Goal | How the design supports it |
| --- | --- |
| Agentic operations across onboarding, risk, performance, contracts, procurement, and communications | A **supervisor** orchestrates **specialist agents** over a shared vendor ledger |
| No outbound email without a human | Drafts are stored as **actions**; **approve** only marks approval in Cosmos—no SMTP or Graph integration |
| Auditable, deterministic baseline | Every agent produces **rule-based findings and drafts** first; the model may **rewrite** text without inventing facts |
| Azure-aligned deployment | Ledger in **Cosmos DB**; contract files in **Blob Storage**; inference via **Foundry** OpenAI v1 chat completions |

---

## High-level architecture

```mermaid
flowchart TB
  subgraph UI["Browser UI (static HTML/JS)"]
    Home["/ — Ask an agent"]
    Monitor["/monitor — Monitoring cycle"]
    Results["/results — Question results"]
    Intake["/intake — Vendor intake"]
    Blobs["/blobs — Contract files"]
  end

  subgraph App["Python application (FastAPI + Uvicorn)"]
    API["ivm/api.py — REST routes"]
    SVC["ivm/service.py — run_cycle, scheduler"]
    SUP["ivm/supervisor.py — Supervisor"]
    ASK["ivm/ask.py — Question routing"]
    INT["ivm/intake.py — Blob → ledger"]
    LLM["ivm/llm.py — ModelProvider"]
    MET["ivm/metrics.py — Risk & SLA scoring"]
    AGENTS["ivm/agents/* — Specialists + communication"]
  end

  subgraph Data["Persistence"]
    COSMOS[("Azure Cosmos DB\n(database: ivm)")]
    BLOB[("Azure Blob Storage\ncontainer: vendor-contracts")]
  end

  subgraph AI["Microsoft Foundry (optional)"]
    FOUNDRY["Chat deployment\n/openai/v1/chat/completions"]
  end

  UI --> API
  API --> SVC
  API --> ASK
  API --> INT
  SVC --> SUP
  SUP --> AGENTS
  SUP --> LLM
  ASK --> AGENTS
  ASK --> LLM
  AGENTS --> MET
  API --> COSMOS
  INT --> BLOB
  INT --> COSMOS
  LLM -.->|MODEL_PROVIDER=foundry| FOUNDRY
```

---

## Technology stack

| Layer | Technology |
| --- | --- |
| Runtime | Python 3, `python -m ivm` |
| HTTP API | FastAPI, Uvicorn |
| Ledger | `azure-cosmos` → Cosmos DB (emulator or cloud) |
| Contracts | `azure-storage-blob` → Azurite or cloud blob account |
| LLM | `ModelProvider` in `ivm/llm.py`; production path **Foundry** (`FoundryModel`) |
| UI | Static files under `ivm/static/` (no separate frontend build) |
| Tests | `pytest` (`tests/test_platform.py`) |

---

## Application bootstrap (startup sequence)

When you run `python -m ivm`, the following happens in order:

1. **Load configuration** — `Settings.from_env()` reads `.env` (see [Configuration](#configuration)).
2. **Create the FastAPI app** — `create_app()` in `ivm/api.py`.
3. **Connect to Cosmos DB** — `Repository` creates database `ivm` and containers if missing. Failure here means the Cosmos emulator (or cloud account) is not reachable.
4. **Seed demo ledger** — If the `vendors` container is empty, `build_demo()` writes eight demo vendors and related records for `AS_OF` or today.
5. **Initialize blob storage** — `BlobStore` ensures the `vendor-contracts` container and sample `contract.txt` files per demo vendor.
6. **Load model provider** — `load_model(settings)` returns `TemplateModel`, `FoundryModel`, `OpenAIModel`, or `HttpChatModel` per `MODEL_PROVIDER`. `MODEL_PROVIDER=gemini` is rejected with an explicit error.
7. **Optional background monitor** — If `MONITOR_INTERVAL_SECONDS > 0`, a daemon thread runs monitoring cycles on that interval.
8. **Serve HTTP** — Uvicorn listens on `IVM_HOST`:`IVM_PORT` (default `127.0.0.1:8000`).

---

## Data architecture

### Vendor ledger (Cosmos DB)

One Cosmos **container per entity type**, database name from `COSMOS_DATABASE` (default `ivm`):

| Container | Partition key | Contents |
| --- | --- | --- |
| `vendors` | `/id` | Vendor master records |
| `documents`, `certifications`, `contracts`, `purchase_orders`, `deliveries`, `quality_issues`, `slas`, `payments` | `/vendor_id` | Operational ledger rows |
| `cycles` | `/id` | Monitoring cycle headers |
| `findings`, `actions`, `assessments` | `/cycle_id` | Outputs tied to a cycle |

`Repository.load_master(as_of)` assembles a **`MasterData`** snapshot (all vendor-scoped tables) for the review date. `Repository.save_cycle(cycle)` persists a full cycle and its findings, email drafts (actions), and per-vendor assessment snapshots.

### Contract files (blob storage)

- Container: `BLOB_CONTAINER` (default `vendor-contracts`).
- Layout: one folder per vendor (e.g. `v-kelso/contract.txt`), plus `_template/` for new vendors.
- **Intake** reads blobs, parses contract text, and optionally imports a new vendor into Cosmos.

### Domain model

Core types live in `ivm/domain.py`: `Vendor`, `Document`, `Certification`, `Contract`, orders, deliveries, quality issues, SLAs, payments, `Finding`, `Action`, `Cycle`, `MasterData`. Agents only read `MasterData`; they do not mutate Cosmos directly.

---

## Agent architecture

> **Summary:** See [Agent roster](#agent-roster) in the overview for business-friendly names and examples. This section is the technical view.

### Roles

```mermaid
flowchart LR
  SUP[Supervisor]
  O[Onboarding]
  R[Risk]
  P[Performance]
  C[Contract]
  PR[Procurement]
  COM[Communication]

  SUP --> O
  SUP --> R
  SUP --> P
  SUP --> C
  SUP --> PR
  SUP --> COM
```

| Agent ID | Module | Responsibility |
| --- | --- | --- |
| `onboarding` | `agents/onboarding.py` | Missing, pending, rejected, or expired documents and certifications |
| `risk` | `agents/risk.py` | Disruption score from delivery, quality, compliance, contract, payment, and concentration signals |
| `performance` | `agents/performance.py` | On-time delivery, defect rate, SLA breaches, open quality issues |
| `contract` | `agents/contracts.py` | Contracts ending soon; terms outside policy |
| `procurement` | `agents/procurement.py` | Alternate vendors in the same category ranked by delivery, quality, and price |
| `communication` | `agents/communication.py` | Email drafts (follow-up, reminder, escalation, sourcing) — **not sent** |
| `supervisor` | `supervisor.py` | Runs specialists, orders findings, invokes communication, writes cycle summary |

Specialists are **pure analyzers**: `analyze(MasterData) -> list[Finding]`. They use **`ivm/metrics.py`** (`assess`) for shared risk/SLA math where needed.

**Ask routing** (`ivm/ask.py`) reuses the same specialist modules for targeted questions; it does not substitute for the supervisor during a full monitoring cycle.

### Monitoring cycle — step by step

Triggered by **POST `/api/cycles`**, the monitor UI **Run monitoring cycle**, or the background scheduler.

```mermaid
sequenceDiagram
  participant UI
  participant API
  participant SVC as service.run_cycle
  participant REPO as Repository
  participant SUP as Supervisor
  participant SPEC as Specialist agents
  participant COM as CommunicationAgent
  participant LLM as ModelProvider

  UI->>API: POST /api/cycles
  API->>SVC: run_cycle(repo, settings, model)
  SVC->>REPO: load_master(review_date)
  SVC->>SUP: run(MasterData)

  Note over SUP: Refuse if model not configured<br/>(except template is always configured)

  loop Each specialist
    SUP->>SPEC: analyze(data)
    SPEC-->>SUP: Finding[]
  end

  SUP->>SUP: Prioritize findings (severity, agent order)
  SUP->>COM: prepare(data, findings)
  loop Per vendor with findings
    COM->>COM: Build deterministic email draft
    COM->>LLM: complete (rewrite email)
    LLM-->>COM: text or fallback to draft
  end
  COM-->>SUP: actions[], notes[]

  SUP->>SUP: Build deterministic cycle summary draft
  SUP->>LLM: complete (rewrite summary)
  LLM-->>SUP: summary text

  SUP-->>SVC: Cycle
  SVC->>REPO: save_cycle(cycle)
  SVC-->>API: Cycle
  API-->>UI: GET /api/state payload
```

**Important behaviors:**

- **Model gate** — For `foundry`, `openai`, and `http`, `ModelNotConfigured` blocks the cycle if endpoint, key, or deployment name is missing. **`template`** always runs but does not call an external API.
- **Fail-soft on LLM** — `complete_or_draft()` keeps the agent’s deterministic draft if Foundry returns an error; notes are stored on the cycle.
- **Human gate** — Actions include draft subject/body and `approved_at` is null until **POST `/api/actions/{id}/approve`**; no mail is sent.

### Finding prioritization

Findings are sorted by severity (`critical` → `info`), then agent order (onboarding → procurement), then vendor and title.

### Communication intents

Drafts are classified as `escalation`, `reminder`, `follow_up`, or `sourcing`, ordered before display. Recipient is the vendor contact or procurement lead per rules in `communication.py`.

---

## Model layer (Microsoft Foundry)

All LLM access goes through **`ModelProvider.complete(ModelRequest)`**.

| Provider | `MODEL_PROVIDER` | Behavior |
| --- | --- | --- |
| Template | `template` | Returns `context["draft"]`; no external call |
| **Foundry** | `foundry` | POST to `{project}/openai/v1/chat/completions` |
| OpenAI | `openai` | OpenAI-compatible API (optional alternative) |
| Custom HTTP | `http` | Ollama, vLLM, etc. |
| Gemini | `gemini` | **Removed** — raises `UnknownModelProvider` |

### Foundry configuration

```env
MODEL_PROVIDER=foundry
FOUNDRY_PROJECT_ENDPOINT=https://<resource>.services.ai.azure.com/api/projects/<project>
FOUNDRY_API_KEY=<key>
MODEL_NAME=<chat-deployment-name>
```

- `MODEL_NAME` must be a **chat** deployment (e.g. `gpt-4o-mini`), not a Decision-only model.
- Decision models (`Microsoft-Decision-1.1`) use a separate Decision API and are **not** wired into this app today.

### Where the model is called

| Task | Caller | Purpose |
| --- | --- | --- |
| `cycle_summary` | Supervisor | Rewrite cycle summary paragraph |
| `rewrite_email` | CommunicationAgent | Polish draft email bodies |
| `route_question` | `ask.py` | Optional JSON intent classification for natural-language questions |

Prompts instruct the model not to invent facts and not to claim messages were sent. Full prompts are stored on cycles and actions for audit.

---

## “Ask an agent” workflow

**GET `/api/ask?q=...`** (home page and `/results`).

```mermaid
flowchart TD
  Q[User question] --> PLAN[_plan]
  PLAN -->|Foundry configured| LLM[Model returns JSON intent]
  PLAN -->|Template or LLM failure| RULES[Keyword / regex rules]
  LLM --> PARSE[Parse intent, days, vendor, band]
  PARSE -->|Invalid JSON| RULES
  RULES --> EXEC[_execute]
  PARSE --> EXEC
  EXEC --> AGENT[Run relevant specialist logic / tables]
  AGENT --> RESP[JSON: agents, findings, tables, narrative]
```

Supported intents include expiring items, risk bands, performance, onboarding gaps, contract terms, procurement alternates, and vendor listing. Execution reuses the same agent modules as the monitoring cycle where applicable.

---

## Vendor intake workflow

**Pages:** `/intake`  
**API:** `/api/intake`, `/api/intake/review`, `/api/intake/import`

1. List blob folders under `vendor-contracts`.
2. **Review** — Parse `contract.txt`, run onboarding + contract agents on scoped data, return findings without writing Cosmos (unless import).
3. **Import** — Create vendor + contract records in Cosmos from blob content.

Folder naming must map to a vendor id via `vendor_id_from_folder()` (see `intake.py`).

---

## HTTP API surface (summary)

| Method | Path | Purpose |
| --- | --- | --- |
| GET | `/api/health` | Liveness, store names, model provider |
| GET | `/api/state` | Ledger scores, latest cycle, model status, history |
| POST | `/api/cycles` | Run monitoring cycle |
| GET | `/api/cycles/{id}` | Single cycle detail |
| POST | `/api/actions/{id}/approve` | Mark draft approved (still not emailed) |
| POST | `/api/demo/reset` | Reseed ledger, delete cycles |
| GET | `/api/ask` | Natural-language Q&A |
| GET/POST | `/api/intake/*` | Blob folder review and import |
| GET | `/api/blobs/*` | List/read contract blobs |

HTML routes: `/`, `/monitor`, `/results`, `/intake`, `/blobs`.

---

## Configuration

| Variable | Role |
| --- | --- |
| `MODEL_PROVIDER` | `foundry` (recommended), `template`, `openai`, `http` |
| `FOUNDRY_PROJECT_ENDPOINT` | Foundry project URL |
| `FOUNDRY_API_KEY` / `MODEL_API_KEY` | Bearer token for chat completions |
| `MODEL_NAME` | Foundry **deployment** name |
| `MODEL_BASE_URL` | Optional override of Foundry OpenAI v1 base URL |
| `COSMOS_*` | Cosmos endpoint, key, database |
| `BLOB_*` | Azurite or cloud connection string, container |
| `AS_OF` | Review date for expiries and SLAs (ISO date or empty = today) |
| `PROCUREMENT_LEAD` | Email used in escalation/sourcing drafts |
| `MONITOR_INTERVAL_SECONDS` | `0` = manual cycles only; `>0` = background scheduler |
| `IVM_HOST`, `IVM_PORT` | Bind address |

Copy `.env.example` to `.env` for local development.

---

## Local development prerequisites

1. **Python venv** and `pip install -r requirements.txt`
2. **Cosmos DB Emulator** on `http://localhost:8081/` (or cloud Cosmos with updated `.env`)
3. **Azurite** for blob storage on port 10000 (or cloud storage)
4. **Foundry** — deploy a chat model and fill Foundry variables in `.env` (required for monitoring cycles when `MODEL_PROVIDER=foundry`)

See `Instructions.md` for example Docker/Azurite commands on this workstation.

---

## Testing strategy

- **Unit-level** — Model providers, risk bands, supervisor drafts, ask routing, procurement logic (no Cosmos required for many tests).
- **Integration** — FastAPI tests use a real Cosmos emulator; failures with “connection refused” on port 8081 mean the emulator is not running.

```powershell
.\.venv\Scripts\python -m pytest
```

---

## Extension points

| Change | Touch points |
| --- | --- |
| New specialist agent | New class in `ivm/agents/`, register in `agents/__init__.py` `specialists()` |
| New question intent | `ask.py` — `CLASSIFY_SYSTEM`, `_rules`, `_execute` |
| Different LLM host | Implement `ModelProvider` or use `http` / `foundry` |
| Real email send | New service after approval; must remain opt-in and out of current `approve` handler |
| Decision models for routing | Separate client for `/providers/microsoft/v1/systemone`; not part of chat `ModelProvider` today |

---

## Related documents

- [README.md](README.md) — How to run the app and connect Foundry
- [.env.example](.env.example) — Environment variable template