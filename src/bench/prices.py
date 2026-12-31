"""Works out what a trial cost, from the prices in prices.yaml."""

from dataclasses import dataclass
from pathlib import Path

import yaml


@dataclass(frozen=True)
class Price:
    """US dollars per million tokens."""

    input: float
    output: float

    def cost(self, input_tokens: int, output_tokens: int) -> float:
        return (input_tokens * self.input + output_tokens * self.output) / 1_000_000


def load_price(path: Path, model: str) -> Price | None:
    """None if the model is not listed: an unknown cost is better than a wrong one."""
    prices = yaml.safe_load(path.read_text(encoding="utf-8"))
    return Price(**prices[model]) if model in prices else None
