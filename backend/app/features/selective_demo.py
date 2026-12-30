"""Synthetic sparse review-policy experiment on the real fraud-score inputs."""

import inspect
import math
import statistics
from time import perf_counter

import numpy as np

from app.engine.selective import SelectiveResolver
from app.engine.symbolic import SymbolicResolver


def review_policy(score: float, spend: float) -> float:
    """Illustrative legacy scalar helper (not a trained model or vendor API)."""
    # A logarithmic spend adjustment only on escalated accounts.
    return min(100.0, score + 3.0 * math.log1p(spend / 1000.0))


def decision_score(score: float, spend: float, needs_review: float) -> float:
    """The ordinary path is numeric, but escalations call a Python helper."""
    if needs_review >= 0.5:
        return review_policy(score, spend)
    return min(100.0, score + 0.001 * spend)


def benchmark_selective(n: int = 100_000, repeats: int = 5) -> dict:
    baseline = SymbolicResolver(decision_score)
    selective = SelectiveResolver(decision_score)
    assert baseline.expression is None
    assert selective.plan is not None, selective.reason
    rng = np.random.default_rng(17)
    score = rng.uniform(0, 95, n)
    spend = rng.uniform(0, 30000, n)
    permutation = rng.permutation(n)
    results = []
    for fraction in (0.0, 0.01, 0.1, 0.5, 1.0):
        review = np.zeros(n, dtype=np.float64)
        review[permutation[: round(n * fraction)]] = 1.0
        columns = {"score": score, "spend": spend, "needs_review": review}
        scalar = baseline.run(columns)
        hybrid = selective.run(columns)
        np.testing.assert_allclose(hybrid.values, scalar.values, rtol=1e-12, atol=1e-12)
        assert hybrid.python_rows == round(n * fraction)
        times = [[], []]
        for i in range(repeats):
            for k in (0, 1) if i % 2 else (1, 0):
                start = perf_counter()
                if k:
                    selective.run(columns)
                else:
                    baseline.run(columns)
                times[k].append((perf_counter() - start) * 1000)
        py, partial = map(statistics.median, times)
        results.append(
            {
                "review_fraction": fraction,
                "python_rows": hybrid.python_rows,
                "native_rows": hybrid.native_rows,
                "full_fallback_ms": round(py, 5),
                "selective_ms": round(partial, 5),
                "speedup": round(py / partial, 2),
                "max_absolute_error": float(np.max(np.abs(hybrid.values - scalar.values))),
            }
        )
    return {
        "rows": n,
        "repeats": repeats,
        "source": inspect.getsource(decision_score),
        "plan": str(selective.plan),
        "results": results,
    }
