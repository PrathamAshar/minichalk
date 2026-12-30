import numpy as np
import pytest

from app.engine.selective import SelectiveResolver
from app.engine.symbolic import SymbolicResolver
from app.features.selective_demo import benchmark_selective, decision_score

calls = []


def tracked_helper(x):
    calls.append(x)
    return x + 10


def mixed(x: float, flag: float) -> float:
    if flag > 0:
        return tracked_helper(x)
    return x * 2


def opposite(x: float, flag: float) -> float:
    return x * 2 if flag > 0 else tracked_helper(x)


def invalid_native(x: float, flag: float) -> float:
    if flag > 0:
        return tracked_helper(x)
    return 1.0 / x


def test_mixed_batch_uses_python_only_for_unsupported_arm():
    calls.clear()
    columns = {"x": np.array([1.0, 2.0, 3.0, 4.0]), "flag": np.array([0.0, 1.0, 0.0, 1.0])}
    baseline = SymbolicResolver(mixed)
    assert baseline.expression is None
    resolver = SelectiveResolver(mixed)
    assert resolver.plan is not None
    result = resolver.run(columns)
    assert result.backend == "hybrid"
    assert (result.native_rows, result.python_rows) == (2, 2)
    assert calls == [2, 4]  # actual scalar invocations, in their original order
    np.testing.assert_array_equal(result.values, [2, 12, 6, 14])


def test_opposite_polarity_and_extremes():
    calls.clear()
    resolver = SelectiveResolver(opposite)
    for flag, backend, expected in [(1.0, "numpy", [2, 4]), (0.0, "python", [11, 12])]:
        calls.clear()
        result = resolver.run({"x": np.array([1.0, 2.0]), "flag": np.full(2, flag)})
        assert result.backend == backend
        np.testing.assert_array_equal(result.values, expected)
        assert calls == ([] if flag else [1, 2])
    result = resolver.run({"x": np.array([1.0, 2.0]), "flag": np.array([1.0, 0.0])})
    np.testing.assert_array_equal(result.values, [2, 12])


def test_native_error_deoptimizes_before_any_python_calls():
    calls.clear()
    resolver = SelectiveResolver(invalid_native)
    with pytest.raises(ZeroDivisionError):
        resolver.run({"x": np.array([2.0, 0.0, 3.0]), "flag": np.array([1.0, 0.0, 1.0])})
    assert calls == [2]  # first row executed once; scalar exception stops traversal.


def test_nonfinite_input_and_validation():
    resolver = SelectiveResolver(mixed)
    result = resolver.run({"x": np.array([np.nan]), "flag": np.array([0.0])})
    assert result.backend == "python"
    assert np.isnan(result.values[0])
    with pytest.raises(ValueError):
        resolver.run({"x": np.array([1.0]), "flag": np.array([1])})


def test_demo_matches_full_python_for_distinct_review_rates():
    resolver = SelectiveResolver(decision_score)
    assert resolver.plan is not None
    report = benchmark_selective(n=100, repeats=2)
    assert [r["python_rows"] for r in report["results"]] == [0, 1, 10, 50, 100]
    assert all(r["max_absolute_error"] < 1e-10 for r in report["results"])


def failing_helper(x):
    calls.append(x)
    raise FloatingPointError("Python helper failure")


def all_fail(x: float, flag: float) -> float:
    if flag > 0:
        return failing_helper(x)
    return x * 2


def test_scalar_failure_is_not_retried_when_all_rows_fall_back():
    calls.clear()
    resolver = SelectiveResolver(all_fail)
    with pytest.raises(FloatingPointError, match="Python helper failure"):
        resolver.run({"x": np.array([2.0, 3.0]), "flag": np.array([1.0, 1.0])})
    assert calls == [2.0]
