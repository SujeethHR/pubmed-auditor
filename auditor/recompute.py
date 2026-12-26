"""Rebuild the 2x2 table from printed counts and recompute each metric. No LLM involved."""

import re
from dataclasses import dataclass
from math import sqrt

Z_95 = 1.959963984540054

# Each row reads: first + second = total.
IDENTITIES = (
    ("TP", "FN", "Affected"),
    ("FP", "TN", "Unaffected"),
    ("TP", "FP", "Test positive"),
    ("FN", "TN", "Test negative"),
    ("Affected", "Unaffected", "Total"),
    ("Test positive", "Test negative", "Total"),
)

FORMULAS = {
    "Sensitivity": ("TP", "Affected"),
    "Specificity": ("TN", "Unaffected"),
    "PPV": ("TP", "Test positive"),
    "NPV": ("TN", "Test negative"),
}


@dataclass(frozen=True)
class Proportion:
    numerator: int
    denominator: int

    @property
    def percent(self) -> float:
        return 100 * self.numerator / self.denominator

    @property
    def wilson_percent(self) -> tuple[float, float]:
        """Wilson score 95% interval, without continuity correction."""
        n, p, z2 = self.denominator, self.numerator / self.denominator, Z_95**2
        centre = p + z2 / (2 * n)
        margin = Z_95 * sqrt(p * (1 - p) / n + z2 / (4 * n * n))
        scale = 100 / (1 + z2 / n)
        return max(0.0, scale * (centre - margin)), min(100.0, scale * (centre + margin))


def recompute(counts: dict[str, int]) -> dict[str, Proportion]:
    """Return every metric the counts can support. Raise if the counts contradict each other."""
    table = _complete(counts)
    return {
        name: Proportion(table[top], table[bottom])
        for name, (top, bottom) in FORMULAS.items()
        if top in table and table.get(bottom)
    }


def agrees(reported: str, recomputed: Proportion) -> bool:
    """Compare at the precision the paper printed. Allows only rounding or truncation."""
    match = re.search(r"\d+(?:\.(\d+))?", reported.replace("·", "."))
    if match is None:
        raise ValueError(f"No number in reported estimate '{reported}'.")
    value, step = float(match[0]), 10.0 ** -len(match[1] or "")
    if "%" not in reported and value <= 1:
        value, step = value * 100, step * 100
    difference = recomputed.percent - value
    return -step / 2 - 1e-9 <= difference < step


def _complete(counts: dict[str, int]) -> dict[str, int]:
    """Fill in missing cells and totals until nothing more can be derived."""
    table = dict(counts)
    size = -1
    while size != len(table):
        size = len(table)
        for first, second, total in IDENTITIES:
            if first in table and second in table:
                table.setdefault(total, table[first] + table[second])
            elif total in table and first in table:
                table[second] = table[total] - table[first]
            elif total in table and second in table:
                table[first] = table[total] - table[second]
    consistent = all(
        table[first] + table[second] == table[total]
        for first, second, total in IDENTITIES
        if {first, second, total} <= table.keys()
    )
    if not consistent or min(table.values(), default=0) < 0:
        raise ValueError("The printed counts do not add up.")
    return table
