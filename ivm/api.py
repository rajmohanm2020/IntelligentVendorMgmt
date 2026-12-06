from __future__ import annotations

from datetime import datetime, timezone
from pathlib import Path

from fastapi import FastAPI, HTTPException
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles

from ivm.ask import AskRoutingError, answer_question
from ivm.blobs import BlobStore
from ivm.config import Settings, is_cosmos_emulator
from ivm.domain import AGENT_LABELS, INTENT_LABELS, Cycle, MasterData
from ivm.intake import IntakeError, parse_contract, review_vendor, vendor_id_from_folder
from ivm.llm import ModelNotConfigured, ModelProvider, load_model
from ivm.metrics import assess
from ivm.repository import Repository
from ivm.seed import build_demo
from ivm.service import run_cycle

STATIC = Path(__file__).resolve().parent / "static"


def create_app(settings: Settings | None = None) -> FastAPI:
    settings = settings or Settings.from_env()
    repo = Repository(
        settings.cosmos_endpoint,
        settings.cosmos_key,
        settings.cosmos_database,
        serverless=settings.cosmos_serverless,
        database_throughput=settings.cosmos_database_throughput,
    )
    if repo.vendor_count() == 0:
        repo.replace_master(build_demo(settings.review_date()))
    blobs = BlobStore(settings.blob_connection_string, settings.blob_container)
    blobs.ensure_samples(repo.load_master(settings.review_date()))
    model = load_model(settings)
    app = FastAPI(title="Intelligent Vendor Management")

    @app.middleware("http")
    async def revalidate_pages(request, call_next):
        response = await call_next(request)
        if not request.url.path.startswith("/api/"):
            response.headers["Cache-Control"] = "no-cache"
        return response

    app.state.settings = settings
    app.state.repo = repo
    app.state.blobs = blobs
    app.state.model = model

    @app.get("/api/health")
    def health() -> dict:
        return {
            "status": "ok",
            "store": "cosmos",
            "cosmos_target": "emulator" if is_cosmos_emulator(settings.cosmos_endpoint) else "azure",
            "cosmos_database": settings.cosmos_database,
            "blob_container": settings.blob_container,
            "vendors": repo.vendor_count(),
            "model_provider": model.name,
        }

    @app.get("/api/state")
    def state() -> dict:
        return build_state(repo, settings, model)

    @app.post("/api/cycles")
    def post_cycle() -> dict:
        try:
            run_cycle(repo, settings, model)
        except ModelNotConfigured as exc:
            raise HTTPException(status_code=409, detail=str(exc)) from exc
        return build_state(repo, settings, model)

    @app.get("/api/cycles/{cycle_id}")
    def get_cycle(cycle_id: str) -> dict:
        cycle = repo.get_cycle(cycle_id)
        if cycle is None:
            raise HTTPException(status_code=404, detail="Cycle not found.")
        names = _names(repo.load_master(settings.review_date()))
        return {"cycle": cycle_payload(cycle, names)}

    @app.post("/api/actions/{action_id}/approve")
    def approve(action_id: str) -> dict:
        stamp = datetime.now(timezone.utc).replace(microsecond=0).isoformat()
        if not repo.approve_action(action_id, stamp):
            raise HTTPException(status_code=404, detail="Action not found.")
        return build_state(repo, settings, model)

    @app.post("/api/demo/reset")
    def reset() -> dict:
        repo.reset_demo(build_demo(settings.review_date()))
        return build_state(repo, settings, model)

    @app.get("/api/ask")
    def ask(q: str = "") -> dict:
        question = q.strip()
        if not question:
            raise HTTPException(status_code=400, detail="Enter a question.")
        if len(question) > 500:
            raise HTTPException(status_code=400, detail="Ask in 500 characters or fewer.")
        data = repo.load_master(settings.review_date())
        try:
            return answer_question(data, question, model)
        except ModelNotConfigured as exc:
            raise HTTPException(status_code=409, detail=str(exc)) from exc
        except AskRoutingError as exc:
            raise HTTPException(status_code=502, detail=str(exc)) from exc

    @app.get("/api/blobs")
    def list_blobs() -> dict:
        return {"container": settings.blob_container, "blobs": blobs.list_blobs()}

    @app.get("/api/blobs/content")
    def blob_content(name: str = "") -> dict:
        blob_name = name.strip().lstrip("/")
        if not blob_name or ".." in blob_name or blob_name.startswith("/"):
            raise HTTPException(status_code=400, detail="Choose a file in the container.")
        try:
            text = blobs.read_text(blob_name)
        except FileNotFoundError as exc:
            raise HTTPException(status_code=404, detail="That file is not in the container.") from exc
        return {"name": blob_name, "text": text}

    @app.get("/api/intake")
    def list_intake() -> dict:
        data = repo.load_master(settings.review_date())
        known = {vendor.id for vendor in data.vendors}
        folders = []
        for item in blobs.folders():
            try:
                vendor_id = vendor_id_from_folder(item["folder"])
            except IntakeError:
                vendor_id = ""
            folders.append(
                {
                    "folder": item["folder"],
                    "files": item["files"],
                    "vendor_id": vendor_id,
                    "on_ledger": vendor_id in known,
                    "has_contract": blobs.contract_file(item["folder"], item["files"]) is not None,
                }
            )
        return {"container": settings.blob_container, "folders": folders}

    @app.get("/api/intake/review")
    def review_intake(folder: str) -> dict:
        return _review_folder(repo, blobs, settings, folder, import_new=False)

    @app.post("/api/intake/import")
    def import_intake(folder: str) -> dict:
        return _review_folder(repo, blobs, settings, folder, import_new=True)

    @app.get("/monitor")
    def monitor_page() -> FileResponse:
        return FileResponse(STATIC / "monitor.html")

    @app.get("/results")
    def results_page() -> FileResponse:
        return FileResponse(STATIC / "results.html")

    @app.get("/blobs")
    def blobs_page() -> FileResponse:
        return FileResponse(STATIC / "blobs.html")

    @app.get("/intake")
    def intake_page() -> FileResponse:
        return FileResponse(STATIC / "intake.html")

    @app.get("/")
    def home() -> FileResponse:
        return FileResponse(STATIC / "index.html")

    app.mount("/assets", StaticFiles(directory=str(STATIC)), name="assets")
    return app


