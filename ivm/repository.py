"""Cosmos DB store. Each ledger table is its own container."""

from __future__ import annotations

import threading
from datetime import date
from typing import Any

from azure.cosmos import CosmosClient, PartitionKey
from azure.cosmos.exceptions import CosmosResourceNotFoundError

from ivm.config import is_cosmos_emulator
from ivm.domain import (
    Action,
    Certification,
    Contract,
    Cycle,
    Delivery,
    Document,
    EmailDraft,
    Finding,
    MasterData,
    Payment,
    PurchaseOrder,
    QualityIssue,
    SlaMetric,
    Vendor,
    VendorAssessment,
)

# Container name -> document field used as the partition key.
CONTAINERS = {
    "vendors": "id",
    "documents": "vendor_id",
    "certifications": "vendor_id",
    "contracts": "vendor_id",
    "purchase_orders": "vendor_id",
    "deliveries": "vendor_id",
    "quality_issues": "vendor_id",
    "slas": "vendor_id",
    "payments": "vendor_id",
    "cycles": "id",
    "findings": "cycle_id",
    "actions": "cycle_id",
    "assessments": "cycle_id",
}

MASTER_CONTAINERS = (
    "vendors",
    "documents",
    "certifications",
    "contracts",
    "purchase_orders",
    "deliveries",
    "quality_issues",
    "slas",
    "payments",
)
CYCLE_CONTAINERS = ("cycles", "findings", "actions", "assessments")


