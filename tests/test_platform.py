from __future__ import annotations

import os
from dataclasses import replace
from datetime import date
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient

from ivm.agents.procurement import ProcurementAgent
from ivm.api import create_app
from ivm.ask import AskRoutingError, answer_question
from ivm.config import Settings
from ivm.llm import (
    FoundryModel,
    HttpChatModel,
    ModelCallError,
    ModelNotConfigured,
    ModelProvider,
    ModelRequest,
    ModelResponse,
    ModelStatus,
    OpenAIModel,
    TemplateModel,
    UnknownModelProvider,
    load_model,
)
from ivm.metrics import assess
from ivm.seed import build_demo
from ivm.supervisor import Supervisor

AS_OF = date(2026, 11, 14)
LEAD = "procurement.lead@enterprise.example"


def make_settings(**overrides) -> Settings:
    values = dict(
        cosmos_endpoint=os.environ.get("COSMOS_ENDPOINT", "").strip(),
        cosmos_key=os.environ.get("COSMOS_KEY", "").strip(),
        cosmos_database=f"ivm-{uuid4().hex[:12]}",
        cosmos_serverless=os.environ.get("COSMOS_SERVERLESS", "").strip().lower()
        in {"1", "true", "yes", "on"},
        cosmos_database_throughput=None,
        blob_connection_string=os.environ.get("BLOB_CONNECTION", "").strip(),
        blob_container=f"contracts-{uuid4().hex[:12]}",
        as_of=AS_OF,
        host="127.0.0.1",
        port=8000,
        model_provider="template",
        foundry_project_endpoint="",
        model_base_url="",
        model_api_key="",
        model_name="",
        model_temperature=0.2,
        model_timeout_seconds=30,
        procurement_lead=LEAD,
        monitor_interval_seconds=0,
    )
    values.update(overrides)
    return Settings(**values)


def test_template_model_returns_the_draft_without_a_pretrained_model():
    model = TemplateModel()
    response = model.complete(
        ModelRequest("rewrite_email", "system", "prompt", {"draft": "Keep this."})
    )
    assert response.text == "Keep this."
    assert response.uses_pretrained_model is False
    assert model.status().configured is True
    assert model.status().uses_pretrained_model is False


def test_http_model_refuses_to_run_when_unconfigured():
    model = HttpChatModel("", "", "")
    assert model.status().configured is False
    with pytest.raises(ModelNotConfigured):
        model.complete(ModelRequest("rewrite_email", "system", "prompt", {"draft": "x"}))


def test_http_payload_is_openai_compatible():
    model = HttpChatModel("http://localhost:11434/v1", "", "local-model", temperature=0.2)
    payload = model.payload(
        ModelRequest("cycle_summary", "Be precise.", "Draft:\nHello", {"draft": "Hello"})
    )
    assert payload["model"] == "local-model"
    assert payload["temperature"] == 0.2
    assert payload["messages"][0] == {"role": "system", "content": "Be precise."}
    assert payload["messages"][1]["role"] == "user"
    assert model.endpoint() == "http://localhost:11434/v1/chat/completions"
    assert model.status().configured is True
    assert model.status().uses_pretrained_model is True


def test_foundry_model_configuration_and_endpoint():
    project = "https://my-resource.services.ai.azure.com/api/projects/ivm-demo"
    unconfigured = FoundryModel(project, "", "")
    assert unconfigured.status().configured is False
    assert unconfigured.name == "foundry"

    configured = FoundryModel(project, "foundry-key", "gpt-4o-mini")
    assert configured.status().configured is True
    assert configured.headers()["Authorization"] == "Bearer foundry-key"
    assert (
        configured.endpoint()
        == "https://my-resource.services.ai.azure.com/api/projects/ivm-demo/openai/v1/chat/completions"
    )

    override = FoundryModel(
        project,
        "foundry-key",
        "gpt-4o",
        base_url="https://my-resource.services.ai.azure.com/openai/v1",
    )
    assert override.endpoint() == "https://my-resource.services.ai.azure.com/openai/v1/chat/completions"


def test_openai_model_configuration_and_defaults():
    unconfigured = OpenAIModel("")
    assert unconfigured.status().configured is False
    assert unconfigured.name == "openai"
    assert unconfigured.model_name == "gpt-4o-mini"
    assert unconfigured.endpoint() == "https://api.openai.com/v1/chat/completions"

    configured = OpenAIModel("test-openai-key")
    assert configured.status().configured is True
    assert configured.headers()["Authorization"] == "Bearer test-openai-key"


