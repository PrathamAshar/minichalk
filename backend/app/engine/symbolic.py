"""A deliberately small compiler for trusted, pure float64 scalar resolvers.

Source -> Python AST -> immutable expression tree -> NumPy column kernels.
No eval/exec, arbitrary code submission, or claims of full Python semantics.
"""

import ast
import builtins
import inspect
import textwrap
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from typing import Any

import numpy as np


class UnsupportedExpression(ValueError):
    """The resolver is outside the supported numeric subset."""


_BINARY = {ast.Add: "add", ast.Sub: "subtract", ast.Mult: "multiply", ast.Div: "divide"}
_COMPARE = {
    ast.Lt: "less",
    ast.LtE: "less_equal",
    ast.Gt: "greater",
    ast.GtE: "greater_equal",
    ast.Eq: "equal",
    ast.NotEq: "not_equal",
}
_KERNELS = {
    name: getattr(np, name)
    for name in (*_BINARY.values(), *_COMPARE.values(), "minimum", "maximum", "negative")
}
_KERNELS["if_else"] = np.where


@dataclass(frozen=True)
class Expr:
    op: str
    args: tuple["Expr", ...] = ()
    value: str | float | None = None

    def evaluate(self, columns: Mapping[str, np.ndarray]) -> Any:
        if self.op == "column":
            return columns[self.value]
        if self.op == "constant":
            return np.float64(self.value)
        return _KERNELS[self.op](*(arg.evaluate(columns) for arg in self.args))

    def __str__(self) -> str:
        if self.op in ("column", "constant"):
            return str(self.value)
        return f"{self.op}({', '.join(map(str, self.args))})"


def _lower(node: ast.AST, params: set[str]) -> Expr:
    if isinstance(node, ast.Constant) and type(node.value) in (int, float):
        # Restrict constants to finite float64 values.
        if isinstance(node.value, int) and abs(node.value) > 2**53:
            raise UnsupportedExpression("Integer constant outside exact float64 range")
        value = float(node.value)
        if not np.isfinite(value):
            raise UnsupportedExpression("Non-finite constant")
        return Expr("constant", value=value)
    if isinstance(node, ast.Name) and node.id in params:
        return Expr("column", value=node.id)
    if isinstance(node, ast.BinOp) and type(node.op) in _BINARY:
        return Expr(_BINARY[type(node.op)], (_lower(node.left, params), _lower(node.right, params)))
    if isinstance(node, ast.UnaryOp) and isinstance(node.op, ast.USub):
        return Expr("negative", (_lower(node.operand, params),))
    if isinstance(node, ast.IfExp):
        return Expr(
            "if_else",
            (_condition(node.test, params), _lower(node.body, params), _lower(node.orelse, params)),
        )
    if (
        isinstance(node, ast.Call)
        and isinstance(node.func, ast.Name)
        and node.func.id in ("min", "max")
        and node.func.id not in params
        and len(node.args) == 2
        and not node.keywords
    ):
        op = "minimum" if node.func.id == "min" else "maximum"
        return Expr(op, tuple(_lower(arg, params) for arg in node.args))
    raise UnsupportedExpression(f"Unsupported syntax: {type(node).__name__}")


def _condition(node: ast.AST, params: set[str]) -> Expr:
    if isinstance(node, ast.Compare) and len(node.ops) == 1 and type(node.ops[0]) in _COMPARE:
        return Expr(
            _COMPARE[type(node.ops[0])],
            (_lower(node.left, params), _lower(node.comparators[0], params)),
        )
    raise UnsupportedExpression("Conditional tests must be numeric comparisons")


def _return_value(body: list[ast.stmt], params: set[str]) -> Expr:
    if body and isinstance(body[0], ast.Expr) and isinstance(body[0].value, ast.Constant):
        if isinstance(body[0].value.value, str):  # function docstring
            body = body[1:]
    if len(body) == 1 and isinstance(body[0], ast.Return) and body[0].value is not None:
        return _lower(body[0].value, params)
    # A common scalar guard: if condition: return a; return b.
    if body and isinstance(body[0], ast.If):
        branch = body[0]
        if branch.orelse and len(body) > 1:
            raise UnsupportedExpression("Statements following an if/else")
        return Expr(
            "if_else",
            (
                _condition(branch.test, params),
                _return_value(branch.body, params),
                _return_value(branch.orelse or body[1:], params),
            ),
        )
    raise UnsupportedExpression("Expected a single return or a conditional return")