class Repository:
    """One Cosmos container for each vendor and cycle table."""

    def __init__(
        self,
        endpoint: str,
        key: str,
        database: str,
        *,
        serverless: bool = False,
        database_throughput: int | None = None,
    ) -> None:
        self.endpoint = endpoint.rstrip("/") + "/"
        self.database_name = database
        self._lock = threading.Lock()
        emulator = is_cosmos_emulator(endpoint)
        try:
            self.client = CosmosClient(
                self.endpoint,
                credential=key,
                connection_verify=not emulator,
            )
            self.database = self._open_database(database, serverless, database_throughput, emulator)
            self.containers = {
                name: self._open_container(name, field, serverless, database_throughput, emulator)
                for name, field in CONTAINERS.items()
            }
            self._flatten_legacy_documents()
        except Exception as exc:
            hint = (
                "Start the Cosmos DB emulator and check COSMOS_ENDPOINT and COSMOS_KEY in .env."
                if emulator
                else (
                    "Check COSMOS_ENDPOINT and COSMOS_KEY in .env, firewall rules, and throughput "
                    "(COSMOS_SERVERLESS or COSMOS_DATABASE_THROUGHPUT)."
                )
            )
            raise RuntimeError(f"Could not open Cosmos DB at {self.endpoint} {hint}") from exc

    def _open_database(
        self,
        database: str,
        serverless: bool,
        database_throughput: int | None,
        emulator: bool,
    ):
        if serverless or emulator:
            return self.client.create_database_if_not_exists(id=database)
        throughput = database_throughput if database_throughput is not None else 400
        return self.client.create_database_if_not_exists(id=database, offer_throughput=throughput)

    def _open_container(
        self,
        name: str,
        partition_field: str,
        serverless: bool,
        database_throughput: int | None,
        emulator: bool,
    ):
        kwargs: dict[str, Any] = {
            "id": name,
            "partition_key": PartitionKey(path=f"/{partition_field}"),
        }
        # Emulator: per-container throughput. Azure provisioned with shared DB throughput: omit here.
        if emulator and not serverless:
            kwargs["offer_throughput"] = 400
        return self.database.create_container_if_not_exists(**kwargs)

    def vendor_count(self) -> int:
        with self._lock:
            return self._count("vendors")

    def replace_master(self, data: MasterData) -> None:
        with self._lock:
            self._replace_master(data)

    def reset_demo(self, data: MasterData) -> None:
        with self._lock:
            for name in CYCLE_CONTAINERS:
                self._clear(name)
            self._replace_master(data)

    def load_master(self, as_of: date) -> MasterData:
        with self._lock:
            return self._load_master(as_of)

    def save_cycle(self, cycle: Cycle) -> None:
        with self._lock:
            self.containers["cycles"].upsert_item(_cycle_header(cycle))
            for index, finding in enumerate(cycle.findings):
                self.containers["findings"].upsert_item(_finding_doc(finding, cycle.id, index))
            for index, action in enumerate(cycle.actions):
                self.containers["actions"].upsert_item(_action_doc(action, index))
            for index, row in enumerate(cycle.assessments):
                self.containers["assessments"].upsert_item(
                    _assessment_doc(row, cycle.id, index)
                )

    def latest_cycle(self) -> Cycle | None:
        with self._lock:
            docs = self._read_all("cycles")
            if not docs:
                return None
            docs.sort(key=lambda item: (item["started_at"], item["id"]), reverse=True)
            return self._hydrate_cycle(docs[0])

    def get_cycle(self, cycle_id: str) -> Cycle | None:
        with self._lock:
            try:
                doc = self.containers["cycles"].read_item(item=cycle_id, partition_key=cycle_id)
            except CosmosResourceNotFoundError:
                return None
            return self._hydrate_cycle(doc)

    def list_cycles(self, limit: int = 8) -> list[dict[str, Any]]:
        with self._lock:
            docs = self._read_all("cycles")
            docs.sort(key=lambda item: (item["started_at"], item["id"]), reverse=True)
            return [
                {
                    "id": doc["id"],
                    "started_at": doc["started_at"],
                    "finding_count": doc["finding_count"],
                    "summary": doc["summary"],
                }
                for doc in docs[:limit]
            ]

    def approve_action(self, action_id: str, approved_at: str) -> bool:
        with self._lock:
            rows = list(
                self.containers["actions"].query_items(
                    "SELECT * FROM c WHERE c.id = @id",
                    parameters=[{"name": "@id", "value": action_id}],
                    enable_cross_partition_query=True,
                )
            )
            if not rows:
                return False
            action = rows[0]
            if action["status"] != "approved":
                action["status"] = "approved"
                action["approved_at"] = approved_at
                self.containers["actions"].replace_item(
                    item=action["id"],
                    body=action,
                )
            return True

    def add_intake(self, vendor: Vendor, document: Document, contract: Contract) -> None:
        """Add one vendor imported from a contract file. Existing ledger rows stay in place."""
        with self._lock:
            self.containers["vendors"].upsert_item(_vendor_doc(vendor))
            self.containers["documents"].upsert_item(
                _document_doc(document, self._count("documents"))
            )
            self.containers["contracts"].upsert_item(
                _contract_doc(contract, self._count("contracts"))
            )

    def delete_database(self) -> None:
        """Remove this database. Tests use it so each run starts empty."""
        try:
            self.client.delete_database(self.database_name)
        except Exception:
            return

    def _replace_master(self, data: MasterData) -> None:
        for name in MASTER_CONTAINERS:
            self._clear(name)
        for vendor in data.vendors:
            self.containers["vendors"].upsert_item(_vendor_doc(vendor))
        self._upsert_many("documents", [_document_doc(row, index) for index, row in enumerate(data.documents)])
        self._upsert_many(
            "certifications",
            [_certification_doc(row, index) for index, row in enumerate(data.certifications)],
        )
        self._upsert_many("contracts", [_contract_doc(row, index) for index, row in enumerate(data.contracts)])
        self._upsert_many(
            "purchase_orders",
            [_purchase_order_doc(row, index) for index, row in enumerate(data.purchase_orders)],
        )
        self._upsert_many("deliveries", [_delivery_doc(row, index) for index, row in enumerate(data.deliveries)])
        self._upsert_many(
            "quality_issues",
            [_quality_issue_doc(row, index) for index, row in enumerate(data.quality_issues)],
        )
        self._upsert_many("slas", [_sla_doc(row, index) for index, row in enumerate(data.slas)])
        self._upsert_many("payments", [_payment_doc(row, index) for index, row in enumerate(data.payments)])

    def _load_master(self, as_of: date) -> MasterData:
        vendors = [
            Vendor(
                id=doc["id"],
                name=doc["name"],
                category=doc["category"],
                status=doc["status"],
                country=doc["country"],
                contact_email=doc["contact_email"],
                owner_email=doc["owner_email"],
                unit_price=float(doc["unit_price"]),
                capacity_available=bool(doc["capacity_available"]),
            )
            for doc in _ordered(self._read_all("vendors"))
        ]
        documents = [
            Document(
                id=doc["id"],
                vendor_id=doc["vendor_id"],
                doc_type=doc["doc_type"],
                status=doc["status"],
                expires_on=_as_date(doc["expires_on"]),
            )
            for doc in _ordered(self._read_all("documents"))
        ]
        certifications = [
            Certification(
                id=doc["id"],
                vendor_id=doc["vendor_id"],
                name=doc["name"],
                issuer=doc["issuer"],
                status=doc["status"],
                expires_on=_as_date(doc["expires_on"]),
            )
            for doc in _ordered(self._read_all("certifications"))
        ]
        contracts = [
            Contract(
                id=doc["id"],
                vendor_id=doc["vendor_id"],
                reference=doc["reference"],
                title=doc["title"],
                start_on=date.fromisoformat(doc["start_on"]),
                end_on=date.fromisoformat(doc["end_on"]),
                annual_value=float(doc["annual_value"]),
                payment_terms_days=int(doc["payment_terms_days"]),
                termination_notice_days=int(doc["termination_notice_days"]),
                liability_cap=None if doc["liability_cap"] is None else float(doc["liability_cap"]),
                auto_renew=bool(doc["auto_renew"]),
                exclusivity=bool(doc["exclusivity"]),
                review_window_days=int(doc["review_window_days"]),
            )
            for doc in _ordered(self._read_all("contracts"))
        ]
        purchase_orders = [
            PurchaseOrder(
                id=doc["id"],
                vendor_id=doc["vendor_id"],
                reference=doc["reference"],
                amount=float(doc["amount"]),
                promised_on=date.fromisoformat(doc["promised_on"]),
                status=doc["status"],
            )
            for doc in _ordered(self._read_all("purchase_orders"))
        ]
        deliveries = [
            Delivery(
                id=doc["id"],
                vendor_id=doc["vendor_id"],
                po_id=doc["po_id"],
                promised_on=date.fromisoformat(doc["promised_on"]),
                actual_on=_as_date(doc["actual_on"]),
                quantity_ordered=int(doc["quantity_ordered"]),
                quantity_received=int(doc["quantity_received"]),
            )
            for doc in _ordered(self._read_all("deliveries"))
        ]
        quality_issues = [
            QualityIssue(
                id=doc["id"],
                vendor_id=doc["vendor_id"],
                severity=doc["severity"],
                status=doc["status"],
                opened_on=date.fromisoformat(doc["opened_on"]),
                description=doc["description"],
            )
            for doc in _ordered(self._read_all("quality_issues"))
        ]
        slas = [
            SlaMetric(
                id=doc["id"],
                vendor_id=doc["vendor_id"],
                metric=doc["metric"],
                target=float(doc["target"]),
                actual=_as_float(doc["actual"]),
                higher_is_better=bool(doc["higher_is_better"]),
            )
            for doc in _ordered(self._read_all("slas"))
        ]
        payments = [
            Payment(
                id=doc["id"],
                vendor_id=doc["vendor_id"],
                invoice_ref=doc["invoice_ref"],
                amount=float(doc["amount"]),
                due_on=date.fromisoformat(doc["due_on"]),
                paid_on=_as_date(doc["paid_on"]),
                status=doc["status"],
            )
            for doc in _ordered(self._read_all("payments"))
        ]
        return MasterData(
            as_of=as_of,
            vendors=tuple(sorted(vendors, key=lambda vendor: vendor.id)),
            documents=tuple(documents),
            certifications=tuple(certifications),
            contracts=tuple(contracts),
            purchase_orders=tuple(purchase_orders),
            deliveries=tuple(deliveries),
            quality_issues=tuple(quality_issues),
            slas=tuple(slas),
            payments=tuple(payments),
        )

    def _hydrate_cycle(self, doc: dict[str, Any]) -> Cycle:
        cycle_id = doc["id"]
        findings = _for_cycle(self._read_all("findings"), cycle_id)
        actions = _for_cycle(self._read_all("actions"), cycle_id)
        assessments = _for_cycle(self._read_all("assessments"), cycle_id)
        return Cycle(
            id=cycle_id,
            started_at=doc["started_at"],
            as_of=date.fromisoformat(doc["as_of"]),
            model_provider=doc["model_provider"],
            used_pretrained_model=bool(doc["used_pretrained_model"]),
            summary=doc["summary"],
            summary_prompt=doc["summary_prompt"],
            agents=tuple(doc["agents"]),
            model_note=doc["model_note"],
            findings=tuple(
                Finding(
                    id=row["id"],
                    agent=row["agent"],
                    vendor_id=row["vendor_id"],
                    severity=row["severity"],
                    title=row["title"],
                    detail=row["detail"],
                    recommendation=row["recommendation"],
                    evidence=dict(row["evidence"]),
                )
                for row in findings
            ),
            actions=tuple(
                Action(
                    id=row["id"],
                    cycle_id=row["cycle_id"],
                    finding_ids=tuple(row["finding_ids"]),
                    vendor_id=row["vendor_id"],
                    kind=row["kind"],
                    status=row["status"],
                    title=row["title"],
                    email=EmailDraft(
                        to=tuple(row["email"]["to"]),
                        cc=tuple(row["email"]["cc"]),
                        subject=row["email"]["subject"],
                        body=row["email"]["body"],
                        intent=row["email"]["intent"],
                    ),
                    model_prompt=row["model_prompt"],
                    model_provider=row["model_provider"],
                    used_pretrained_model=bool(row["used_pretrained_model"]),
                    approved_at=row["approved_at"],
                )
                for row in actions
            ),
            assessments=tuple(
                VendorAssessment(
                    vendor_id=row["vendor_id"],
                    risk_score=float(row["risk_score"]),
                    band=row["band"],
                    on_time_rate=_as_float(row["on_time_rate"]),
                    defect_rate=_as_float(row["defect_rate"]),
                    sla_breaches=int(row["sla_breaches"]),
                    compliance_gaps=int(row["compliance_gaps"]),
                    open_critical_issues=int(row["open_critical_issues"]),
                    days_to_contract_end=None
                    if row["days_to_contract_end"] is None
                    else int(row["days_to_contract_end"]),
                )
                for row in assessments
            ),
        )

    def _flatten_legacy_documents(self) -> None:
        """Move records that were nested inside vendor and cycle documents into their own containers."""
        for doc in self._read_all("vendors"):
            if "documents" not in doc:
                continue
            vendor_id = doc["id"]
            for name in (
                "documents",
                "certifications",
                "contracts",
                "purchase_orders",
                "deliveries",
                "quality_issues",
                "slas",
                "payments",
            ):
                for index, child in enumerate(doc.get(name) or []):
                    child["vendor_id"] = vendor_id
                    child["position"] = index
                    self.containers[name].upsert_item(child)
            self.containers["vendors"].replace_item(item=vendor_id, body=_vendor_fields(doc))
        for doc in self._read_all("cycles"):
            if "findings" not in doc:
                continue
            cycle_id = doc["id"]
            for index, finding in enumerate(doc.get("findings") or []):
                finding["cycle_id"] = cycle_id
                finding["position"] = index
                self.containers["findings"].upsert_item(finding)
            for index, action in enumerate(doc.get("actions") or []):
                action["cycle_id"] = cycle_id
                action["position"] = index
                self.containers["actions"].upsert_item(action)
            for index, assessment in enumerate(doc.get("assessments") or []):
                assessment["id"] = f"{cycle_id}-s{index:02d}"
                assessment["cycle_id"] = cycle_id
                assessment["position"] = index
                self.containers["assessments"].upsert_item(assessment)
            self.containers["cycles"].replace_item(item=cycle_id, body=_cycle_fields(doc))

    def _count(self, name: str) -> int:
        rows = list(
            self.containers[name].query_items(
                "SELECT VALUE COUNT(1) FROM c",
                enable_cross_partition_query=True,
            )
        )
        return int(rows[0]) if rows else 0

    def _read_all(self, name: str) -> list[dict[str, Any]]:
        return list(
            self.containers[name].query_items(
                "SELECT * FROM c",
                enable_cross_partition_query=True,
            )
        )

    def _clear(self, name: str) -> None:
        container = self.containers[name]
        key = CONTAINERS[name]
        for doc in self._read_all(name):
            container.delete_item(item=doc["id"], partition_key=doc[key])

    def _upsert_many(self, name: str, docs: list[dict[str, Any]]) -> None:
        container = self.containers[name]
        for doc in docs:
            container.upsert_item(doc)


