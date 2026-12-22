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

class LLMOffline(LLMError):
    """No connection to the online model (no internet, or the service did not answer)."""


# Models that get Anthropic's server-side fallback when a safety check declines a request.
# Claude Haiku 5.5 has none; Sonnet 5.5 and Opus 5.5 do ("fallbacks": "default").
FALLBACK_MODELS = ("claude-sonnet-5-5", "claude-opus-5-5")


def has_claude_credentials(env=None, home=None) -> bool:
    """True when the Anthropic SDK can find credentials: a key or token in the environment, or
    an `ant auth login` sign-in folder. Checked at start, so EVI never says "I will use Claude"
    when it cannot (2026-12-22: the key was saved for the Windows user, but the window running
    EVI was opened before, so it did not have it)."""
    import os
    from pathlib import Path
    env = os.environ if env is None else env
    if any(env.get(k) for k in ("ANTHROPIC_API_KEY", "ANTHROPIC_AUTH_TOKEN", "ANTHROPIC_PROFILE")):
        return True
    folder = env.get("ANTHROPIC_CONFIG_DIR") or Path(home or Path.home()) / ".config" / "anthropic"
    return Path(folder).is_dir()


class ClaudeClient:
    """Claude through the Anthropic API, with the same chat() shape as OllamaClient, so the
    Brain and all its safety checks work unchanged. The model still only proposes actions.

    The API key is read by the SDK from the ANTHROPIC_API_KEY environment variable (or an
    `ant auth login` sign-in); it is never stored in the project."""

    def __init__(self, model: str = "claude-haiku-5-5", effort: str = "low",
                 max_tokens: int = 4000, timeout: float = 30.0, client=None, on_usage=None):
        if client is None:
            try:
                import anthropic          # imported here so tests and offline use do not need it
            except ImportError as e:
                raise LLMError("The Anthropic package is not installed. Run: pip install anthropic") from e
            if not has_claude_credentials():   # the SDK would only fail at the first question
                raise LLMError("no ANTHROPIC_API_KEY in this window (and no `ant auth login`)")
            try:
                client = anthropic.Anthropic(timeout=timeout, max_retries=1)
            except Exception as e:     # no ANTHROPIC_API_KEY and no `ant auth login`
                raise LLMError(f"Claude is not set up: {e}") from e
        self._sdk = client
        self.model = model
        self.effort = effort              # "low": short spoken answers, fastest
        self.max_tokens = max_tokens      # includes the model's thinking
        self.on_usage = on_usage          # called with (model, usage) after every answer

    @staticmethod
    def convert_tools(tools: list[dict]) -> list[dict]:
        """Ollama/OpenAI-style function tools -> Anthropic tools with strict schemas."""
        out = []
        for tool in tools or []:
            fn = tool.get("function", tool)
            schema = dict(fn.get("parameters") or {"type": "object", "properties": {}})
            schema.setdefault("type", "object")
            schema.setdefault("properties", {})
            schema.setdefault("required", [])
            schema["additionalProperties"] = False
            out.append({"name": fn["name"], "description": fn.get("description", ""),
                        "input_schema": schema, "strict": True})
        return out

    @staticmethod
    def split_messages(messages: list[dict]) -> tuple[str, list[dict]]:
        """The Brain sends the system prompt as the first message; the API wants it apart."""
        system = "\n\n".join(m["content"] for m in messages if m["role"] == "system")
        rest = [{"role": m["role"], "content": m["content"]}
                for m in messages if m["role"] in ("user", "assistant")]
        return system, rest

    @staticmethod
    def to_ollama_shape(response) -> dict:
        """Anthropic response -> {"message": {"content": ..., "tool_calls": [...]}}."""
        if getattr(response, "stop_reason", None) == "refusal":
            return {"message": {"content": "", "tool_calls": []}}
        texts, calls = [], []
        for block in response.content:
            kind = getattr(block, "type", None)
            if kind == "text":
                texts.append(block.text)
            elif kind == "tool_use":
                calls.append({"function": {"name": block.name, "arguments": dict(block.input)}})
        return {"message": {"content": " ".join(t.strip() for t in texts if t.strip()),
                            "tool_calls": calls}}

    def chat(self, messages: list[dict], tools: list[dict] | None = None) -> dict:
        system, rest = self.split_messages(messages)
        kwargs = {"model": self.model, "max_tokens": self.max_tokens, "messages": rest,
                  "output_config": {"effort": self.effort},
                  "cache_control": {"type": "ephemeral"}}   # the system prompt and tools repeat
        if system:
            kwargs["system"] = system
        if tools:
            kwargs["tools"] = self.convert_tools(tools)
        try:
            if self.model.startswith(FALLBACK_MODELS):
                response = self._sdk.beta.messages.create(
                    betas=["server-side-fallback-2026-07-01"], fallbacks="default", **kwargs)
            else:
                response = self._sdk.messages.create(**kwargs)
        except Exception as e:  # the SDK's own error classes, mapped by name (no import needed)
            raise self._error(e) from e
        if self.on_usage is not None:
            self.on_usage(self.model, response.usage)
        return self.to_ollama_shape(response)

    def _error(self, e: Exception) -> LLMError:
        name = type(e).__name__
        if name in ("APIConnectionError", "APITimeoutError"):
            return LLMOffline(f"No connection to Claude ({name})")
        if name in ("AuthenticationError", "PermissionDeniedError"):
            return LLMError("Claude refused the API key. Check ANTHROPIC_API_KEY.")
        if name == "RateLimitError":
            return LLMError("Claude is rate limited right now.")
        return LLMError(f"Claude error: {name}: {str(e)[:200]}")
