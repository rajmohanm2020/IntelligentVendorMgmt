# Run Intelligent Vendor Management locally

Solution overview: [README.md](README.md) · Architecture: [ARCHITECTURE.md](ARCHITECTURE.md)

The app needs **three things running** before you start IVM:

1. **Azure Cosmos DB Emulator** — vendor ledger (database `ivm`)
2. **Azurite** — local Azure Blob Storage (container `vendor-contracts`, contract files)
3. **IVM** — FastAPI app on port **8000**

Microsoft Foundry (`.env`) is required for **monitoring cycles** when `MODEL_PROVIDER=foundry`. Ask-on-home can use rules; cycles refuse to run if Foundry is not configured.

---

## One-time setup

From the project root (e.g. `pathto/IntelligentVendorMgmt_Foundry`):

```powershell
python -m venv .venv
.\.venv\Scripts\python -m pip install -r requirements.txt
```

Copy environment settings (defaults already point at local Cosmos and Azurite):

```powershell
copy .env.example .env
```

Edit `.env` and set **Foundry**, **Cosmos**, and **Blob** values (see `.env.example`). For **Azure Cosmos DB**, set `COSMOS_ENDPOINT` and `COSMOS_KEY`; use `COSMOS_SERVERLESS=true` on a serverless account, or `COSMOS_DATABASE_THROUGHPUT=400` on provisioned. For **local emulators**, put the emulator endpoint and Microsoft’s documented emulator keys in `.env` only (see commented examples in `.env.example`) — they are not stored in source code.

---

## Every time you develop — start order

Run these in **separate terminals** (or keep Cosmos/Azurite running in the background).

### Step 1 — Cosmos DB Emulator (ledger)

The app connects to `http://localhost:8081/` using `COSMOS_ENDPOINT` and `COSMOS_KEY` from your `.env` (see `.env.example` for emulator examples).

**Option A — Docker container you already have**

```powershell
docker start mystifying_haibt
```

(Replace `mystifying_haibt` with your container name from `docker ps -a` if different.)

**Option B — Azure Cosmos DB Emulator (Windows installer)**

