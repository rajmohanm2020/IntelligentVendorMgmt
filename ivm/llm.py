"""Model seam.

Agents always call ModelProvider.complete. The default provider fills the draft
the agent already prepared and loads no pretrained weights. Set MODEL_PROVIDER=foundry
for Microsoft Foundry, or MODEL_PROVIDER=http for another OpenAI-compatible endpoint.
"""

from __future__ import annotations

import json
import urllib.error
import urllib.request
from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from typing import Any

from ivm.config import Settings


class ModelError(Exception):
    pass


class ModelNotConfigured(ModelError):
    pass


class ModelCallError(ModelError):
    pass


class UnknownModelProvider(ModelError):
    pass


@dataclass(frozen=True)
class ModelRequest:
    task: str
    system: str
    prompt: str
    context: dict[str, Any] = field(default_factory=dict)


@dataclass(frozen=True)
class ModelResponse:
    text: str
    provider: str
    uses_pretrained_model: bool


@dataclass(frozen=True)
class ModelStatus:
    provider: str
    uses_pretrained_model: bool
    configured: bool
    detail: str


class ModelProvider(ABC):
    name: str
    uses_pretrained_model: bool

    @abstractmethod
    def status(self) -> ModelStatus:
        raise NotImplementedError

    @abstractmethod
    def complete(self, request: ModelRequest) -> ModelResponse:
        raise NotImplementedError


class TemplateModel(ModelProvider):
    """Deterministic pass-through. Keeps the agent draft and does not call a model."""

    name = "template"
    uses_pretrained_model = False

    def status(self) -> ModelStatus:
        return ModelStatus(
            provider=self.name,
            uses_pretrained_model=False,
            configured=True,
            detail=(
                "Using deterministic templates. No pretrained model is loaded. "
                "Set MODEL_PROVIDER=http with MODEL_BASE_URL and MODEL_NAME when an "
                "OpenAI-compatible model should rewrite summaries and emails."
            ),
        )

    def complete(self, request: ModelRequest) -> ModelResponse:
        draft = request.context.get("draft")
        if not isinstance(draft, str):
            raise ModelError("Template provider requires context['draft'].")
        return ModelResponse(text=draft, provider=self.name, uses_pretrained_model=False)


class HttpChatModel(ModelProvider):
    """OpenAI-compatible /chat/completions client. Idle until base URL and model name are set."""

    name = "http"
    uses_pretrained_model = True

    def __init__(
        self,
        base_url: str,
        api_key: str,
        model_name: str,
        temperature: float = 0.2,
        timeout_seconds: float = 60,
    ) -> None:
        self.base_url = base_url.strip()
        self.api_key = api_key.strip()
        self.model_name = model_name.strip()
        self.temperature = temperature
        self.timeout_seconds = timeout_seconds

    def status(self) -> ModelStatus:
        if self.base_url and self.model_name:
            return ModelStatus(
                provider=self.name,
                uses_pretrained_model=True,
                configured=True,
                detail=(
                    f"OpenAI-compatible endpoint configured at {self.base_url} "
                    f"for model '{self.model_name}'. Cycles send prompts there."
                ),
            )
        return ModelStatus(
            provider=self.name,
            uses_pretrained_model=True,
            configured=False,
            detail=(
                "MODEL_PROVIDER=http but MODEL_BASE_URL or MODEL_NAME is empty. "
                "No cycle will run until both are set, or switch MODEL_PROVIDER back to template."
            ),
        )

    def payload(self, request: ModelRequest) -> dict[str, Any]:
        body: dict[str, Any] = {
            "model": self.model_name,
            "temperature": self.temperature,
            "messages": [
                {"role": "system", "content": request.system},
                {"role": "user", "content": request.prompt},
            ],
        }
        if request.task == "route_question":
            body["response_format"] = {"type": "json_object"}
            body["temperature"] = min(self.temperature, 0.1)
        return body

    def endpoint(self) -> str:
        base = self.base_url.rstrip("/")
        if base.endswith("/chat/completions"):
            return base
        return base + "/chat/completions"

    def headers(self) -> dict[str, str]:
        headers = {"Content-Type": "application/json"}
        if self.api_key:
            headers["Authorization"] = f"Bearer {self.api_key}"
        return headers

    def complete(self, request: ModelRequest) -> ModelResponse:
        status = self.status()
        if not status.configured:
            raise ModelNotConfigured(status.detail)
        body = json.dumps(self.payload(request)).encode("utf-8")
        http_request = urllib.request.Request(
            self.endpoint(),
            data=body,
            headers=self.headers(),
            method="POST",
        )
        try:
            with urllib.request.urlopen(http_request, timeout=self.timeout_seconds) as response:
                raw = json.loads(response.read().decode("utf-8"))
        except urllib.error.HTTPError as exc:
            detail = exc.read().decode("utf-8", errors="replace")[:500]
            raise ModelCallError(f"Model endpoint returned {exc.code}: {detail}") from exc
        except urllib.error.URLError as exc:
            raise ModelCallError(f"Model endpoint unreachable: {exc.reason}") from exc
        try:
            text = raw["choices"][0]["message"]["content"]
        except (KeyError, IndexError, TypeError) as exc:
            raise ModelCallError("Model endpoint returned an unexpected payload.") from exc
        return ModelResponse(text=str(text).strip(), provider=self.name, uses_pretrained_model=True)


