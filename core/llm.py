"""Minimal client for a local Ollama server."""

DEFAULT_URL = "http://127.0.0.1:11434"


class LLMError(Exception):
    """The language model could not be reached or refused. Safe to show to the user."""


class LLMTimeout(LLMError):
    """Ollama is there but did not answer in time (for example: the model is still loading)."""


class OllamaClient:
    def __init__(self, model: str, base_url: str = DEFAULT_URL, timeout: float = 120.0,
                 num_ctx: int = 4096, temperature: float = 0.2, keep_alive: str = "30m",
                 client=None):
        import httpx  # imported here so tests do not need it

        self.model = model
        self.base_url = base_url.rstrip("/")
        self.num_ctx = num_ctx
        self.temperature = temperature
        self.keep_alive = keep_alive
        self._httpx = httpx
        self._client = client or httpx.Client(timeout=timeout)

    def _post(self, payload: dict):
        try:
            return self._client.post(f"{self.base_url}/api/chat", json=payload)
        except self._httpx.TimeoutException as e:
            raise LLMTimeout(f"Ollama at {self.base_url} did not answer in time ({e})") from e
        except self._httpx.HTTPError as e:
            raise LLMError(f"Cannot reach Ollama at {self.base_url}. Is it running? ({e})") from e

    def chat(self, messages: list[dict], tools: list[dict] | None = None) -> dict:
        """One non-streaming chat call. Thinking mode is switched off for speed."""
        payload = {"model": self.model, "messages": messages, "stream": False,
                   "think": False, "keep_alive": self.keep_alive,
                   "options": {"temperature": self.temperature, "num_ctx": self.num_ctx}}
        if tools:
            payload["tools"] = tools
        r = self._post(payload)
        if r.status_code == 400 and "think" in r.text.lower():
            payload.pop("think")           # this model/server does not know the flag
            r = self._post(payload)
        if r.status_code == 404:
            raise LLMError(f"Model '{self.model}' is not installed. Run: ollama pull {self.model}")
        if r.status_code != 200:
            raise LLMError(f"Ollama error {r.status_code}: {r.text[:300]}")
        return r.json()