Install from [Azure Cosmos DB Emulator](https://learn.microsoft.com/azure/cosmos-db/local-emulator), start it from the Start menu, and confirm the Data Explorer opens.

**Check:** Browser → `http://localhost:8081/` (or emulator UI on port **1234** if your install uses it for Explorer). The app only needs **8081** accepting connections.

If IVM fails with *"Could not open Cosmos DB at http://localhost:8081/"*, the emulator is not running or Docker Desktop is off.

---

### Step 2 — Azurite (blob storage)

Azurite emulates Blob Storage on port **10000**. Contract files live in container `vendor-contracts`.

**Install Azurite once** (Node.js):

```powershell
npm install -g azurite
```

**Create a data folder once** (optional; keeps Azurite files in one place):

```powershell
mkdir pathto/azurite-data
```

**Start Azurite** (leave this terminal open):

```powershell
azurite --silent --location pathto/azurite-data
```

Default connection string in `.env` uses:

- Blob endpoint: `http://127.0.0.1:10000/devstoreaccount1`
- Account: `devstoreaccount1` (Azurite well-known key — safe for local only)

**Check:** After IVM starts, open **http://127.0.0.1:8000/blobs** to list contract blobs. Intake and vendor folders depend on this.

---

### Step 3 — Run the application

With Cosmos and Azurite up:

```powershell
cd pathto/IntelligentVendorMgmt_Foundry
.\.venv\Scripts\python -m ivm
```

**Check:** Log line like `Intelligent Vendor Management at http://127.0.0.1:8000`

| URL | Purpose |
| --- | --- |
| http://127.0.0.1:8000/ | Ask an agent |
| http://127.0.0.1:8000/monitor | Run monitoring cycle, approve drafts |
| http://127.0.0.1:8000/intake | Review/import vendors from blobs |
| http://127.0.0.1:8000/blobs | Browse `vendor-contracts` files |
| http://127.0.0.1:8000/api/health | Quick API health check |

On first start, if the ledger is empty, the app **seeds eight demo vendors** into Cosmos and sample `contract.txt` files into Azurite.

---

## Quick reference — ports

| Service | Port | Used for |
| --- | --- | --- |
| Cosmos DB Emulator | **8081** | `COSMOS_ENDPOINT` |
| Cosmos Explorer (some installs) | 1234 | Browser UI only |
| Azurite Blob | **10000** | `BLOB_CONNECTION` → `BlobEndpoint` |
| IVM | **8000** | `IVM_HOST` / `IVM_PORT` |

---

## Optional settings in `.env`

| Variable | Local tip |
| --- | --- |
| `AS_OF` | Fixed review date for demos (ISO, e.g. `2026-11-14`); empty = today |
| `MONITOR_INTERVAL_SECONDS` | `0` = cycles only when you click Run; `>0` = background scheduler |
| `MODEL_PROVIDER=template` | No Foundry; useful for testing ledger/UI — monitoring cycle still needs a configured provider if set to `foundry` |

---

## Troubleshooting

| Symptom | Likely fix |
| --- | --- |
| Connection refused on **8081** | Start Cosmos emulator / `docker start …` / start Docker Desktop |
| Blob or intake errors | Start Azurite; verify `BlobEndpoint=http://127.0.0.1:10000/...` in `.env` |
| Monitoring cycle **409** / model not configured | Fill Foundry fields in `.env` or set `MODEL_PROVIDER=template` only if you accept template behavior for model calls |
| `pytest` errors on Cosmos | Emulators must be running for integration tests |

---

## Run tests

```powershell
.\.venv\Scripts\python -m pytest
```

Cosmos emulator required for tests that create the FastAPI app with a real `Repository`.

---

## Docker image and Azure Container Registry (ACR)

Build from the project root. The image listens on **8000** (`IVM_HOST=0.0.0.0`). Pass secrets at **runtime** (Container Apps / App Service settings), not at build time.

```powershell
docker build -t ivm:latest .

# Optional local run (requires .env or -e flags for Cosmos, Blob, Foundry)
docker run --rm -p 8000:8000 --env-file .env ivm:latest
```

Push to ACR (replace names with yours):

```powershell
az acr login --name <acrName>
$ACR = "<acrName>.azurecr.io"
docker tag ivm:latest $ACR/ivm:latest
docker push $ACR/ivm:latest
```

In Azure, configure the same variables as `.env` (`COSMOS_*`, `BLOB_*`, Foundry, etc.). Container Apps often set **`PORT`**; the app uses `IVM_PORT` or `PORT`.

---

## Deploy to Azure Container Apps (existing app)

Use this after you have: **ACR** with image pushed, a **Container Apps environment**, and a **container app** resource created.

### 1. Image in ACR

```powershell
cd pathto/IntelligentVendorMgmt_Foundry
docker build -t ivm:latest .
az acr login --name <acrName>
docker tag ivm:latest <acrName>.azurecr.io/ivm:latest
docker push <acrName>.azurecr.io/ivm:latest
```

### 2. Wire the container app to ACR (portal)

1. Open your **Container App** → **Application** → **Containers**.
2. **Edit and deploy** (new revision):
   - **Image:** `<acrName>.azurecr.io/ivm:latest`
   - **CPU / Memory:** e.g. 0.25 CPU, 0.5 Gi (increase if cycles feel slow).
3. **Registry:** same subscription → select ACR → use **managed identity** (recommended) or ACR admin credentials.
   - If using identity: Container App → **Identity** → System assigned **On** → ACR → **Access control (IAM)** → add role **AcrPull** for that identity.

### 3. Ingress and port

| Setting | Value |
| --- | --- |
| Ingress | **Enabled**, **Accepting traffic from anywhere** (or internal per your policy) |
| **Target port** | **8000** |
| Transport | HTTP / Auto |

The Dockerfile sets `IVM_HOST=0.0.0.0`. Container Apps may inject `PORT`; the app binds to `IVM_PORT` or `PORT`.

### 4. Health probes (recommended)

Under **Health probes** (or Probes):

| Probe | Path | Port |
| --- | --- | --- |
| Startup / Liveness | `/api/health` | 8000 |

Failure here usually means Cosmos/Blob/Foundry env vars are missing and the app exits on startup.

### 5. Environment variables and secrets

Do **not** put secrets in the image. In the container app → **Containers** → **Environment variables**, add:

| Name | Notes |
| --- | --- |
| `COSMOS_ENDPOINT` | `https://<account>.documents.azure.com:443/` |
| `COSMOS_KEY` | Store as **secret**, reference in env |
| `COSMOS_DATABASE` | e.g. `ivm` |
| `COSMOS_SERVERLESS` | `true` or `false` per account |
| `BLOB_CONNECTION` | Full connection string (secret) |
| `BLOB_CONTAINER` | `vendor-contracts` |
| `MODEL_PROVIDER` | `foundry` |
| `FOUNDRY_PROJECT_ENDPOINT` | Project URL |
| `FOUNDRY_API_KEY` | Secret |
| `MODEL_NAME` | Chat deployment name |
| `MONITOR_INTERVAL_SECONDS` | `0` (manual cycles; saves Foundry cost) |
| `PROCUREMENT_LEAD` | Optional |

Optional: `AS_OF`, `MODEL_BASE_URL`, `MODEL_TEMPERATURE`.

**CLI example** (replace names):

```powershell
az containerapp secret set -n <appName> -g <rg> `
  --secrets cosmos-key="<COSMOS_KEY>" blob-conn="<BLOB_CONNECTION>" foundry-key="<FOUNDRY_API_KEY>"

az containerapp update -n <appName> -g <rg> `
  --image <acrName>.azurecr.io/ivm:latest `
  --target-port 8000 --ingress external `
  --set-env-vars `
    COSMOS_ENDPOINT=https://<account>.documents.azure.com:443/ `
    COSMOS_KEY=secretref:cosmos-key `
    COSMOS_DATABASE=ivm COSMOS_SERVERLESS=false `
    BLOB_CONNECTION=secretref:blob-conn BLOB_CONTAINER=vendor-contracts `
    MODEL_PROVIDER=foundry `
    FOUNDRY_PROJECT_ENDPOINT=https://<resource>.services.ai.azure.com/api/projects/<project> `
    FOUNDRY_API_KEY=secretref:foundry-key `
    MODEL_NAME=<deployment> MONITOR_INTERVAL_SECONDS=0
```

### 6. Cosmos networking (only if the app cannot connect)

**You often can skip this step.** New Cosmos accounts usually allow access from anywhere when you use a valid key.

#### Check whether you need to change anything

1. Portal → open your **Cosmos DB account** (the account resource, e.g. `test-cosmos-v1`, not the `ivm` database).
2. Left menu → **Settings** → **Networking** (some portals label it **Firewall and virtual networks**).

Look at **Public network access** / **Allow access from**:

| What you see | What it means for Container Apps |
| --- | --- |
| **All networks** (or public access enabled, no IP list) | **Nothing to do** — Container Apps can connect with `COSMOS_KEY`. |
| **Selected networks only** and a list of IPs | **You must allow Azure** or add an IP — see below. |

#### If you use “Selected networks” (firewall locked down)

On the same **Networking** page:

1. Under **Firewall**, find **Accept connections from within public Azure datacenters** (wording may vary) and turn it **On**, **or**
2. Add firewall IP **`0.0.0.0`** (Microsoft uses this to mean “trusted Azure datacenter traffic”), **or**
3. Add the **outbound IP** of your Container Apps environment (only if you enabled static egress on the environment).

Then click **Save** and wait up to ~15 minutes for the rule to apply.

**If you do not see** “Azure datacenters” or “0.0.0.0”:

- Switch **Allow access from** to **Selected networks**, add IP `0.0.0.0`, Save; or
- For a dev/demo account, set **Public network access** back to **All networks** (simplest).

**Portal-only links** (do not open the database Data Explorer by mistake): [Configure IP firewall](https://learn.microsoft.com/azure/cosmos-db/how-to-configure-firewall).

Empty Cosmos on first run is OK: the app **creates DB/containers and seeds demo vendors** when it starts successfully.

### 7. Create a new revision and verify

Save/deploy the revision. Then:

- `https://<your-app>.<region>.azurecontainerapps.io/api/health`
- `https://<your-app>.<region>.azurecontainerapps.io/monitor`

Check **Log stream** / **Console** if the revision fails: missing `COSMOS_KEY`, Cosmos firewall, or wrong `MODEL_NAME` are the usual causes.

**`binascii.Error` / invalid base64 on `COSMOS_KEY`:** the Primary Key in the Container App secret is truncated or has extra characters. Portal → Cosmos account → **Keys** → copy **Primary Key** again (full string, usually 88 characters). Update the Container App secret/env and create a new revision. `COSMOS_ENDPOINT` must be from the **same** account (e.g. `test-cosmos-v2` key with `test-cosmos-v2.documents.azure.com`, not v1).

### Upstream connect error / connection refused (browser or ingress)

Envoy returns this when **no process is listening** on the ingress **target port** (app crashed, still starting, or wrong port).

| Check | Action |
| --- | --- |
| **Log stream** | If Cosmos/blob errors repeat, fix env vars first—the app never reaches `uvicorn`. |
| **Ingress → Target port** | Must match what the app binds to. Use **8000** unless you set `PORT` / `IVM_PORT` to match. |
| **Revision status** | **Running** with **1+ replicas**; if **Failed** / restart loop, read console logs. |
| **Startup time** | First start creates Cosmos containers; increase **startup probe** failure threshold / initial delay if needed. |
| **Env `IVM_HOST`** | Must **not** be `127.0.0.1` in Container Apps (that causes connection refused). Remove it or set `0.0.0.0`. |

After fixing the Cosmos key, **create a new revision**. Rebuild/push the image if you want the latest port-binding fix (`PORT` before `IVM_PORT`).

### 8. Cost tips (Container Apps)

- **Min replicas:** `0` (scale to zero when idle) if cold start is acceptable.
- **Max replicas:** `1` for demos.
- Keep `MONITOR_INTERVAL_SECONDS=0`.

### 9. Update after code changes

Rebuild, push a new tag (or `latest`), then **Create new revision** with the updated image (or `az containerapp update --image ...`).