def test_load_model_supports_all_providers():
    settings_openai = make_settings(model_provider="openai", model_api_key="key")
    assert isinstance(load_model(settings_openai), OpenAIModel)

    settings_foundry = make_settings(
        model_provider="foundry",
        foundry_project_endpoint="https://r.services.ai.azure.com/api/projects/p",
        model_api_key="key",
        model_name="gpt-4o-mini",
    )
    assert isinstance(load_model(settings_foundry), FoundryModel)

    settings_http = make_settings(
        model_provider="http",
        model_base_url="http://localhost:11434/v1",
        model_name="m",
    )
    assert isinstance(load_model(settings_http), HttpChatModel)

    settings_template = make_settings(model_provider="template")
    assert isinstance(load_model(settings_template), TemplateModel)


def test_gemini_provider_is_rejected():
    with pytest.raises(UnknownModelProvider, match="no longer supported"):
        load_model(make_settings(model_provider="gemini"))


def test_risk_bands_separate_disruption_from_clean_vendors():
    scored = assess(build_demo(AS_OF))
    assert scored["v-apex"].band == "high"
    assert scored["v-apex"].score >= 70
    assert scored["v-redhawk"].band == "medium"
    assert scored["v-kelso"].band == "low"
    assert scored["v-northline"].band == "low"
    assert scored["v-harbor"].band == "low"
    assert scored["v-apex"].score > scored["v-redhawk"].score > scored["v-northline"].score


def test_supervisor_prepares_unsent_emails_for_the_demo_ledger():
    data = build_demo(AS_OF)
    cycle = Supervisor(TemplateModel(), LEAD).run(data)
    assert cycle.used_pretrained_model is False
    assert cycle.model_provider == "template"
    assert "None were sent." in cycle.summary
    assert "Do not invent" in cycle.summary_prompt

    by_vendor = {action.vendor_id: action for action in cycle.actions}
    assert set(by_vendor) == {"v-apex", "v-harbor", "v-orion", "v-kelso", "v-redhawk"}
    assert by_vendor["v-apex"].kind == "escalation"
    assert by_vendor["v-harbor"].kind == "follow_up"
    assert by_vendor["v-orion"].kind == "follow_up"
    assert by_vendor["v-kelso"].kind == "reminder"
    assert by_vendor["v-redhawk"].kind == "reminder"

    apex_vendor = data.vendor("v-apex")
    apex = by_vendor["v-apex"]
    assert LEAD in apex.email.to
    assert apex_vendor.contact_email not in apex.email.to
    assert "Brightcircuit" in apex.email.body
    assert "It has not been sent." in apex.email.body
    assert "Do not invent" in apex.model_prompt
    assert apex.email.body in apex.model_prompt

    harbor = next(finding for finding in cycle.findings if finding.vendor_id == "v-harbor")
    assert harbor.agent == "onboarding"
    assert harbor.severity == "high"
    assert "Insurance certificate is missing" in harbor.detail

    kelso = next(
        finding for finding in cycle.findings if finding.vendor_id == "v-kelso" and finding.agent == "contract"
    )
    assert kelso.evidence["days_to_end"] == 18
    assert kelso.evidence["unfavorable"] == []
    assert "18 days" in by_vendor["v-kelso"].email.subject

    apex_risk = next(
        finding for finding in cycle.findings if finding.vendor_id == "v-apex" and finding.agent == "risk"
    )
    assert apex_risk.evidence["band"] == "high"
    apex_performance = next(
        finding
        for finding in cycle.findings
        if finding.vendor_id == "v-apex" and finding.agent == "performance"
    )
    assert apex_performance.severity == "critical"
    alternates = next(
        finding for finding in cycle.findings if finding.vendor_id == "v-apex" and finding.agent == "procurement"
    )
    assert alternates.evidence["alternates"][0]["vendor_id"] == "v-bright"
    redhawk = next(
        finding
        for finding in cycle.findings
        if finding.vendor_id == "v-redhawk" and finding.agent == "procurement"
    )
    assert [item["vendor_id"] for item in redhawk.evidence["alternates"]] == ["v-northline", "v-summit"]
    assert any("ISO 9001" in finding.title for finding in cycle.findings if finding.vendor_id == "v-apex")


def test_procurement_reports_when_no_alternate_qualifies():
    data = build_demo(AS_OF)
    narrowed = replace(data, vendors=tuple(vendor for vendor in data.vendors if vendor.id != "v-bright"))
    findings = ProcurementAgent().analyze(narrowed)
    apex = next(finding for finding in findings if finding.vendor_id == "v-apex")
    assert apex.evidence["alternates"] == []
    assert "No qualified alternate" in apex.title


