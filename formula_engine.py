"""Safe formula engine using pure AST evaluation.

No eval/exec at all. Only allows:
- Arithmetic operators: +, -, *, /, //, %, **
- Unary: +, -
- Whitelisted functions: log, log10, sqrt, abs, exp, power, round, min, max
- DataFrame column references (by name)
- Numeric constants
"""

from __future__ import annotations

import ast
from dataclasses import dataclass, field

import numpy as np
import pandas as pd

from config import PLOT_CATEGORIES, device_formula_params


@dataclass
class FormulaRule:
    target_col: str
    expression: str
    description: str = ""


@dataclass
class FormulaResult:
    df: pd.DataFrame
    warnings: list[str] = field(default_factory=list)


# Whitelisted functions — vectorized numpy equivalents
_WHITELIST_FUNCS: dict[str, object] = {
    "log": np.log,
    "log10": np.log10,
    "sqrt": np.sqrt,
    "abs": np.abs,
    "exp": np.exp,
    "power": np.power,
    "round": np.round,
    "min": np.minimum,  # element-wise min, not Python builtin
    "max": np.maximum,  # element-wise max, not Python builtin
}

# Allowed AST node types
_ALLOWED_NODES = (
    ast.Expression,
    ast.BinOp,
    ast.UnaryOp,
    ast.Constant,
    ast.Name,
    ast.Call,
    ast.Load,
    ast.Add,
    ast.Sub,
    ast.Mult,
    ast.Div,
    ast.FloorDiv,
    ast.Mod,
    ast.Pow,
    ast.UAdd,
    ast.USub,
)

# Disallowed name patterns (dunder, private)
_BLOCKED_NAME_PATTERNS = ("__",)


def _validate_ast(node: ast.AST, allowed_names: set[str]) -> list[str]:
    """Walk AST and validate all nodes are safe. Returns list of errors."""
    errors: list[str] = []

    for child in ast.walk(node):
        # Check node type is allowed
        if not isinstance(child, _ALLOWED_NODES):
            errors.append(
                f"Disallowed AST node: {type(child).__name__}"
            )
            continue

        # Check names (variables and functions)
        if isinstance(child, ast.Name):
            name = child.id
            for pattern in _BLOCKED_NAME_PATTERNS:
                if pattern in name:
                    errors.append(f"Blocked name pattern: '{name}'")
            if name not in _WHITELIST_FUNCS and name not in allowed_names:
                errors.append(f"Unknown name: '{name}'")

        # Check function calls — function must be a whitelisted Name
        if isinstance(child, ast.Call):
            if isinstance(child.func, ast.Name):
                if child.func.id not in _WHITELIST_FUNCS:
                    errors.append(f"Unknown function: '{child.func.id}'")
            else:
                errors.append("Only simple function calls are allowed (no method calls)")

        # Disallow attribute access (obj.method)
        if isinstance(child, ast.Attribute):
            errors.append(f"Attribute access not allowed: '.{child.attr}'")

    return errors


_BINOP_MAP = {
    ast.Add: lambda a, b: a + b,
    ast.Sub: lambda a, b: a - b,
    ast.Mult: lambda a, b: a * b,
    ast.Div: lambda a, b: a / b,
    ast.FloorDiv: lambda a, b: a // b,
    ast.Mod: lambda a, b: a % b,
    ast.Pow: lambda a, b: a ** b,
}

_UNARYOP_MAP = {
    ast.UAdd: lambda a: +a,
    ast.USub: lambda a: -a,
}