def _ordered(docs: list[dict[str, Any]]) -> list[dict[str, Any]]:
    return sorted(docs, key=lambda doc: (doc.get("position", 0), doc["id"]))


def _for_cycle(docs: list[dict[str, Any]], cycle_id: str) -> list[dict[str, Any]]:
    return _ordered([doc for doc in docs if doc.get("cycle_id") == cycle_id])


def _iso(value: date | None) -> str | None:
    return None if value is None else value.isoformat()


def _as_date(value: str | None) -> date | None:
    return None if not value else date.fromisoformat(value)


def _as_float(value: float | None) -> float | None:
    return None if value is None else float(value)


def _vendor_fields(doc: dict[str, Any]) -> dict[str, Any]:
    return {
        "id": doc["id"],
        "name": doc["name"],
        "category": doc["category"],
        "status": doc["status"],
        "country": doc["country"],
        "contact_email": doc["contact_email"],
        "owner_email": doc["owner_email"],
        "unit_price": doc["unit_price"],
        "capacity_available": doc["capacity_available"],
    }


def _vendor_doc(vendor: Vendor) -> dict[str, Any]:
    return {
        "id": vendor.id,
        "name": vendor.name,
        "category": vendor.category,
        "status": vendor.status,
        "country": vendor.country,
        "contact_email": vendor.contact_email,
        "owner_email": vendor.owner_email,
        "unit_price": vendor.unit_price,
        "capacity_available": vendor.capacity_available,
    }


