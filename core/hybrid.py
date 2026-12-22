"""Online and offline brain (owner approved 2026-12-21).

mode "auto": Claude when the internet works and this month's spending is under the cap,
otherwise the local Ollama model; "local": always the local model; "online": Claude only.
Every switch is noted so EVI can say it ("I am offline now, using my local model.").
The Brain and its safety checks do not change: both models only propose actions.
"""
import time

from core.llm import LLMError

RETRY_ONLINE_SECONDS = 60.0    # after a failed online answer, try Claude again after this long


class HybridClient:
    def __init__(self, online, local, mode: str = "auto", spend=None, cap: float = 0.0,
                 clock=time.monotonic):
        if mode not in ("auto", "local", "online"):
            raise ValueError(f"[llm] mode must be auto, local or online, not {mode!r}")
        self.online, self.local, self.mode = online, local, mode
        self.home_mode = mode      # evi.toml's mode; "go online" lasts one conversation
        self.spend, self.cap = spend, cap
        self._clock = clock
        self._failed_at = None
        self.state = None          # "online", "offline" or "cap": what the last answer used
        self._change = None        # a switch not announced yet
        self.last_problem = ""     # why the last online try failed, for the screen

    @property
    def model_name(self) -> str:
        client = self.online if self.state == "online" else self.local
        return getattr(client, "model", "?") if client else "?"

    def set_mode(self, mode: str) -> None:
        """Spoken "go offline" / "go online". EVI already says so, so that switch is not
        announced again; but if Claude then fails, the fall back to the local model is
        (2026-12-22: it was silent, so EVI seemed to be online when it was not)."""
        self.mode = mode
        self._failed_at = None
        self._change = None
        self.state = "offline" if mode == "local" else "online"   # what EVI just promised

    def end_conversation(self) -> None:
        """Back to evi.toml's mode, quietly (owner's rule 2026-12-21: online only when asked,
        for that conversation)."""
        if self.mode != self.home_mode:
            self.set_mode(self.home_mode)

    def can_offer_online(self) -> bool:
        """True when EVI may ask "Shall I try online?": Claude is ready, unused, under the cap."""
        return self.online is not None and self.mode == "local" and not self.over_cap()

    def over_cap(self) -> bool:
        return bool(self.cap and self.spend and self.spend.this_month().dollars >= self.cap)

    def _try_online(self) -> bool:
        if self.online is None or self.mode == "local":
            return False
        if self.mode == "auto" and self._failed_at is not None \
                and self._clock() - self._failed_at < RETRY_ONLINE_SECONDS:
            return False
        return True

    def _set_state(self, state: str) -> None:
        if self.state is not None and state != self.state:
            self._change = state
        self.state = state

    def take_change(self) -> str | None:
        """'online', 'offline' or 'cap' once after a switch; None otherwise."""
        change, self._change = self._change, None
        return change

    def chat(self, messages: list[dict], tools=None) -> dict:
        if self._try_online():
            if self.over_cap():
                if self.mode == "online":
                    raise LLMError(f"Claude's monthly limit of ${self.cap:.2f} is reached.")
                self._set_state("cap")
            else:
                try:
                    reply = self.online.chat(messages, tools)
                    self._failed_at = None
                    self._set_state("online")
                    return reply
                except LLMError as e:
                    if self.mode == "online" or self.local is None:
                        raise
                    self.last_problem = str(e)
                    self._failed_at = self._clock()
        if self.local is None:
            raise LLMError("No local model, and Claude is not available.")
        reply = self.local.chat(messages, tools)
        if self.state != "cap" or not self.over_cap() or self.mode == "local":
            self._set_state("offline")
        return reply


def make_client(llm: dict, log=print):
    """The brain's client from [llm] in evi.toml: a HybridClient (local model plus Claude)."""
    from core.llm import DEFAULT_URL, ClaudeClient, OllamaClient
    from core.spend import SpendLog

    local = OllamaClient(llm["model"], llm.get("base_url", DEFAULT_URL),
                         num_ctx=llm.get("num_ctx", 4096), temperature=llm.get("temperature", 0.2))
    mode = llm.get("mode", "local")
    online, spend = None, SpendLog()
    try:      # prepared even in "local" mode, so "go online" works when the owner asks for it
        online = ClaudeClient(llm.get("online_model", "claude-haiku-5-5"),
                              effort=llm.get("online_effort", "low"),
                              on_usage=spend.record)
    except LLMError as e:
        if mode != "local":
            log(f"  (online model off, local model only: {e})")
        mode = "local"
    return HybridClient(online, local, mode, spend, llm.get("monthly_cap_usd", 0.0))