def _eval_node(node: ast.AST, namespace: dict[str, object]) -> object:
    """Recursively evaluate an AST node using only the whitelist namespace.

    Pure evaluation — never calls Python eval() or exec().
    """
    if isinstance(node, ast.Expression):
        return _eval_node(node.body, namespace)

    if isinstance(node, ast.Constant):
        return node.value

    if isinstance(node, ast.Name):
        if node.id not in namespace:
            raise ValueError(f"Unknown name: '{node.id}'")
        return namespace[node.id]

    if isinstance(node, ast.BinOp):
        left = _eval_node(node.left, namespace)
        right = _eval_node(node.right, namespace)
        op_func = _BINOP_MAP.get(type(node.op))
        if op_func is None:
            raise ValueError(f"Unsupported operator: {type(node.op).__name__}")
        return op_func(left, right)

    if isinstance(node, ast.UnaryOp):
        operand = _eval_node(node.operand, namespace)
        op_func = _UNARYOP_MAP.get(type(node.op))
        if op_func is None:
            raise ValueError(f"Unsupported unary operator: {type(node.op).__name__}")
        return op_func(operand)

    if isinstance(node, ast.Call):
        if not isinstance(node.func, ast.Name):
            raise ValueError("Only simple function calls allowed")
        func_name = node.func.id
        if func_name not in _WHITELIST_FUNCS:
            raise ValueError(f"Unknown function: '{func_name}'")
        func = _WHITELIST_FUNCS[func_name]
        args = [_eval_node(arg, namespace) for arg in node.args]
        return func(*args)

    raise ValueError(f"Unsupported AST node: {type(node).__name__}")


def _eval_safe(expr_str: str, namespace: dict[str, object]) -> pd.Series:
    """Parse, validate, and evaluate expression without Python eval()."""
    tree = ast.parse(expr_str, mode="eval")
    errors = _validate_ast(tree, set(namespace.keys()))
    if errors:
        raise ValueError(f"Unsafe expression: {'; '.join(errors)}")
    return _eval_node(tree, namespace)


class FormulaEngine:
    def __init__(self) -> None:
        self._categories: dict[str, list[FormulaRule]] = {}
        # Register built-in categories from config
        for cat_name, cat_def in PLOT_CATEGORIES.items():
            rules = [
                FormulaRule(
                    target_col=f["target_col"],
                    expression=f["expression"],
                    description=f.get("description", ""),
                )
                for f in cat_def.get("formulas", [])
            ]
            self._categories[cat_name] = rules

    def register(self, category: str, rules: list[FormulaRule]) -> None:
        self._categories[category] = rules

    def list_categories(self) -> list[str]:
        return list(self._categories.keys())

    def apply(
        self, df: pd.DataFrame, category: str, params: dict[str, str] | None = None
    ) -> FormulaResult:
        """Apply formula rules for a category.

        Args:
            df: Input DataFrame.
            category: Category name.
        params: Optional dict of placeholder replacements, e.g. {"MASS": "140"}.
                Placeholders like {MASS}, {LP_VOL_ML}, {SMALL_VOL_ML},
                {LARGE_VOL_ML} are replaced before evaluation. Volume
                placeholders fall back to the current device configuration
                when not provided, so device edits take effect immediately.

        Returns:
            FormulaResult with new DataFrame and warnings.
        """
        if category not in self._categories:
            return FormulaResult(df=df.copy(), warnings=[f"Unknown category: '{category}'"])

        rules = self._categories[category]
        if not rules:
            return FormulaResult(df=df.copy())

        params = dict(params or {})
        for key, value in device_formula_params().items():
            params.setdefault(key, value)

        result_df = df.copy()
        warnings: list[str] = []

        # Build namespace: DataFrame columns as Series + whitelisted functions
        namespace: dict[str] = {}
        for col in result_df.columns:
            namespace[col] = result_df[col]
        namespace.update(_WHITELIST_FUNCS)

        for rule in rules:
            # Replace placeholders in expression
            expr = rule.expression
            if params:
                for key, val in params.items():
                    expr = expr.replace(f"{{{key}}}", str(val))

            try:
                series = _eval_safe(expr, namespace)
                result_df[rule.target_col] = series
                namespace[rule.target_col] = series
            except ValueError as e:
                warnings.append(f"Formula '{rule.target_col}': {e}")
                result_df[rule.target_col] = float("nan")
            except Exception as e:
                warnings.append(
                    f"Formula '{rule.target_col}': execution error - {e}"
                )
                result_df[rule.target_col] = float("nan")

        return FormulaResult(df=result_df, warnings=warnings)
