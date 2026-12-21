"""What EVI's Claude answers cost: EVI's own count, kept in data/spend.json (git-ignored).

  python -m core.spend          this month's total

This is EVI's estimate from the token counts each answer reports, at the prices below. Your
real bill (and other use of the same key) is in the Claude Console under Usage and Billing;
a normal API key cannot read it.
"""
import json
import time
from dataclasses import dataclass

from core.config import DATA_DIR, load_config

# US dollars per million tokens: (input, output, cache read). Anthropic's price list, checked
# 2026-12-21 (prompts under 100,000 tokens). A 5-minute cache write costs 1.25 x input.
PRICES = {
    "claude-haiku-5-5": (0.10, 0.50, 0.01),
    "claude-sonnet-5-5": (2.00, 10.00, 0.10),
    "claude-opus-5-5": (4.00, 20.00, 0.20),
}
SPEND_FILE = DATA_DIR / "spend.json"


def answer_cost(model: str, usage) -> float:
    """Dollars for one answer, from the usage the API reported."""
    price_in, price_out, price_read = PRICES.get(model, PRICES["claude-opus-5-5"])  # unknown: assume dear
    tokens = lambda name: getattr(usage, name, 0) or 0
    return (tokens("input_tokens") * price_in
            + tokens("cache_creation_input_tokens") * price_in * 1.25
            + tokens("cache_read_input_tokens") * price_read
            + tokens("output_tokens") * price_out) / 1_000_000


@dataclass
class MonthTotal:
    month: str
    dollars: float
    answers: int


class SpendLog:
    def __init__(self, path=SPEND_FILE, clock=time.localtime):
        self.path = path
        self._clock = clock

    def _month(self) -> str:
        return time.strftime("%Y-%m", self._clock())

    def _load(self) -> dict:
        try:
            return json.loads(self.path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return {}

    def record(self, model: str, usage) -> float:
        data = self._load()
        month = data.setdefault(self._month(), {"dollars": 0.0, "answers": 0})
        cost = answer_cost(model, usage)
        month["dollars"] += cost
        month["answers"] += 1
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.path.write_text(json.dumps(data, indent=1), encoding="utf-8")
        return cost

    def this_month(self) -> MonthTotal:
        month = self._load().get(self._month(), {"dollars": 0.0, "answers": 0})
        return MonthTotal(self._month(), month["dollars"], month["answers"])


def main() -> None:
    total = SpendLog().this_month()
    cap = load_config()["llm"].get("monthly_cap_usd", 0)
    print(f"{total.month}: ${total.dollars:.4f} for {total.answers} Claude answers"
          + (f" (monthly limit ${cap:.2f})" if cap else ""))
    print("EVI's own estimate. The real bill is in the Claude Console (Usage, Billing).")


if __name__ == "__main__":
    main()
