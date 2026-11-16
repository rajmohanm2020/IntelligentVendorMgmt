# Intelligent Vendor Management

Agentic vendor operations for onboarding, disruption risk, delivery and quality, contracts, alternate sourcing, and the emails those findings require. A supervisor runs the specialists. Nothing is emailed until a person approves a draft, and no mailbox is connected.

The default reasoning path is deterministic. It does not load a pretrained model. An OpenAI-compatible HTTP provider is wired and stays idle until you configure it.

## Run

```powershell
python -m venv .venv
.\.venv\Scripts\python -m pip install -r requirements.txt
.\.venv\Scripts\python -m ivm
```

Open http://127.0.0.1:8000. The home page has **Ask an agent** and a link to the monitoring cycle at http://127.0.0.1:8000/monitor, where **Run monitoring cycle** reviews the ledger.

The ledger is stored in the local Azure Cosmos DB emulator (database `ivm`). Each table is its own container: `vendors`, `documents`, `certifications`, `contracts`, `purchase_orders`, `deliveries`, `quality_issues`, `slas`, `payments`, `cycles`, `findings`, `actions`, and `assessments`. Start the emulator before launching the app. The local emulator on this machine listens at `http://localhost:8081/` and uses Microsoft's published emulator key. The first launch writes a demo ledger (eight vendors: a clean carrier, an onboarding gap, a high-risk electronics supplier with a qualified alternate, a late carrier with an overdue invoice, a contract that ends soon, and an expired certification). **Reset demo data** rebuilds that ledger from the current review date and deletes stored cycles.

Copy `.env.example` to `.env` to change the Cosmos endpoint, the Azurite blob connection, review date (`AS_OF`), procurement lead, or schedule. `MONITOR_INTERVAL_SECONDS` above 0 runs cycles in the background. `0` runs a cycle only when you ask.

Contract files live in the Azurite container `vendor-contracts`. Each vendor is a folder with `contract.txt`. The app writes a sample for the eight demo vendors on startup. To add someone new, create a folder such as `v-pine`, copy `_template/contract.txt` into it, and use **Add a vendor**. Start Azurite before the app (`azurite --silent`).

## Agents

| Agent | What it does |
| --- | --- |
| Supervisor | Orders specialist findings, writes the cycle summary, and asks communications to prepare drafts |
| Intelligent onboarding | Flags missing, pending, rejected, or expired documents and certifications |
| Vendor risk prediction | Scores disruption from delivery, quality, compliance, contract, payment, and single-source exposure |
| Performance monitoring | Compares on-time delivery, defect rate, and response time with the SLA, and surfaces open quality issues |
| Contract intelligence | Flags contracts that end soon and terms outside policy (payment, notice, liability, auto-renewal, exclusivity) |
| Procurement optimization | Ranks same-category alternates by on-time delivery, quality, and unit price |
| Autonomous communication | Prepares a follow-up, reminder, escalation, or sourcing note and holds it for release |

## Connect a model

Agents always call `ModelProvider.complete` with the draft and a prompt that forbids invented facts. `MODEL_PROVIDER=template` returns that draft and sets `uses_pretrained_model` to false.

### Google Gemini (Free tier)

Google AI Studio provides a free API key with generous limits (e.g. 15 requests per minute, 1,500 per day for `gemini-flash-lite-latest`).

1. Get a free API key at https://aistudio.google.com/
2. In `.env`:
   ```env
   MODEL_PROVIDER=gemini
   GEMINI_API_KEY=your_gemini_key_here
   ```
   (Optional: set `MODEL_NAME=gemini-3.5-flash-lite` or `gemini-flash-lite-latest`, defaults to `gemini-flash-lite-latest`.)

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