def test_home_page_and_ledger_load(client):
    page = client.get("/")
    assert page.status_code == 200
    assert "Intelligent Vendor Onboarding and Management system" in page.text
    assert 'action="/results"' in page.text
    assert "getting expired within the next 15 days" in page.text
    assert 'href="/monitor"' in page.text
    assert 'href="/intake"' in page.text
    assert 'href="/blobs"' in page.text
    blob_page = client.get("/blobs")
    assert blob_page.status_code == 200
    assert "Select a file to read it." in blob_page.text
    names = [item["name"] for item in client.get("/api/blobs").json()["blobs"]]
    assert "v-northline/contract.txt" in names
    assert "_template/contract.txt" in names
    assert "/assets/app.js" not in page.text
    monitor = client.get("/monitor")
    assert monitor.status_code == 200
    assert 'id="run"' in monitor.text
    assert "/assets/app.js" in monitor.text
    assert client.get("/assets/app.js").status_code == 200
    assert client.get("/assets/styles.css").status_code == 200
    state = client.get("/api/state")
    assert state.status_code == 200
    body = state.json()
    assert body["cycle"] is None
    assert len(body["vendors"]) == 8
    assert body["model"]["provider"] == "template"
    assert body["model"]["uses_pretrained_model"] is False


def test_cycle_approval_does_not_send_mail_and_keeps_history(client):
    first = client.post("/api/cycles")
    assert first.status_code == 200
    cycle = first.json()["cycle"]
    assert cycle["used_pretrained_model"] is False
    assert "None were sent." in cycle["summary"]
    apex = next(action for action in cycle["actions"] if action["vendor_id"] == "v-apex")
    assert apex["status"] == "draft"
    assert "ap@apex.vendor.example" not in apex["email"]["to"]
    approved = client.post(f"/api/actions/{apex['id']}/approve")
    assert approved.status_code == 200
    stored = next(action for action in approved.json()["cycle"]["actions"] if action["id"] == apex["id"])
    assert stored["status"] == "approved"
    assert stored["approved_at"]
    assert client.post(f"/api/actions/{apex['id']}/approve").status_code == 200
    assert client.post("/api/actions/missing/approve").status_code == 404
    second = client.post("/api/cycles")
    assert len(second.json()["history"]) == 2


def test_reset_drops_cycles_and_reseeds_vendors(client):
    assert client.post("/api/cycles").status_code == 200
    reset = client.post("/api/demo/reset")
    assert reset.status_code == 200
    body = reset.json()
    assert body["cycle"] is None
    assert len(body["vendors"]) == 8


def test_expiry_question_uses_the_asked_window(client):
    fifteen = client.get(
        "/api/ask",
        params={"q": "the list of vendors getting expired within the next 15 days"},
    )
    assert fifteen.status_code == 200
    body = fifteen.json()
    assert body["used_pretrained_model"] is False
    assert [agent["id"] for agent in body["agents"]] == ["contract", "onboarding"]
    assert body["rows"] == []
    assert "next 15 days" in body["answer"]
    assert "Kelso Packaging" in body["answer"]

    thirty = client.get("/api/ask", params={"q": "vendors expiring within the next 30 days"})
    rows = thirty.json()["rows"]
    vendors = {row[0] for row in rows}
    assert "Kelso Packaging" in vendors
    assert "Apex Components" in vendors
    assert "Northline Logistics" not in vendors
    assert any(row[2] == "Contract CTR-218" and row[4] == "18" for row in rows)
    assert any(row[2] == "Certificate ISO 9001" and row[4] == "20" for row in rows)


def test_high_risk_question_calls_the_risk_agent(client):
    response = client.get("/api/ask", params={"q": "high disruption risk vendors"})
    assert response.status_code == 200
    body = response.json()
    assert body["agents"] == [{"id": "risk", "label": "Vendor risk prediction"}]
    assert [row[0] for row in body["rows"]] == ["Apex Components"]
    assert body["rows"][0][3] == "high"


def test_list_all_vendors_question(client):
    response = client.get("/api/ask", params={"q": "Please provide the list of all vendors"})
    assert response.status_code == 200
    body = response.json()
    assert body["intent"] == "vendors"
    assert [agent["id"] for agent in body["agents"]] == ["supervisor"]
    assert len(body["rows"]) == 8
    assert "tracks 8 vendors" in body["answer"]
    names = [row[0] for row in body["rows"]]
    assert "Apex Components" in names
    assert "Northline Logistics" in names
    assert body["columns"] == [
        "Vendor",
        "Category",
        "Status",
        "Country",
        "Risk Band",
        "Disruption Score",
        "Owner",
    ]


