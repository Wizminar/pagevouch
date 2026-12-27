"""Formulas over named, dated figures, evaluated without eval().

Grammar: numbers, + - * / **, parentheses, avg(...), abs(...), max(...), min(...), and metric[year] references.
The allow-listed AST walk follows the calculator in Shrey-Vhr/company-research-agent (MIT), extended with metric[year]
references, functions and bounded powers. See NOTICE.md.
"""
import ast
import operator
from statistics import fmean

OPS = {ast.Add: operator.add, ast.Sub: operator.sub, ast.Mult: operator.mul, ast.Div: operator.truediv}
FUNCS = {"avg": lambda *a: fmean(a), "abs": abs, "max": max, "min": min}


class FormulaError(ValueError):
    pass


def _parse(expr):
    if len(expr) > 600:
        raise FormulaError("Formula is too long.")
    try:
        return ast.parse(expr.strip(), mode="eval").body
    except SyntaxError:
        raise FormulaError(f"Not a valid formula: {expr!r}") from None


def _ref(node):
    """metric[2022] -> ("metric", 2022), else None."""
    if isinstance(node, ast.Subscript) and isinstance(node.value, ast.Name) and isinstance(node.slice, ast.Constant):
        return node.value.id, int(node.slice.value)
    return None


def references(expr):
    return list(dict.fromkeys(r for n in ast.walk(_parse(expr)) if (r := _ref(n))))


def evaluate(expr, values=None):
    """`values` maps (metric, year) to a number. Raises FormulaError on anything outside the grammar."""
    values = values or {}

    def walk(n):
        if isinstance(n, ast.Constant) and type(n.value) in (int, float):
            return n.value
        if ref := _ref(n):
            if ref not in values:
                raise FormulaError(f"No value for {ref[0]}[{ref[1]}].")
            return values[ref]
        if isinstance(n, ast.BinOp):
            left, right = walk(n.left), walk(n.right)
            if type(n.op) in OPS:
                return OPS[type(n.op)](left, right)
            if isinstance(n.op, ast.Pow) and abs(right) <= 5:
                return left**right
        if isinstance(n, ast.UnaryOp) and isinstance(n.op, (ast.USub, ast.UAdd)):
            return -walk(n.operand) if isinstance(n.op, ast.USub) else walk(n.operand)
        if isinstance(n, ast.Call) and isinstance(n.func, ast.Name) and n.func.id in FUNCS and n.args and not n.keywords:
            return FUNCS[n.func.id](*[walk(a) for a in n.args])
        raise FormulaError(f"Not allowed in a formula: {ast.unparse(n)}")

    try:
        result = walk(_parse(expr))
    except ZeroDivisionError:
        raise FormulaError("Division by zero.") from None
    if isinstance(result, complex):
        raise FormulaError("Result is not a real number.")
    return float(result)
