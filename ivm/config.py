from __future__ import annotations

import os
from dataclasses import dataclass
from datetime import date
from pathlib import Path

DEFAULT_COSMOS_DATABASE = "ivm"
DEFAULT_BLOB_CONTAINER = "vendor-contracts"


def load_dotenv(path: Path) -> None:
    """Load KEY=VALUE pairs without overriding variables already set in the environment."""
    if not path.exists():
        return
    for raw in path.read_text(encoding="utf-8").splitlines():
        line = raw.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        os.environ.setdefault(key.strip(), value.strip().strip('"').strip("'"))


def is_cosmos_emulator(endpoint: str) -> bool:
    lowered = endpoint.lower()
    return "localhost" in lowered or "127.0.0.1" in lowered


def _env_flag(name: str) -> bool:
    return os.environ.get(name, "").strip().lower() in {"1", "true", "yes", "on"}


def _optional_int(name: str) -> int | None:
    raw = os.environ.get(name, "").strip()
    if not raw:
        return None
    return int(raw)


def _normalize_secret(value: str) -> str:
    """Strip whitespace and surrounding quotes (common when pasting into portal secrets)."""
    cleaned = value.strip().replace("\r", "").replace("\n", "")
    if len(cleaned) >= 2 and cleaned[0] == cleaned[-1] and cleaned[0] in "\"'":
        cleaned = cleaned[1:-1].strip()
    return cleaned


def _require(name: str) -> str:
    value = _normalize_secret(os.environ.get(name, ""))
    if not value:
        raise ValueError(
            f"{name} is required. Set it in .env (see .env.example). "
            "Secrets and connection strings must not live in application code."
        )
    return value


def _require_cosmos_key() -> str:
    key = _require("COSMOS_KEY")
    if len(key) % 4 != 0:
        raise ValueError(
            f"COSMOS_KEY length ({len(key)}) is not valid base64. "
            "Re-copy the full Primary Key from the Cosmos account (Keys blade) into your "
            "Container App secret—no quotes, spaces, or line breaks. Endpoint and key must "
            "be from the same account."
        )
    return key


@dataclass(frozen=True)
class Settings:
    cosmos_endpoint: str
    cosmos_key: str
    cosmos_database: str
    cosmos_serverless: bool
    cosmos_database_throughput: int | None
    blob_connection_string: str
    blob_container: str
    as_of: date | None
    host: str
    port: int
    model_provider: str
    foundry_project_endpoint: str
    model_base_url: str
    model_api_key: str
    model_name: str
    model_temperature: float
    model_timeout_seconds: float
    procurement_lead: str
    monitor_interval_seconds: int

    def review_date(self) -> date:
        return date.today() if self.as_of is None else self.as_of

    @classmethod
    def from_env(cls) -> Settings:
        load_dotenv(Path.cwd() / ".env")
        as_of_raw = os.environ.get("AS_OF", "").strip()
        provider = os.environ.get("MODEL_PROVIDER", "template").strip().lower()
        api_key = (
            _normalize_secret(os.environ.get("MODEL_API_KEY", ""))
            or _normalize_secret(os.environ.get("FOUNDRY_API_KEY", ""))
            or _normalize_secret(os.environ.get("OPENAI_API_KEY", ""))
        )
        foundry_project_endpoint = os.environ.get("FOUNDRY_PROJECT_ENDPOINT", "").strip()
        model_base_url = os.environ.get("MODEL_BASE_URL", "").strip()
        if provider == "foundry" and not model_base_url:
            model_base_url = foundry_project_endpoint
        model_name = os.environ.get("MODEL_NAME", "").strip()
        if not model_name and provider == "openai":
            model_name = "gpt-4o-mini"
        cosmos_serverless = _env_flag("COSMOS_SERVERLESS")
        cosmos_database_throughput = _optional_int("COSMOS_DATABASE_THROUGHPUT")
        return cls(
            cosmos_endpoint=_require("COSMOS_ENDPOINT").rstrip("/") + "/",
            cosmos_key=_require_cosmos_key(),
            cosmos_database=os.environ.get("COSMOS_DATABASE", DEFAULT_COSMOS_DATABASE).strip(),
            cosmos_serverless=cosmos_serverless,
            cosmos_database_throughput=cosmos_database_throughput,
            blob_connection_string=_require("BLOB_CONNECTION"),  # normalized in _require
            blob_container=os.environ.get("BLOB_CONTAINER", DEFAULT_BLOB_CONTAINER).strip(),
            as_of=date.fromisoformat(as_of_raw) if as_of_raw else None,
            # 0.0.0.0 so ingress/load balancers can reach the process (required in Container Apps).
            host=_normalize_secret(os.environ.get("IVM_HOST", "")) or "0.0.0.0",
            # Container Apps sets PORT to the ingress target port; prefer it over IVM_PORT.
            port=int(os.environ.get("PORT") or os.environ.get("IVM_PORT", "8000")),
            model_provider=provider,
            foundry_project_endpoint=foundry_project_endpoint,
            model_base_url=model_base_url,
            model_api_key=api_key,
            model_name=model_name,
            model_temperature=float(os.environ.get("MODEL_TEMPERATURE", "0.2")),
            model_timeout_seconds=float(os.environ.get("MODEL_TIMEOUT_SECONDS", "60")),
            procurement_lead=os.environ.get(
                "PROCUREMENT_LEAD", "procurement.lead@enterprise.example"
            ).strip(),
            monitor_interval_seconds=int(os.environ.get("MONITOR_INTERVAL_SECONDS", "0")),
        )