def _document_doc(row: Document, position: int) -> dict[str, Any]:
    return {
        "id": row.id,
        "vendor_id": row.vendor_id,
        "doc_type": row.doc_type,
        "status": row.status,
        "expires_on": _iso(row.expires_on),
        "position": position,
    }


def _certification_doc(row: Certification, position: int) -> dict[str, Any]:
    return {
        "id": row.id,
        "vendor_id": row.vendor_id,
        "name": row.name,
        "issuer": row.issuer,
        "status": row.status,
        "expires_on": _iso(row.expires_on),
        "position": position,
    }


def _contract_doc(row: Contract, position: int) -> dict[str, Any]:
    return {
        "id": row.id,
        "vendor_id": row.vendor_id,
        "reference": row.reference,
        "title": row.title,
        "start_on": _iso(row.start_on),
        "end_on": _iso(row.end_on),
        "annual_value": row.annual_value,
        "payment_terms_days": row.payment_terms_days,
        "termination_notice_days": row.termination_notice_days,
        "liability_cap": row.liability_cap,
        "auto_renew": row.auto_renew,
        "exclusivity": row.exclusivity,
        "review_window_days": row.review_window_days,
        "position": position,
    }


def _purchase_order_doc(row: PurchaseOrder, position: int) -> dict[str, Any]:
    return {
        "id": row.id,
        "vendor_id": row.vendor_id,
        "reference": row.reference,
        "amount": row.amount,
        "promised_on": _iso(row.promised_on),
        "status": row.status,
        "position": position,
    }


