from __future__ import annotations

import os
from dataclasses import dataclass
from datetime import date
from pathlib import Path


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


# Public key published by Microsoft for the local Cosmos DB emulator.
LOCAL_COSMOS_ENDPOINT = "http://localhost:8081/"
LOCAL_COSMOS_KEY = (
    "C2y6yDjf5/R+ob0N8A7Cgv30VRDJIWEHLM+4QDU5DE2nQ9nDuVTqobD4b8mGGyPMbIZnqyMsEcaGQy67XIw/Jw=="
)

# Public account published by Microsoft for the local Azurite blob emulator.
LOCAL_BLOB_CONNECTION = (
    "DefaultEndpointsProtocol=http;AccountName=devstoreaccount1;"
    "AccountKey=Eby8vdM02xNOcqFlqUwJPLlmEtlCDXJ1OUzFT50uSRZ6IFsuFq2UVErCz4I6tq/K1SZFPTOtr/KBHBeksoGMGw==;"
    "BlobEndpoint=http://127.0.0.1:10000/devstoreaccount1;"
)
LOCAL_BLOB_CONTAINER = "vendor-contracts"


@dataclass(frozen=True)
class Settings:
    cosmos_endpoint: str
    cosmos_key: str
    cosmos_database: str
    blob_connection_string: str
    blob_container: str
    as_of: date | None
    host: str
    port: int
    model_provider: str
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
            os.environ.get("MODEL_API_KEY", "").strip()
            or os.environ.get("GEMINI_API_KEY", "").strip()
            or os.environ.get("OPENAI_API_KEY", "").strip()
        )
        model_name = os.environ.get("MODEL_NAME", "").strip()
        if not model_name:
            if provider == "gemini":
                model_name = "gemini-flash-lite-latest"
            elif provider == "openai":
                model_name = "gpt-4o-mini"
        return cls(
            cosmos_endpoint=os.environ.get("COSMOS_ENDPOINT", LOCAL_COSMOS_ENDPOINT).strip(),
            cosmos_key=os.environ.get("COSMOS_KEY", LOCAL_COSMOS_KEY).strip(),
            cosmos_database=os.environ.get("COSMOS_DATABASE", "ivm").strip(),
            blob_connection_string=os.environ.get("BLOB_CONNECTION", LOCAL_BLOB_CONNECTION).strip(),
            blob_container=os.environ.get("BLOB_CONTAINER", LOCAL_BLOB_CONTAINER).strip(),
            as_of=date.fromisoformat(as_of_raw) if as_of_raw else None,
            host=os.environ.get("IVM_HOST", "127.0.0.1"),
            port=int(os.environ.get("IVM_PORT", "8000")),
            model_provider=provider,
            model_base_url=os.environ.get("MODEL_BASE_URL", "").strip(),
            model_api_key=api_key,
            model_name=model_name,
            model_temperature=float(os.environ.get("MODEL_TEMPERATURE", "0.2")),
            model_timeout_seconds=float(os.environ.get("MODEL_TIMEOUT_SECONDS", "60")),
            procurement_lead=os.environ.get(
                "PROCUREMENT_LEAD", "procurement.lead@enterprise.example"
            ).strip(),
            monitor_interval_seconds=int(os.environ.get("MONITOR_INTERVAL_SECONDS", "0")),
        )
