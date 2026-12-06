# Intelligent Vendor Management

## What this solution does

**Intelligent Vendor Management (IVM)** helps procurement and vendor teams **review their supplier portfolio in one place**. It stores vendor, contract, delivery, quality, and payment data in a **ledger**, runs **AI-assisted monitoring** over that data, and shows **findings** (risks, gaps, expiries) plus **draft emails** for people to approve.

**Important:** The app **does not send email**. Approving a draft only records approval in the database. No mailbox is connected.

**Azure building blocks:** Cosmos DB (ledger), Blob Storage (contract files), **Microsoft Foundry** (optional—polishes summaries and email wording).

Full diagrams, workflows, and API detail: **[ARCHITECTURE.md](ARCHITECTURE.md)**.

## Agents at a glance

One **supervisor** coordinates **five specialists** during a monitoring cycle; a **communication** agent prepares drafts afterward. You can also **ask questions** on the home page—the app routes to the right specialist without always running a full cycle.

| Agent | What it looks for |
| --- | --- |
| **Supervisor** | Runs the full review, writes the cycle summary, triggers draft emails |
| **Intelligent onboarding** | Missing, pending, rejected, or expired documents and certifications |
| **Vendor risk prediction** | Disruption score from delivery, quality, compliance, contract, payment, and single-source risk |
| **Performance monitoring** | On-time delivery, defect rate, SLA breaches, open quality issues |
| **Contract intelligence** | Contracts ending soon; terms outside policy |
| **Procurement optimization** | Better alternates in the same category (delivery, quality, price) |
| **Autonomous communication** | Follow-up, reminder, escalation, or sourcing **drafts** (held for human release) |

## How you use it (three paths)

1. **Ask an agent** (`/`) — Natural-language questions; with `MODEL_PROVIDER=foundry`, **Foundry selects the specialist** (no keyword fallback).
2. **Monitoring cycle** (`/monitor`) — Full supervisor run over all vendors; review findings and approve drafts.
3. **Vendor intake** (`/intake`) — Review or import vendors from contract files in blob storage.

Configure **Microsoft Foundry** in `.env` (`MODEL_PROVIDER=foundry`) so cycles and summaries use your deployed **chat** model. Specialists always compute findings with **rules first**; Foundry rewrites text without changing the underlying facts.

The default reasoning path is deterministic until Foundry is configured. OpenAI and local HTTP models are optional alternatives. Google Gemini is not supported.

## Run

**Local setup (Cosmos emulator + Azurite + app):** see **[Instructions.md](Instructions.md)**.

```powershell
python -m venv .venv
.\.venv\Scripts\python -m pip install -r requirements.txt
.\.venv\Scripts\python -m ivm
```

Open http://127.0.0.1:8000. The home page has **Ask an agent** and a link to the monitoring cycle at http://127.0.0.1:8000/monitor, where **Run monitoring cycle** reviews the ledger.

The ledger lives in **Cosmos DB** (database `ivm`, one container per entity type). Contract files live in **Azure Blob Storage**. Configure `COSMOS_*` and `BLOB_*` in `.env` only — connection strings and keys are not in source code (see `.env.example`).

On first launch with an empty ledger, the app seeds eight demo vendors. **Reset demo data** rebuilds that ledger from the current review date and deletes stored cycles.

Copy `.env.example` to `.env` for Cosmos, blob, Foundry, review date (`AS_OF`), procurement lead, and schedule. `MONITOR_INTERVAL_SECONDS` above 0 runs cycles in the background; `0` runs a cycle only when you ask.

Contract files live in the Azurite container `vendor-contracts`. Each vendor is a folder with `contract.txt`. The app writes a sample for the eight demo vendors on startup. To add someone new, create a folder such as `v-pine`, copy `_template/contract.txt` into it, and use **Add a vendor**. Start Azurite before the app (`azurite --silent`).

## Connect a model

Agents always call `ModelProvider.complete` with the draft and a prompt that forbids invented facts. `MODEL_PROVIDER=template` returns that draft and sets `uses_pretrained_model` to false.

### Microsoft Foundry

The supervisor and specialist agents call your Foundry deployment through the project **OpenAI v1** chat completions route. The in-app agent graph (onboarding, risk, performance, contract, procurement, communication) stays in this repository; Foundry supplies the model inference.

1. In the [Foundry portal](https://ai.azure.com/), create or open a project and deploy a chat model (**Build** → **Models**).
2. Copy the **project endpoint** from project settings (format: `https://<resource>.services.ai.azure.com/api/projects/<project-name>`).
3. In `.env`:

```env
MODEL_PROVIDER=foundry
FOUNDRY_PROJECT_ENDPOINT=https://<resource>.services.ai.azure.com/api/projects/<project-name>
FOUNDRY_API_KEY=your_foundry_key_here
MODEL_NAME=your-deployment-name
```

`MODEL_NAME` must match the deployment name in Foundry, not the base model SKU. You can point `MODEL_BASE_URL` at a resource-level Foundry OpenAI v1 URL instead of `FOUNDRY_PROJECT_ENDPOINT` if your tenancy uses that shape.

If the endpoint errors, the cycle keeps the original draft and records the failure. If the endpoint, key, or deployment name is missing, the cycle is refused and nothing is stored.

### OpenAI

To switch to OpenAI:

```env
MODEL_PROVIDER=openai
OPENAI_API_KEY=your_openai_key_here
```
(Optional: set `MODEL_NAME=gpt-4o-mini` or `gpt-4o`, defaults to `gpt-4o-mini`.)

### Custom / Local HTTP (Ollama, vLLM, etc.)

```env
MODEL_PROVIDER=http
MODEL_BASE_URL=http://localhost:11434/v1
MODEL_NAME=your-model-name
MODEL_API_KEY=
```

`MODEL_BASE_URL` should be an OpenAI-compatible root. The API key is optional for local servers and is sent as a bearer token when set. If the endpoint errors, the cycle keeps the original draft and records the failure. If the URL or model name is missing, the cycle is refused and nothing is stored.

Stored prompts remain on each cycle and draft (`Prompt reserved for a future model` in the console) so a later provider can rewrite them without changing the agents.

## Tests

```powershell
.\.venv\Scripts\python -m pytest
```