def _delivery_doc(row: Delivery, position: int) -> dict[str, Any]:
    return {
        "id": row.id,
        "vendor_id": row.vendor_id,
        "po_id": row.po_id,
        "promised_on": _iso(row.promised_on),
        "actual_on": _iso(row.actual_on),
        "quantity_ordered": row.quantity_ordered,
        "quantity_received": row.quantity_received,
        "position": position,
    }


def _quality_issue_doc(row: QualityIssue, position: int) -> dict[str, Any]:
    return {
        "id": row.id,
        "vendor_id": row.vendor_id,
        "severity": row.severity,
        "status": row.status,
        "opened_on": _iso(row.opened_on),
        "description": row.description,
        "position": position,
    }


def _sla_doc(row: SlaMetric, position: int) -> dict[str, Any]:
    return {
        "id": row.id,
        "vendor_id": row.vendor_id,
        "metric": row.metric,
        "target": row.target,
        "actual": row.actual,
        "higher_is_better": row.higher_is_better,
        "position": position,
    }


def _payment_doc(row: Payment, position: int) -> dict[str, Any]:
    return {
        "id": row.id,
        "vendor_id": row.vendor_id,
        "invoice_ref": row.invoice_ref,
        "amount": row.amount,
        "due_on": _iso(row.due_on),
        "paid_on": _iso(row.paid_on),
        "status": row.status,
        "position": position,
    }