def build_state(repo: Repository, settings: Settings, model: ModelProvider) -> dict:
    data = repo.load_master(settings.review_date())
    scored = assess(data)
    status = model.status()
    cycle = repo.latest_cycle()
    names = {vendor.id: vendor.name for vendor in data.vendors}
    vendors = sorted(data.vendors, key=lambda vendor: (-scored[vendor.id].score, vendor.name))
    return {
        "as_of": data.as_of.isoformat(),
        "model": {
            "provider": status.provider,
            "uses_pretrained_model": status.uses_pretrained_model,
            "configured": status.configured,
            "detail": status.detail,
        },
        "vendors": [_vendor_payload(vendor, scored[vendor.id]) for vendor in vendors],
        "cycle": None if cycle is None else cycle_payload(cycle, names),
        "history": repo.list_cycles(),
    }


def cycle_payload(cycle: Cycle, names: dict[str, str]) -> dict:
    return {
        "id": cycle.id,
        "started_at": cycle.started_at,
        "as_of": cycle.as_of.isoformat(),
        "model_provider": cycle.model_provider,
        "used_pretrained_model": cycle.used_pretrained_model,
        "summary": cycle.summary,
        "summary_prompt": cycle.summary_prompt,
        "model_note": cycle.model_note,
        "agents": [{"id": name, "label": AGENT_LABELS.get(name, name)} for name in cycle.agents],
        "findings": [
            {
                "id": finding.id,
                "agent": finding.agent,
                "agent_label": AGENT_LABELS.get(finding.agent, finding.agent),
                "vendor_id": finding.vendor_id,
                "vendor_name": names.get(finding.vendor_id, finding.vendor_id),
                "severity": finding.severity,
                "title": finding.title,
                "detail": finding.detail,
                "recommendation": finding.recommendation,
            }
            for finding in cycle.findings
        ],
        "actions": [
            {
                "id": action.id,
                "vendor_id": action.vendor_id,
                "vendor_name": names.get(action.vendor_id, action.vendor_id),
                "kind": action.kind,
                "kind_label": INTENT_LABELS.get(action.kind, action.kind),
                "status": action.status,
                "title": action.title,
                "approved_at": action.approved_at,
                "model_provider": action.model_provider,
                "used_pretrained_model": action.used_pretrained_model,
                "model_prompt": action.model_prompt,
                "email": {
                    "to": list(action.email.to),
                    "cc": list(action.email.cc),
                    "subject": action.email.subject,
                    "body": action.email.body,
                    "intent": action.email.intent,
                },
            }
            for action in cycle.actions
        ],
    }


