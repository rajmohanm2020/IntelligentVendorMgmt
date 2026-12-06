"""Azure Blob Storage (cloud or Azurite) for vendor contract files."""

from __future__ import annotations

from azure.core.exceptions import ResourceExistsError, ResourceNotFoundError
from azure.storage.blob import BlobServiceClient

from ivm.domain import MasterData
from ivm.intake import TEMPLATE_CONTRACT, contract_text
from ivm.metrics import primary_contract


class BlobStore:
    """One container. Each vendor is a folder, and the contract is contract.txt inside it."""

    def __init__(self, connection_string: str, container: str) -> None:
        self.container_name = container
        try:
            self.service = BlobServiceClient.from_connection_string(connection_string)
            try:
                self.container = self.service.create_container(container)
            except ResourceExistsError:
                self.container = self.service.get_container_client(container)
        except Exception as exc:
            raise RuntimeError(
                "Could not open blob storage for the configured BLOB_CONNECTION. "
                "For local dev start Azurite and set BLOB_CONNECTION in .env; "
                "for Azure verify the connection string and container name."
            ) from exc

    def ensure_samples(self, data: MasterData) -> None:
        """Write a contract file for each ledger vendor when that folder is still empty."""
        self._write_if_missing("_template/contract.txt", TEMPLATE_CONTRACT)
        for vendor in data.vendors:
            path = f"{vendor.id}/contract.txt"
            if self._exists(path):
                continue
            self._write_if_missing(path, contract_text(vendor, primary_contract(data, vendor.id), data.as_of))

    def list_blobs(self) -> list[dict]:
        rows = [{"name": blob.name, "size": blob.size or 0} for blob in self.container.list_blobs()]
        rows.sort(key=lambda item: item["name"])
        return rows

    def folders(self) -> list[dict]:
        grouped: dict[str, list[str]] = {}
        for blob in self.container.list_blobs():
            name = blob.name
            if "/" not in name or name.startswith("_"):
                continue
            folder, filename = name.split("/", 1)
            if not filename or filename.endswith("/"):
                continue
            grouped.setdefault(folder, []).append(filename)
        return [
            {"folder": folder, "files": sorted(files)}
            for folder, files in sorted(grouped.items())
        ]

    def contract_file(self, folder: str, files: list[str]) -> str | None:
        by_lower = {name.lower(): name for name in files}
        if "contract.txt" in by_lower:
            return by_lower["contract.txt"]
        texts = [name for name in files if name.lower().endswith(".txt")]
        if len(texts) == 1:
            return texts[0]
        return None

    def read_text(self, path: str) -> str:
        try:
            payload = self.container.download_blob(path).readall()
        except ResourceNotFoundError as exc:
            raise FileNotFoundError(path) from exc
        return payload.decode("utf-8")

    def write_text(self, path: str, text: str) -> None:
        self.container.upload_blob(path, text.encode("utf-8"), overwrite=True)

    def delete_container(self) -> None:
        try:
            self.service.delete_container(self.container_name)
        except Exception:
            return

    def _exists(self, path: str) -> bool:
        try:
            self.container.get_blob_client(path).get_blob_properties()
        except ResourceNotFoundError:
            return False
        return True

    def _write_if_missing(self, path: str, text: str) -> None:
        if self._exists(path):
            return
        self.container.upload_blob(path, text.encode("utf-8"), overwrite=False)