class FoundryModel(HttpChatModel):
    """Microsoft Foundry deployment via the project OpenAI v1 chat completions route.

    Set FOUNDRY_PROJECT_ENDPOINT to the project URL from the Foundry portal, for example
    https://<resource>.services.ai.azure.com/api/projects/<project-name>
    MODEL_NAME must match the deployment name in the project.
    """

    name = "foundry"

    def __init__(
        self,
        project_endpoint: str,
        api_key: str,
        model_name: str = "",
        base_url: str = "",
        temperature: float = 0.2,
        timeout_seconds: float = 60,
    ) -> None:
        resolved_base = (base_url or project_endpoint).strip()
        super().__init__(
            base_url=FoundryModel.normalize_base_url(resolved_base),
            api_key=api_key.strip(),
            model_name=model_name.strip(),
            temperature=temperature,
            timeout_seconds=timeout_seconds,
        )
        self._project_endpoint = project_endpoint.strip()

    @staticmethod
    def normalize_base_url(endpoint: str) -> str:
        base = endpoint.strip().rstrip("/")
        if not base:
            return ""
        if base.endswith("/chat/completions"):
            base = base[: -len("/chat/completions")].rstrip("/")
        if base.endswith("/openai/v1"):
            return base
        if base.endswith("/openai"):
            return base + "/v1"
        return base + "/openai/v1"

    def status(self) -> ModelStatus:
        if self.base_url and self.api_key and self.model_name:
            return ModelStatus(
                provider=self.name,
                uses_pretrained_model=True,
                configured=True,
                detail=(
                    f"Microsoft Foundry configured (deployment '{self.model_name}' at {self.base_url}). "
                    "Agents and natural language questions route through Foundry."
                ),
            )
        missing: list[str] = []
        if not self.api_key:
            missing.append("FOUNDRY_API_KEY or MODEL_API_KEY")
        if not self.base_url:
            missing.append("FOUNDRY_PROJECT_ENDPOINT or MODEL_BASE_URL")
        if not self.model_name:
            missing.append("MODEL_NAME (Foundry deployment name)")
        return ModelStatus(
            provider=self.name,
            uses_pretrained_model=True,
            configured=False,
            detail=(
                "MODEL_PROVIDER=foundry but required settings are missing: "
                + ", ".join(missing)
                + ". Set them in .env from your Foundry project (Build → Models → Deployments)."
            ),
        )


class OpenAIModel(HttpChatModel):
    """OpenAI chat completions model (gpt-4o-mini, gpt-4o, etc.)."""

    name = "openai"
    DEFAULT_MODEL = "gpt-4o-mini"
    DEFAULT_BASE_URL = "https://api.openai.com/v1"

    def __init__(
        self,
        api_key: str,
        model_name: str = "",
        base_url: str = "",
        temperature: float = 0.2,
        timeout_seconds: float = 60,
    ) -> None:
        super().__init__(
            base_url=(base_url or self.DEFAULT_BASE_URL).strip(),
            api_key=api_key.strip(),
            model_name=(model_name or self.DEFAULT_MODEL).strip(),
            temperature=temperature,
            timeout_seconds=timeout_seconds,
        )

    def status(self) -> ModelStatus:
        if self.api_key:
            return ModelStatus(
                provider=self.name,
                uses_pretrained_model=True,
                configured=True,
                detail=(
                    f"OpenAI configured ({self.model_name}). "
                    "Agents and natural language questions route through OpenAI."
                ),
            )
        return ModelStatus(
            provider=self.name,
            uses_pretrained_model=True,
            configured=False,
            detail=(
                "MODEL_PROVIDER=openai but OPENAI_API_KEY (or MODEL_API_KEY) is empty. "
                "Set OPENAI_API_KEY in .env to call OpenAI models."
            ),
        )


def prompt_transcript(system: str, prompt: str) -> str:
    return f"SYSTEM:\n{system}\n\nUSER:\n{prompt}"


def complete_or_draft(model: ModelProvider, request: ModelRequest) -> tuple[ModelResponse, str | None]:
    """Use the configured model, and keep the agent draft if the endpoint fails."""
    try:
        return model.complete(request), None
    except ModelCallError as exc:
        draft = request.context.get("draft")
        text = draft if isinstance(draft, str) else ""
        return ModelResponse(text, model.name, False), str(exc)


def load_model(settings: Settings) -> ModelProvider:
    provider = settings.model_provider.strip().lower()
    if provider == "template":
        return TemplateModel()
    if provider == "gemini":
        raise UnknownModelProvider(
            "Google Gemini is no longer supported. Set MODEL_PROVIDER=foundry and configure "
            "FOUNDRY_PROJECT_ENDPOINT, FOUNDRY_API_KEY, and MODEL_NAME."
        )
    if provider == "openai":
        return OpenAIModel(
            api_key=settings.model_api_key,
            model_name=settings.model_name,
            base_url=settings.model_base_url,
            temperature=settings.model_temperature,
            timeout_seconds=settings.model_timeout_seconds,
        )
    if provider == "foundry":
        return FoundryModel(
            project_endpoint=settings.foundry_project_endpoint,
            api_key=settings.model_api_key,
            model_name=settings.model_name,
            base_url=settings.model_base_url,
            temperature=settings.model_temperature,
            timeout_seconds=settings.model_timeout_seconds,
        )
    if provider == "http":
        return HttpChatModel(
            base_url=settings.model_base_url,
            api_key=settings.model_api_key,
            model_name=settings.model_name,
            temperature=settings.model_temperature,
            timeout_seconds=settings.model_timeout_seconds,
        )
    raise UnknownModelProvider(
        f"Unknown MODEL_PROVIDER '{settings.model_provider}'. "
        "Use 'template', 'foundry', 'openai', or 'http'."
    )