@dataclass(frozen=True)
class BatchResult:
    values: np.ndarray
    backend: str
    fallback_reason: str | None = None


class SymbolicResolver:
    """Compile once, then execute a numeric resolver across a batch of columns.

    Inputs must be 1-D float64 arrays of equal length. Native execution supports
    finite values, with ordinary Python fallback for unsupported code and
    non-finite inputs/results. Computations that require Python integers,
    nulls, object values, side effects or exact signed-zero behavior are outside
    this experiment's contract.
    """

    def __init__(self, fn: Callable[..., float]) -> None:
        self.fn = fn
        signature = inspect.signature(fn)
        if not signature.parameters or any(
            p.kind != inspect.Parameter.POSITIONAL_OR_KEYWORD for p in signature.parameters.values()
        ):
            raise ValueError("Resolver needs ordinary named arguments")
        self.parameters = tuple(signature.parameters)
        self.expression: Expr | None = None
        self.fallback_reason: str | None = None
        try:
            source = ast.parse(textwrap.dedent(inspect.getsource(fn)))
            if len(source.body) != 1 or not isinstance(source.body[0], ast.FunctionDef):
                raise UnsupportedExpression("Expected a synchronous function definition")
            definition = source.body[0]
            if definition.decorator_list:
                raise UnsupportedExpression("Decorated functions")
            # Don't optimize functions with closure state or shadowed builtins.
            closure = inspect.getclosurevars(fn)
            if closure.nonlocals or closure.globals:
                raise UnsupportedExpression("External or closure state")
            if any(
                name in closure.builtins and closure.builtins[name] is not getattr(builtins, name)
                for name in ("min", "max")
            ):
                raise UnsupportedExpression("Shadowed builtin")
            self.expression = _return_value(definition.body, set(self.parameters))
        except (OSError, TypeError, SyntaxError, UnsupportedExpression, OverflowError) as exc:
            self.fallback_reason = str(exc)

    def validate_columns(self, columns: Mapping[str, np.ndarray]) -> list[np.ndarray]:
        if set(columns) != set(self.parameters):
            raise ValueError("Columns must match the resolver's parameters")
        arrays = [np.asarray(columns[p]) for p in self.parameters]
        if any(a.ndim != 1 or a.dtype != np.float64 for a in arrays):
            raise ValueError("Every input column must be a one-dimensional float64 array")
        if len({len(a) for a in arrays}) != 1:
            raise ValueError("All columns must have the same length")
        return arrays

    def run(self, columns: Mapping[str, np.ndarray], *, force_python: bool = False) -> BatchResult:
        arrays = self.validate_columns(columns)
        size = len(arrays[0])
        reason = "Python explicitly requested" if force_python else self.fallback_reason
        if not force_python and self.expression is not None:
            if all(np.isfinite(a).all() for a in arrays):
                try:
                    with np.errstate(divide="raise", over="raise", invalid="raise"):
                        table = dict(zip(self.parameters, arrays, strict=True))
                        values = self.expression.evaluate(table)
                        output = np.broadcast_to(values, (size,)).astype(np.float64, copy=True)
                        if np.isfinite(output).all():
                            return BatchResult(output, "numpy")
                    reason = "Non-finite result"
                except FloatingPointError:
                    # np.where evaluates both branches. If an inactive branch
                    # fails, replay scalar Python to preserve short-circuiting.
                    reason = "Floating-point exception in native evaluation"
            else:
                reason = "Non-finite input"
        rows = zip(*(a.tolist() for a in arrays), strict=True)
        output = np.fromiter((self.fn(*row) for row in rows), dtype=np.float64, count=size)
        return BatchResult(output, "python", reason)
