"""A small safe symbolic calculator. Expressions are parsed from a strict AST whitelist."""
from __future__ import annotations
from .process_runtime import worker_command

import ast
import json
import re
import subprocess
import sys
from pathlib import Path

from . import vendorpath

vendorpath.enable()
import sympy as sp

VARIABLES = {'x', 'y', 'z', 't', 'u', 'v', 'n', 'theta', 'alpha', 'beta'}
FUNCTIONS = {
    'sin': sp.sin, 'cos': sp.cos, 'tan': sp.tan,
    'asin': sp.asin, 'acos': sp.acos, 'atan': sp.atan,
    'sinh': sp.sinh, 'cosh': sp.cosh, 'tanh': sp.tanh,
    'exp': sp.exp, 'log': sp.log, 'sqrt': sp.sqrt, 'Abs': sp.Abs,
    'abs': sp.Abs,
}
MAX_EXPRESSION = 220
MAX_AST_NODES = 55
MAX_OUTPUT = 1800
MATH_TERMS = re.compile(r'数学|高数|微积分|极限|导数|求导|积分|微分方程|级数|竞赛题|证明|lim\b|integral|derivative|differentiat|\bsolve\b|[=∫∑√∞≤≥]', re.I)


def is_math_question(text):
    return isinstance(text, str) and bool(MATH_TERMS.search(text))


def _parse(source, symbols):
    if not isinstance(source, str) or not source.strip() or len(source) > MAX_EXPRESSION:
        raise ValueError('表达式为空或超过 220 个字符')
    try:
        tree = ast.parse(source.replace('^', '**'), mode='eval')
    except (SyntaxError, ValueError):
        raise ValueError('表达式格式无效；变量用 x、y 等，乘法请写 *') from None
    nodes = list(ast.walk(tree))
    if len(nodes) > MAX_AST_NODES:
        raise ValueError('表达式太复杂，请分步计算')

    def visit(node):
        if isinstance(node, ast.Expression):
            return visit(node.body)
        if isinstance(node, ast.Constant) and type(node.value) in (int, float):
            return sp.Rational(str(node.value))
        if isinstance(node, ast.Name):
            if node.id in symbols:
                return symbols[node.id]
            if node.id == 'pi':
                return sp.pi
            if node.id == 'e':
                return sp.E
            raise ValueError('只支持 x、y、z、t、u、v、n、theta、alpha、beta、pi 和 e')
        if isinstance(node, ast.UnaryOp) and isinstance(node.op, (ast.UAdd, ast.USub)):
            value = visit(node.operand)
            return value if isinstance(node.op, ast.UAdd) else -value
        if isinstance(node, ast.BinOp) and isinstance(node.op, (ast.Add, ast.Sub, ast.Mult, ast.Div, ast.Pow)):
            left, right = visit(node.left), visit(node.right)
            if isinstance(node.op, ast.Add):
                return left + right
            if isinstance(node.op, ast.Sub):
                return left - right
            if isinstance(node.op, ast.Mult):
                return left * right
            if isinstance(node.op, ast.Div):
                return left / right
            if not right.is_number or right.is_real is not True or abs(float(right)) > 12:
                raise ValueError('为保证运算可控，指数绝对值不能大于 12')
            return left ** right
        if isinstance(node, ast.Call) and isinstance(node.func, ast.Name):
            function = FUNCTIONS.get(node.func.id)
            if function is None or node.keywords or not 1 <= len(node.args) <= 2:
                raise ValueError('这个函数或调用方式不在支持范围内')
            return function(*(visit(arg) for arg in node.args))
        raise ValueError('表达式含有不支持的语法')

    return visit(tree)


def calculate(request):
    if not isinstance(request, dict) or set(request) - {'operation', 'expression', 'variable', 'target', 'lower', 'upper', 'order'}:
        raise ValueError('运算请求字段无效')
    operation = request.get('operation')
    if operation not in {'differentiate', 'integrate', 'limit', 'solve', 'simplify', 'series'}:
        raise ValueError('不支持这个符号运算')
    variable_name = request.get('variable', 'x')
    if variable_name not in VARIABLES:
        raise ValueError('请选择支持的变量符号')
    variable = sp.Symbol(variable_name, real=True)
    symbols = {name: sp.Symbol(name, real=True) for name in VARIABLES}
    expression_text = request.get('expression')
    if not isinstance(expression_text, str) or len(expression_text) > MAX_EXPRESSION:
        raise ValueError('表达式为空或超过 220 个字符')
    if operation == 'solve' and '=' in expression_text:
        if expression_text.count('=') != 1:
            raise ValueError('方程只能含一个等号')
        left, right = expression_text.split('=')
        expression = _parse(left, symbols) - _parse(right, symbols)
    else:
        expression = _parse(expression_text, symbols)
    if operation == 'differentiate':
        order = request.get('order', 1)
        if type(order) is not int or not 1 <= order <= 4:
            raise ValueError('求导阶数须为 1 至 4')
        result = sp.diff(expression, variable, order)
    elif operation == 'integrate':
        lower, upper = request.get('lower'), request.get('upper')
        if (lower is None) != (upper is None):
            raise ValueError('定积分需要同时填写积分下限和上限')
        if lower is None:
            result = sp.integrate(expression, variable)
        else:
            lo = _parse(str(lower), symbols)
            hi = _parse(str(upper), symbols)
            result = sp.integrate(expression, (variable, lo, hi))
    elif operation == 'limit':
        target = _parse(str(request.get('target', '0')), symbols)
        result = sp.limit(expression, variable, target)
    elif operation == 'solve':
        result = sp.solve(expression, variable)
    elif operation == 'series':
        target = _parse(str(request.get('target', '0')), symbols)
        order = request.get('order', 5)
        if type(order) is not int or not 2 <= order <= 8:
            raise ValueError('展开阶数须为 2 至 8')
        result = sp.series(expression, variable, target, order)
    else:
        result = sp.simplify(expression)
    rendered = sp.sstr(result)
    if len(rendered) > MAX_OUTPUT:
        raise ValueError('结果过长，请缩小表达式或分步计算')
    approximate = None
    if getattr(result, 'is_number', False) is True and result.is_finite is True:
        approximate = str(sp.N(result, 12))
    return {'operation': operation, 'variable': variable_name,
            'exact': rendered, 'approximate': approximate,
            'verified_by': 'SymPy exact symbolic computation'}


def run(request):
    command = worker_command('app.math_solver','--worker')
    try:
        proc = subprocess.run(command, input=json.dumps(request).encode('utf-8'),
                              capture_output=True, timeout=6,
                              cwd=Path(__file__).resolve().parent.parent,
                              creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0))
    except subprocess.TimeoutExpired:
        raise ValueError('这道式子计算超过 6 秒，请拆成更小的步骤') from None
    try:
        result = json.loads(proc.stdout.decode('utf-8'))
    except (ValueError, UnicodeError):
        raise ValueError('符号计算没有返回有效结果') from None
    if proc.returncode:
        raise ValueError(result.get('error', '符号计算失败'))
    return result


def main():
    request = json.loads(sys.stdin.buffer.read(4096))
    try:
        result = calculate(request) if '--worker' in sys.argv else run(request)
    except ValueError as exc:
        result = {'error': str(exc)}
        sys.stdout.write(json.dumps(result, ensure_ascii=False))
        raise SystemExit(2)
    sys.stdout.write(json.dumps(result, ensure_ascii=False))


if __name__ == '__main__':
    main()