def _cycle_fields(doc: dict[str, Any]) -> dict[str, Any]:
    return {
        "id": doc["id"],
        "started_at": doc["started_at"],
        "as_of": doc["as_of"],
        "model_provider": doc["model_provider"],
        "used_pretrained_model": doc["used_pretrained_model"],
        "summary": doc["summary"],
        "summary_prompt": doc["summary_prompt"],
        "agents": doc["agents"],
        "model_note": doc["model_note"],
        "finding_count": doc["finding_count"],
    }


def _cycle_header(cycle: Cycle) -> dict[str, Any]:
    return {
        "id": cycle.id,
        "started_at": cycle.started_at,
        "as_of": cycle.as_of.isoformat(),
        "model_provider": cycle.model_provider,
        "used_pretrained_model": cycle.used_pretrained_model,
        "summary": cycle.summary,
        "summary_prompt": cycle.summary_prompt,
        "agents": list(cycle.agents),
        "model_note": cycle.model_note,
        "finding_count": len(cycle.findings),
    }


def _finding_doc(finding: Finding, cycle_id: str, position: int) -> dict[str, Any]:
    return {
        "id": finding.id,
        "cycle_id": cycle_id,
        "agent": finding.agent,
        "vendor_id": finding.vendor_id,
        "severity": finding.severity,
        "title": finding.title,
        "detail": finding.detail,
        "recommendation": finding.recommendation,
        "evidence": finding.evidence,
        "position": position,
    }


def _action_doc(action: Action, position: int) -> dict[str, Any]:
    return {
        "id": action.id,
        "cycle_id": action.cycle_id,
        "finding_ids": list(action.finding_ids),
        "vendor_id": action.vendor_id,
        "kind": action.kind,
        "status": action.status,
        "title": action.title,
        "email": {
            "to": list(action.email.to),
            "cc": list(action.email.cc),
            "subject": action.email.subject,
            "body": action.email.body,
            "intent": action.email.intent,
        },
        "model_prompt": action.model_prompt,
        "model_provider": action.model_provider,
        "used_pretrained_model": action.used_pretrained_model,
        "approved_at": action.approved_at,
        "position": position,
    }


def _assessment_doc(row: VendorAssessment, cycle_id: str, position: int) -> dict[str, Any]:
    return {
        "id": f"{cycle_id}-s{position:02d}",
        "cycle_id": cycle_id,
        "vendor_id": row.vendor_id,
        "risk_score": row.risk_score,
        "band": row.band,
        "on_time_rate": row.on_time_rate,
        "defect_rate": row.defect_rate,
        "sla_breaches": row.sla_breaches,
        "compliance_gaps": row.compliance_gaps,
        "open_critical_issues": row.open_critical_issues,
        "days_to_contract_end": row.days_to_contract_end,
        "position": position,
    }