def _vendor_payload(vendor, metrics) -> dict:
    return {
        "id": vendor.id,
        "name": vendor.name,
        "category": vendor.category,
        "status": vendor.status,
        "country": vendor.country,
        "contact_email": vendor.contact_email,
        "risk_score": metrics.score,
        "band": metrics.band,
        "on_time_percent": None if metrics.on_time_rate is None else round(metrics.on_time_rate * 100, 1),
        "defect_percent": metrics.defect_rate,
        "compliance_gaps": len(metrics.compliance_gaps),
        "gaps": [gap.label for gap in metrics.compliance_gaps],
        "drivers": list(metrics.drivers),
        "days_to_contract_end": metrics.days_to_contract_end,
        "contract_reference": metrics.contract_reference,
        "open_critical_issues": metrics.open_critical,
        "sla_breaches": len(metrics.sla_breaches),
    }


def _names(data: MasterData) -> dict[str, str]:
    return {vendor.id: vendor.name for vendor in data.vendors}


def _review_folder(repo: Repository, blobs: BlobStore, settings: Settings, folder: str, import_new: bool) -> dict:
    folder = folder.strip().strip("/")
    if not folder or "/" in folder or folder.startswith("_"):
        raise HTTPException(status_code=400, detail="Choose a vendor folder such as v-pine.")
    try:
        vendor_id = vendor_id_from_folder(folder)
    except IntakeError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    files = next((item["files"] for item in blobs.folders() if item["folder"] == folder), None)
    if files is None:
        raise HTTPException(
            status_code=404,
            detail=f"Folder {folder} is not in the {settings.blob_container} container.",
        )
    contract_name = blobs.contract_file(folder, files)
    if contract_name is None:
        raise HTTPException(
            status_code=400,
            detail=f"Add contract.txt to the {folder} folder, using the fields in _template/contract.txt.",
        )
    try:
        text = blobs.read_text(f"{folder}/{contract_name}")
    except FileNotFoundError as exc:
        raise HTTPException(status_code=404, detail="The contract file could not be read.") from exc
    data = repo.load_master(settings.review_date())
    known = {vendor.id for vendor in data.vendors}
    imported = False
    if vendor_id not in known:
        if not import_new:
            raise HTTPException(
                status_code=404,
                detail="This folder is not on the ledger yet. Import it to review the contract.",
            )
        try:
            parsed = parse_contract(folder, text)
        except IntakeError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        repo.add_intake(parsed.vendor, parsed.document, parsed.contract)
        imported = True
        data = repo.load_master(settings.review_date())
    review = review_vendor(data, vendor_id)
    review.update(
        {
            "folder": folder,
            "imported": imported,
            "document": {"name": contract_name, "path": f"{folder}/{contract_name}", "text": text},
        }
    )
    return review
