"""Replaceable model boundary; the application owns tool execution."""

from typing import Protocol
import ipaddress
import json
import math
from urllib.parse import urlsplit
from urllib.request import Request, build_opener, ProxyHandler, HTTPRedirectHandler


class ProviderError(RuntimeError):
    """The configured model could not produce a usable response."""


class Provider(Protocol):
    def complete(self, messages: list[dict], tools: list[dict]) -> dict:
        """Return one assistant message with optional structured tool calls."""
        ...


class _NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, request, fp, code, message, headers, newurl):
        raise ProviderError("Model endpoint redirects are disabled")


class OllamaProvider:
    """Native local Ollama HTTP boundary; never pull models or use cloud aliases."""

    def __init__(self, model: str, *, base_url="http://127.0.0.1:11434", timeout=60, temperature=0, opener=None):
        if not isinstance(model, str) or not model.strip() or ":cloud" in model.casefold():
            raise ValueError("An installed local model name is required")
        url = urlsplit(base_url)
        try:
            local = url.hostname == "localhost" or ipaddress.ip_address(url.hostname).is_loopback
        except ValueError:
            local = False
        if (url.scheme not in ("http", "https") or not local or url.username or url.password
                or url.path not in ("", "/") or url.query or url.fragment):
            raise ValueError("Ollama endpoint must be a loopback HTTP(S) origin")
        for name, value in (("timeout", timeout), ("temperature", temperature)):
            if type(value) not in (int, float) or not math.isfinite(value) or value < 0 or (name == "timeout" and value == 0):
                raise ValueError(f"{name} must be a finite {'positive' if name == 'timeout' else 'nonnegative'} number")
        self._model, self._base_url = model, base_url.rstrip("/")
        self._timeout, self._temperature = timeout, temperature
        self._opener = opener if opener is not None else build_opener(ProxyHandler({}), _NoRedirect())

    def _request(self, path, payload=None):
        request = Request(self._base_url + path, data=None if payload is None else json.dumps(payload).encode("utf-8"),
                          headers={"Content-Type":"application/json"})
        try:
            with self._opener.open(request, timeout=self._timeout) as response:
                result = json.loads(response.read().decode("utf-8"))
        except (OSError, ValueError) as error:
            raise ProviderError("Local model transport or JSON response failed") from error
        if not isinstance(result, dict) or "error" in result:
            raise ProviderError("Local model returned an error or invalid response")
        return result

    def complete(self, messages: list[dict], tools: list[dict]) -> dict:
        tags = self._request("/api/tags").get("models")
        if not isinstance(tags, list):
            raise ProviderError("Local model inventory is unavailable")
        model = next((item for item in tags if isinstance(item, dict) and item.get("name") == self._model), None)
        if model is None:
            raise ProviderError("Requested local model is not installed; no download was attempted")
        if (model.get("remote_model") or model.get("remote_host")
                or not isinstance(model.get("details"), dict) or model["details"].get("format") != "gguf"):
            raise ProviderError("Only verified locally installed GGUF models may receive application data")
        result = self._request("/api/chat", {"model":self._model, "messages":messages, "tools":tools,
            "stream":False, "options":{"temperature":self._temperature}})
        message = result.get("message")
        if not isinstance(message, dict) or message.get("role") != "assistant":
            raise ProviderError("Local model returned an invalid assistant message")
        # Reasoning output and response metadata are not part of the application result.
        return {"role":"assistant", "content":message.get("content", ""), "tool_calls":message.get("tool_calls", [])}
