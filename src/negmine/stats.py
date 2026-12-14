"""Small, dependency-free statistics used to judge n-gram performance."""

from __future__ import annotations

import math
from typing import List, Sequence

__all__ = ["benjamini_hochberg", "binom_cdf"]


def binom_cdf(k: int, n: int, p: float) -> float:
    """P(X <= k) for X ~ Binomial(n, p).

    Used as a one-sided test: if an n-gram converted at the account's baseline
    rate ``p``, how likely is it to see ``k`` or fewer conversions from ``n``
    clicks?
    """
    if n < 0:
        raise ValueError("n must be >= 0")
    if k < 0:
        return 0.0
    if k >= n:
        return 1.0
    if p <= 0.0:
        return 1.0
    if p >= 1.0:
        return 0.0
    log_p = math.log(p)
    log_q = math.log1p(-p)
    log_n_fact = math.lgamma(n + 1)
    total = 0.0
    for i in range(0, k + 1):
        log_term = (
            log_n_fact
            - math.lgamma(i + 1)
            - math.lgamma(n - i + 1)
            + i * log_p
            + (n - i) * log_q
        )
        total += math.exp(log_term)
    return min(1.0, total)


def benjamini_hochberg(p_values: Sequence[float]) -> List[float]:
    """Benjamini-Hochberg adjusted p-values (q-values), in input order.

    Testing hundreds of n-grams at once produces false alarms; flagging only
    n-grams with ``q <= 0.10`` keeps the expected share of wrongly flagged
    n-grams at or below 10 %.
    """
    count = len(p_values)
    if count == 0:
        return []
    order = sorted(range(count), key=lambda i: p_values[i])
    adjusted = [0.0] * count
    running = 1.0
    for rank in range(count, 0, -1):
        index = order[rank - 1]
        running = min(running, p_values[index] * count / rank)
        adjusted[index] = running
    return adjusted
