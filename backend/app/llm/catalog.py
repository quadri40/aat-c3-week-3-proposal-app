"""Models we have tested. Settings may only choose from this list. Prices are USD per 1M tokens."""

from dataclasses import dataclass
from decimal import Decimal


@dataclass(frozen=True)
class ModelInfo:
    provider: str
    input_price: Decimal
    output_price: Decimal
    efforts: tuple[str, ...]

    def cost(self, input_tokens: int, output_tokens: int) -> Decimal:
        return (self.input_price * input_tokens + self.output_price * output_tokens) / 1_000_000


_EFFORTS = ("low", "medium", "high")

CATALOG: dict[str, ModelInfo] = {
    "claude-opus-5-6": ModelInfo("anthropic", Decimal("4"), Decimal("20"), _EFFORTS),
    "claude-sonnet-5-6": ModelInfo("anthropic", Decimal("2"), Decimal("10"), _EFFORTS),
}
