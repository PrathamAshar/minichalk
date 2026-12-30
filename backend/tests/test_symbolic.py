import numpy as np
import pytest

from app.engine.symbolic import SymbolicResolver
from app.features.fraud import risk_score


def guarded_ratio(numerator: float, denominator: float) -> float:
    if denominator == 0:
        return 0.0
    return numerator / denominator


def simple_discount(price: float, discount: float) -> float:
    return max(0.0, price - discount) * 1.05


def unsupported_round(price: float) -> float:
    return round(price, 2)


def const_value(x: float) -> float:
    return 3.0


def ternary(x: float) -> float:
    return -x if x < 0.0 else x


def unsafe_division(x: float, y: float) -> float:
    return x / y


def test_native_risk_formula():
    rng = np.random.default_rng(42)
    columns = {
        "velocity": rng.uniform(0, 20, 2000),
        "avg_amount": rng.uniform(0, 3000, 2000),
        "spend": rng.uniform(0, 30000, 2000),
        "device_risk": rng.uniform(0, 1, 2000),
        "merchant_risk": rng.uniform(0, 1, 2000),
    }
    resolver = SymbolicResolver(risk_score)
    assert resolver.expression is not None
    assert "minimum" in str(resolver.expression)
    assert "velocity" in str(resolver.expression)
    native = resolver.run(columns)
    scalar = resolver.run(columns, force_python=True)
    assert native.backend == "numpy"
    assert scalar.backend == "python"
    np.testing.assert_allclose(native.values, scalar.values, rtol=1e-12, atol=1e-12)


def test_arithmetic_and_guarded_branch():
    resolver = SymbolicResolver(simple_discount)
    result = resolver.run({"price": np.array([10.0, 5.0]), "discount": np.array([2.0, 9.0])})
    assert result.backend == "numpy"
    np.testing.assert_allclose(result.values, [8.4, 0.0])

    guard = SymbolicResolver(guarded_ratio)
    safe = guard.run({"numerator": np.array([4.0]), "denominator": np.array([2.0])})
    assert safe.backend == "numpy"
    np.testing.assert_allclose(safe.values, [2.0])
    zero = guard.run({"numerator": np.array([4.0, 2.0]), "denominator": np.array([2.0, 0.0])})
    assert zero.backend == "python"
    assert zero.fallback_reason
    np.testing.assert_allclose(zero.values, [2.0, 0.0])


def test_fallback_and_zero_division():
    resolver = SymbolicResolver(unsupported_round)
    output = resolver.run({"price": np.array([1.234, 4.567])})
    assert output.backend == "python"
    assert output.fallback_reason
    np.testing.assert_array_equal(output.values, [1.23, 4.57])
    with pytest.raises(ZeroDivisionError):
        SymbolicResolver(unsafe_division).run({"x": np.array([1.0]), "y": np.array([0.0])})


def test_constants_empty_inputs_and_validation():
    resolver = SymbolicResolver(const_value)
    assert resolver.run({"x": np.array([], dtype=np.float64)}).values.size == 0
    np.testing.assert_array_equal(resolver.run({"x": np.array([1.0, 2.0])}).values, [3, 3])
    np.testing.assert_array_equal(
        SymbolicResolver(ternary).run({"x": np.array([-1.0, 2.0])}).values, [1.0, 2.0]
    )
    with pytest.raises(ValueError, match="parameters"):
        resolver.run({"y": np.array([0.0])})
    with pytest.raises(ValueError, match="float64"):
        resolver.run({"x": np.array([1])})
    with pytest.raises(ValueError, match="same length"):
        SymbolicResolver(simple_discount).run(
            {"price": np.array([1.0]), "discount": np.array([1.0, 2.0])}
        )
