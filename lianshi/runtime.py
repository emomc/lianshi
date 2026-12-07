from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass, field
from enum import Enum
from typing import TypeAlias

from . import syntax
from .drawing import Drawing
from .errors import LanguageError


@dataclass(eq=False)
class _Binding:
    name: str
    value: Value | _Formula
    mutable: bool
    previous: _Binding | None


@dataclass
class _Scope:
    # Each declaration extends the visible chain. Closures retain the chain
    # at their declaration while sharing the values of existing bindings.
    visible: _Binding | None = None
    local_names: set[str] = field(default_factory=set)

    def define(self, name: str, value: Value, mutable: bool = False) -> _Binding:
        binding = _Binding(name, value, mutable, self.visible)
        self.visible = binding
        self.local_names.add(name)
        return binding

    def resolve(self, token: syntax.Token) -> _Binding:
        binding = self.visible
        while binding is not None:
            if binding.name == token.text:
                return binding
            binding = binding.previous
        raise _error(token, f"undefined name '{token.text}'")


@dataclass(eq=False, frozen=True)
class _Function:
    declaration: syntax.Function
    closure: _Binding


@dataclass(eq=False, frozen=True)
class _Formula:
    declaration: syntax.Derive
    closure: _Binding


class _Builtin(Enum):
    PRINT = "print"
    LENGTH = "len"
    CANVAS = "canvas"
    CIRCLE = "circle"


Value: TypeAlias = int | bool | str | None | tuple["Value", ...] | _Function | _Builtin


class _Returned(Exception):
    def __init__(self, value: Value):
        self.value = value


def _error(token: syntax.Token, message: str) -> LanguageError:
    return LanguageError(message, token.line, token.column)


def _boolean(value: Value, token: syntax.Token) -> bool:
    if type(value) is bool:
        return value
    raise _error(token, "expected a Boolean (true or false)")


def _equal(left: Value, right: Value) -> bool:
    if type(left) is not type(right):
        return False
    if isinstance(left, tuple) and isinstance(right, tuple):
        return len(left) == len(right) and all(_equal(a, b) for a, b in zip(left, right))
    return left == right


def _format_value(value: Value, *, in_list: bool = False) -> str:
    if value is None:
        return "nil"
    if type(value) is bool:
        return "true" if value else "false"
    if isinstance(value, str):
        if in_list:
            escaped = (
                value.replace("\\", "\\\\")
                .replace('"', '\\"')
                .replace("\n", "\\n")
                .replace("\r", "\\r")
                .replace("\t", "\\t")
            )
            return f'"{escaped}"'
        return value
    if isinstance(value, tuple):
        return "[" + ", ".join(_format_value(item, in_list=True) for item in value) + "]"
    if isinstance(value, _Function):
        return f"<fn {value.declaration.name.text}>"
    if isinstance(value, _Builtin):
        return f"<builtin {value.value}>"
    return str(value)


