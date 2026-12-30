"""Reproducible synthetic batch workload using MiniChalk's live fraud formula."""

import inspect
import platform
import statistics
from time import perf_counter

import numpy as np

from app.engine.symbolic import SymbolicResolver
from app.features.fraud import risk_score


def benchmark(rows: list[int], repeats: int) -> dict:
    start = perf_counter()
    compiler = SymbolicResolver(risk_score)
    compile_ms = (perf_counter() - start) * 1000
    if compiler.expression is None:
        raise RuntimeError(compiler.fallback_reason)
    report = {
        "python": platform.python_version(),
        "numpy": np.__version__,
        "machine": platform.machine(),
        "rows": {},
        "repeats": repeats,
        "compile_ms": round(compile_ms, 4),
        "expression": str(compiler.expression),
        "source": inspect.getsource(risk_score),
    }
    rng = np.random.default_rng(42)
    for n in rows:
        columns = {
            "velocity": rng.uniform(0, 20, n),
            "avg_amount": rng.uniform(0, 3000, n),
            "spend": rng.uniform(0, 30000, n),
            "device_risk": rng.uniform(0, 1, n),
            "merchant_risk": rng.uniform(0, 1, n),
        }
        vector = compiler.run(columns)
        if vector.backend != "numpy":
            raise RuntimeError(vector.fallback_reason)
        scalar = compiler.run(columns, force_python=True)
        np.testing.assert_allclose(vector.values, scalar.values, rtol=1e-12, atol=1e-12)
        timings = {"python": [], "numpy": []}
        # Alternate order and exclude compilation/data generation from both paths.
        for i in range(repeats):
            for native in [True, False] if i % 2 else [False, True]:
                start = perf_counter()
                result = compiler.run(columns, force_python=not native)
                timings[result.backend].append((perf_counter() - start) * 1000)
        py, vec = (statistics.median(timings[k]) for k in ("python", "numpy"))
        report["rows"][str(n)] = {
            "python_median_ms": round(py, 5),
            "numpy_median_ms": round(vec, 5),
            "speedup": round(py / vec, 2),
            "max_absolute_error": float(np.max(np.abs(vector.values - scalar.values))),
        }
    return report
