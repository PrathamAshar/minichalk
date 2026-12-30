"""Guard-based partial compilation, inspired by whole-resolver Python fallback.

For a trusted pure numeric function with one unsupported return arm, compile
the supported arm and guard. Partition a batch by that guard, evaluate the
native arm on its selected rows, and invoke the original Python function only
for the remaining rows. Scatter both results back to the original order.
"""

import ast
import builtins
import inspect
import textwrap
from collections.abc import Callable, Mapping
from dataclasses import dataclass

import numpy as np

from app.engine.symbolic import (
    BatchResult,
    Expr,
    SymbolicResolver,
    UnsupportedExpression,
    _condition,
    _return_value,
)


@dataclass(frozen=True)
class MaskedPlan:
    guard: Expr
    native: Expr
    native_when_true: bool

    def __str__(self) -> str:
        polarity = "true" if self.native_when_true else "false"
        return f"mask = {self.guard}; native when mask is {polarity}: {self.native}"


@dataclass(frozen=True)
class SelectiveResult:
    values: np.ndarray
    backend: str
    native_rows: int
    python_rows: int
    fallback_reason: str | None = None


def _split_arms(definition: ast.FunctionDef) -> tuple[ast.AST, list[ast.stmt], list[ast.stmt]]:
    body = definition.body
    if (
        body
        and isinstance(body[0], ast.Expr)
        and isinstance(body[0].value, ast.Constant)
        and isinstance(body[0].value.value, str)
    ):
        body = body[1:]
    if body and isinstance(body[0], ast.If):
        branch = body[0]
        if branch.orelse and len(body) != 1:
            raise UnsupportedExpression("Statements following an if/else")
        other = branch.orelse or body[1:]
        if not other:
            raise UnsupportedExpression("Expected two explicit return arms")
        return branch.test, branch.body, other
    if len(body) == 1 and isinstance(body[0], ast.Return) and isinstance(body[0].value, ast.IfExp):
        branch = body[0].value
        return branch.test, [ast.Return(value=branch.body)], [ast.Return(value=branch.orelse)]
    raise UnsupportedExpression("Expected a top-level conditional return")


class SelectiveResolver:
    """Whole-function compilation first; selective fallback only where safe.

    This experiment assumes a trusted, deterministic, side-effect-free function
    over finite float64 inputs. The unsupported arm can call a pure Python
    helper; mutable global/closure-dependent guards and native arms are not
    admitted. Native numerical evaluation finishes before any Python rows run,
    so abandoning it cannot repeat a Python fallback call.
    """

    def __init__(self, fn: Callable[..., float]) -> None:
        self.scalar = SymbolicResolver(fn)
        self.fn = fn
        self.parameters = self.scalar.parameters
        self.plan: MaskedPlan | None = None
        self.reason = self.scalar.fallback_reason
        if self.scalar.expression is not None:
            return
        try:
            parsed = ast.parse(textwrap.dedent(inspect.getsource(fn)))
            if len(parsed.body) != 1 or not isinstance(parsed.body[0], ast.FunctionDef):
                raise UnsupportedExpression("Expected a synchronous function")
            definition = parsed.body[0]
            if definition.decorator_list:
                raise UnsupportedExpression("Decorated functions")
            closure = inspect.getclosurevars(fn)
            if closure.nonlocals:
                raise UnsupportedExpression("Closure state")
            # The only calls accepted by the native AST subset are builtin min/max.
            if any(
                name in closure.globals
                or name in fn.__code__.co_varnames
                or (
                    name in closure.builtins
                    and closure.builtins[name] is not getattr(builtins, name)
                )
                for name in ("min", "max")
            ):
                raise UnsupportedExpression("Shadowed builtin")
            test, yes, no = _split_arms(definition)
            params = set(self.parameters)
            guard = _condition(test, params)
            compiled: list[Expr | None] = []
            for arm in (yes, no):
                try:
                    compiled.append(_return_value(arm, params))
                except UnsupportedExpression:
                    compiled.append(None)
            # A partial plan must actually have one compilable and one unsupported arm.
            if (compiled[0] is None) == (compiled[1] is None):
                raise UnsupportedExpression("Expected exactly one native return arm")
            native_when_true = compiled[0] is not None
            native = compiled[0] if native_when_true else compiled[1]
            assert native is not None
            self.plan = MaskedPlan(guard, native, native_when_true)
        except (OSError, TypeError, SyntaxError, UnsupportedExpression, OverflowError) as exc:
            self.reason = str(exc)

    @staticmethod
    def _wrap(result: BatchResult, reason: str | None = None) -> SelectiveResult:
        n = len(result.values)
        return SelectiveResult(
            result.values,
            result.backend,
            n if result.backend == "numpy" else 0,
            n if result.backend == "python" else 0,
            reason or result.fallback_reason,
        )

    def run(
        self, columns: Mapping[str, np.ndarray], *, force_python: bool = False
    ) -> SelectiveResult:
        if force_python or self.plan is None:
            return self._wrap(self.scalar.run(columns, force_python=force_python))
        arrays = self.scalar.validate_columns(columns)
        size = len(arrays[0])
        if not all(np.isfinite(a).all() for a in arrays):
            return self._wrap(self.scalar.run(columns, force_python=True), "Non-finite input")
        table = dict(zip(self.parameters, arrays, strict=True))
        try:
            with np.errstate(divide="raise", over="raise", invalid="raise"):
                mask = np.broadcast_to(self.plan.guard.evaluate(table), (size,)).astype(bool)
                if not self.plan.native_when_true:
                    mask = ~mask
                native_count = int(np.count_nonzero(mask))
                if native_count:
                    if native_count == size:
                        native = self.plan.native.evaluate(table)
                        output = np.broadcast_to(native, (size,)).astype(np.float64, copy=True)
                        native_values = output
                    else:
                        selected = {name: a[mask] for name, a in table.items()}
                        native = self.plan.native.evaluate(selected)
                        output = np.empty(size, dtype=np.float64)
                        output[mask] = native
                        native_values = output[mask]
                    if not np.isfinite(native_values).all():
                        raise FloatingPointError("Non-finite native result")
        except FloatingPointError:
            # No unsupported Python branch has run yet. Safe to abandon the plan.
            return self._wrap(
                self.scalar.run(columns, force_python=True), "Native numerical evaluation failed"
            )
        if not native_count:
            return self._wrap(
                self.scalar.run(columns, force_python=True), "No rows selected by native guard"
            )
        python_count = size - native_count
        if python_count:
            rows = zip(*(a[~mask].tolist() for a in arrays), strict=True)
            output[~mask] = np.fromiter(
                (self.fn(*row) for row in rows), dtype=np.float64, count=python_count
            )
        return SelectiveResult(
            output,
            "hybrid" if python_count else "numpy",
            native_count,
            python_count,
            self.reason if python_count else None,
        )