class _Interpreter:
    def __init__(self, output: Callable[[str], None], drawing: Drawing | None):
        self.output = output
        self.drawing = drawing
        self.active_formulas: set[_Formula] = set()

    def execute(self, statements: list[syntax.Stmt]) -> None:
        builtins = _Scope()
        for builtin in _Builtin:
            builtins.define(builtin.value, builtin)
        scope = _Scope(builtins.visible)
        for statement in statements:
            try:
                self._execute(statement, scope)
            except RecursionError:
                raise _error(statement.token, "maximum evaluation depth exceeded") from None

    def _execute(self, statement: syntax.Stmt, scope: _Scope) -> None:
        match statement:
            case syntax.Binding(name=name, initializer=initializer, mutable=mutable):
                self._require_available(name, scope)
                scope.define(name.text, self._evaluate(initializer, scope), mutable)
            case syntax.Derive(name=name):
                self._require_available(name, scope)
                binding = scope.define(name.text, None)
                binding.value = _Formula(statement, binding)
            case syntax.Assign(token=name, value=expression):
                if self.active_formulas:
                    raise _error(name, "cannot assign while evaluating a derived binding")
                binding = scope.resolve(name)
                if not binding.mutable:
                    raise _error(name, f"cannot assign to immutable name '{name.text}'")
                binding.value = self._evaluate(expression, scope)
            case syntax.Function(name=name):
                self._require_available(name, scope)
                binding = scope.define(name.text, None)
                binding.value = _Function(statement, binding)
            case syntax.Return(value=value):
                raise _Returned(self._evaluate(value, scope) if value is not None else None)
            case syntax.If(condition=condition, consequence=consequence, alternative=alternative):
                if _boolean(self._evaluate(condition, scope), condition.token):
                    self._execute_block(consequence, scope)
                elif alternative is not None:
                    self._execute(alternative, scope)
            case syntax.While(condition=condition, body=body):
                while _boolean(self._evaluate(condition, scope), condition.token):
                    self._execute_block(body, scope)
            case syntax.ExpressionStmt(expression=expression):
                self._evaluate(expression, scope)
            case syntax.Block():
                self._execute_block(statement, scope)
            case _:
                raise AssertionError(f"Unhandled statement {type(statement).__name__}")

    @staticmethod
    def _require_available(name: syntax.Token, scope: _Scope) -> None:
        if name.text in scope.local_names:
            raise _error(name, f"name '{name.text}' is already declared in this scope")

    def _execute_block(self, block: syntax.Block, scope: _Scope) -> None:
        child = _Scope(scope.visible)
        for statement in block.statements:
            self._execute(statement, child)

    def _evaluate(self, expression: syntax.Expr, scope: _Scope) -> Value:
        match expression:
            case syntax.Literal(value=value):
                return value
            case syntax.Name(token=token):
                return self._read(token, scope)
            case syntax.ListExpr(items=items):
                return tuple(self._evaluate(item, scope) for item in items)
            case syntax.Unary(token=operator, operand=operand):
                value = self._evaluate(operand, scope)
                if operator.text == "!":
                    return not _boolean(value, operator)
                if type(value) is int:
                    return -value
                raise _error(operator, "unary '-' expects an integer")
            case syntax.Binary():
                return self._binary(expression, scope)
            case syntax.Call(token=token, callee=callee, arguments=arguments):
                function = self._evaluate(callee, scope)
                values = [self._evaluate(argument, scope) for argument in arguments]
                return self._call(function, values, token)
            case syntax.Index(token=token, target=target, index=index):
                value = self._evaluate(target, scope)
                offset = self._evaluate(index, scope)
                if not isinstance(value, (tuple, str)):
                    raise _error(token, "only lists and strings can be indexed")
                if type(offset) is not int:
                    raise _error(token, "index must be an integer")
                if not 0 <= offset < len(value):
                    raise _error(token, "index out of range")
                return value[offset]
            case _:
                raise AssertionError(f"Unhandled expression {type(expression).__name__}")

    def _read(self, token: syntax.Token, scope: _Scope) -> Value:
        value = scope.resolve(token).value
        if not isinstance(value, _Formula):
            return value

        if value in self.active_formulas:
            raise _error(token, f"circular dependency in derived binding '{token.text}'")
        self.active_formulas.add(value)
        try:
            return self._evaluate(value.declaration.expression, _Scope(value.closure))
        finally:
            self.active_formulas.remove(value)

    def _binary(self, expression: syntax.Binary, scope: _Scope) -> Value:
        operator = expression.token
        left = self._evaluate(expression.left, scope)
        if operator.text == "&&":
            return _boolean(left, operator) and _boolean(self._evaluate(expression.right, scope), operator)
        if operator.text == "||":
            return _boolean(left, operator) or _boolean(self._evaluate(expression.right, scope), operator)

        right = self._evaluate(expression.right, scope)
        match operator.text:
            case "==":
                return _equal(left, right)
            case "!=":
                return not _equal(left, right)
            case "+" if isinstance(left, str) and isinstance(right, str):
                return left + right

        if type(left) is not int or type(right) is not int:
            raise _error(operator, f"operator '{operator.text}' expects two integers")

        match operator.text:
            case "+":
                return left + right
            case "-":
                return left - right
            case "*":
                return left * right
            case "/" | "%":
                if right == 0:
                    raise _error(operator, "division by zero")
                quotient = abs(left) // abs(right)
                if (left < 0) != (right < 0):
                    quotient = -quotient
                return quotient if operator.text == "/" else left - quotient * right
            case "<":
                return left < right
            case "<=":
                return left <= right
            case ">":
                return left > right
            case ">=":
                return left >= right
            case _:
                raise AssertionError(f"Unhandled operator {operator.text!r}")

    def _call(self, function: Value, arguments: list[Value], token: syntax.Token) -> Value:
        if isinstance(function, _Function):
            parameters = function.declaration.parameters
            if len(arguments) != len(parameters):
                raise _error(token, f"'{function.declaration.name.text}' expects {len(parameters)} argument(s)")
            scope = _Scope(function.closure)
            for parameter, argument in zip(parameters, arguments):
                scope.define(parameter.text, argument)
            try:
                for statement in function.declaration.body.statements:
                    self._execute(statement, scope)
            except _Returned as returned:
                return returned.value
            except RecursionError:
                raise _error(token, "maximum evaluation depth exceeded") from None
            return None

        if not isinstance(function, _Builtin):
            raise _error(token, "value is not callable")
        if function in (_Builtin.CANVAS, _Builtin.CIRCLE):
            return self._draw(function, arguments, token)
        if len(arguments) != 1:
            raise _error(token, f"'{function.value}' expects one argument")

        value = arguments[0]
        if function is _Builtin.LENGTH:
            if isinstance(value, (str, tuple)):
                return len(value)
            raise _error(token, "'len' expects a list or string")

        if self.active_formulas:
            raise _error(token, "cannot print while evaluating a derived binding")
        try:
            line = _format_value(value)
        except (ValueError, RecursionError):
            raise _error(token, "value is too large to print") from None
        self.output(line)
        return None

    def _draw(self, function: _Builtin, arguments: list[Value], token: syntax.Token) -> None:
        name = function.value
        if self.active_formulas:
            raise _error(token, f"cannot call '{name}' while evaluating a derived binding")
        if self.drawing is None:
            raise _error(token, f"'{name}' requires a drawing")

        expected = 2 if function is _Builtin.CANVAS else 3
        if len(arguments) != expected or any(type(value) is not int for value in arguments):
            raise _error(token, f"'{name}' expects {expected} integer arguments")

        try:
            if function is _Builtin.CANVAS:
                self.drawing.canvas(*arguments)
            else:
                self.drawing.circle(*arguments)
        except ValueError as error:
            raise _error(token, str(error)) from None


def run(source: str, output: Callable[[str], None] = print, *, drawing: Drawing | None = None) -> None:
    """Parse and execute one Lianshi program with fresh state."""
    _Interpreter(output, drawing).execute(syntax.parse(source))