def test_results_page_is_separate_from_the_ledger(client):
    page = client.get("/results", params={"q": "high disruption risk vendors"})
    assert page.status_code == 200
    assert "Results" in page.text
    assert "/assets/results.js" in page.text
    assert "Back to home" in page.text


def test_ask_uses_rules_only_for_template_provider():
    result = answer_question(
        build_demo(AS_OF),
        "high disruption risk vendors",
        TemplateModel(),
    )
    assert result["used_pretrained_model"] is False
    assert result["agents"][0]["id"] == "risk"


def test_ask_requires_model_routing_when_provider_uses_a_model():
    class Broken(ModelProvider):
        name = "foundry"
        uses_pretrained_model = True

        def status(self):
            return ModelStatus("foundry", True, True, "ready")

        def complete(self, request):
            raise ModelCallError("simulated outage")

    with pytest.raises(AskRoutingError):
        answer_question(build_demo(AS_OF), "which vendors are high risk?", Broken())


def test_configured_model_can_choose_the_agent(tmp_path):
    class FixedRouter(ModelProvider):
        name = "http"
        uses_pretrained_model = True

        def status(self):
            return ModelStatus("http", True, True, "ready")

        def complete(self, request):
            assert request.task == "route_question"
            return ModelResponse(
                '{"intent":"expiring","days":18,"item":"contract","include_past":false,"band":null,"vendor_name":null}',
                "http",
                True,
            )

    result = answer_question(
        build_demo(AS_OF),
        "the list of vendors getting expired within the next 15 days",
        FixedRouter(),
    )
    assert result["used_pretrained_model"] is True
    assert [agent["id"] for agent in result["agents"]] == ["contract"]
    assert [row[0] for row in result["rows"]] == ["Kelso Packaging"]


def test_unconfigured_http_provider_does_not_store_a_cycle():
    if not os.environ.get("COSMOS_KEY", "").strip():
        pytest.skip("Set COSMOS_* and BLOB_CONNECTION in .env for integration tests.")
    app = create_app(
        make_settings(
            model_provider="http",
            model_base_url="",
            model_name="",
        )
    )
    try:
        with TestClient(app) as client:
            response = client.post("/api/cycles")
            assert response.status_code == 409
            assert "MODEL_BASE_URL" in response.json()["detail"]
            assert client.get("/api/state").json()["cycle"] is None
            assert len(client.get("/api/state").json()["vendors"]) == 8
    finally:
        app.state.repo.delete_database()
        app.state.blobs.delete_container()


def test_new_blob_folder_is_imported_and_reviewed(client):
    listed = client.get("/api/intake")
    assert listed.status_code == 200
    folders = listed.json()["folders"]
    assert listed.json()["container"].startswith("contracts-")
    northline = next(item for item in folders if item["folder"] == "v-northline")
    assert northline["on_ledger"] is True
    assert "contract.txt" in northline["files"]

    contract = """Vendor: Pine Materials
Category: Raw Materials
Status: onboarding
Country: Canada
Contact email: ap@pine.vendor.example
Owner email: raw.owner@enterprise.example
Unit price: 5.50
Capacity available: yes
Contract reference: CTR-PINE-1
Contract title: Raw materials supply agreement
Start: 2026-01-01
End: 2026-12-01
Annual value: 250000
Payment terms days: 75
Termination notice days: 10
Liability cap: none
Auto renew: yes
Exclusivity: yes
Review window days: 0
"""
    client.app.state.blobs.write_text("v-pine/contract.txt", contract)
    imported = client.post("/api/intake/import", params={"folder": "v-pine"})
    assert imported.status_code == 200
    body = imported.json()
    assert body["imported"] is True
    assert body["vendor"]["name"] == "Pine Materials"
    assert body["contract"]["reference"] == "CTR-PINE-1"
    assert any(finding["agent"] == "onboarding" for finding in body["findings"])
    assert any(finding["agent"] == "contract" for finding in body["findings"])
    assert "CTR-PINE-1" in body["document"]["text"]
    names = {vendor["name"] for vendor in client.get("/api/state").json()["vendors"]}
    assert "Pine Materials" in names

    again = client.post("/api/intake/import", params={"folder": "v-pine"})
    assert again.status_code == 200
    assert again.json()["imported"] is False
    assert len(client.get("/api/state").json()["vendors"]) == 9
