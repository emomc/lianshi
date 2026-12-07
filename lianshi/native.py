from __future__ import annotations

import os
import shutil
import subprocess
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass, field
from pathlib import Path
from tempfile import TemporaryDirectory

from . import syntax


class BuildError(Exception):
    """The C toolchain could not produce an executable."""


@dataclass(frozen=True)
class _Variable:
    c_name: str
    mutable: bool


@dataclass(eq=False)
class _Formula:
    expression: syntax.Expr
    visible: dict[str, _Variable | _Formula]


@dataclass
class _Scope:
    visible: dict[str, _Variable | _Formula] = field(default_factory=dict)
    local_names: set[str] = field(default_factory=set)

    def define(self, token: syntax.Token, binding: _Variable | _Formula) -> None:
        if token.text in self.local_names:
            raise token.error(f"name '{token.text}' is already declared in this scope")
        self.local_names.add(token.text)
        self.visible[token.text] = binding


_BUILTINS = {"print": 1, "len": 1, "canvas": 2, "circle": 3}
_MIN_I64 = -(1 << 63)
_MAX_I64 = (1 << 63) - 1


def _position(token: syntax.Token) -> str:
    return f"(LiPos){{{token.line}, {token.column}}}"


def _c_text(data: bytes) -> str:
    return '"' + "".join(f"\\{byte:03o}" for byte in data) + '"'


class _Emitter:
    def __init__(self) -> None:
        self.lines = ['#include "native_runtime.h"', '#include "native_window.h"', ""]
        self.indent = 0
        self.variable_number = 0
        self.active_formulas: set[_Formula] = set()

    def emit(self, statements: list[syntax.Stmt]) -> str:
        with self._block("int main(void)"):
            scope = _Scope()
            for statement in statements:
                try:
                    self._statement(statement, scope)
                except RecursionError:
                    raise statement.token.error("expression too deep for native compilation") from None
            self._line("li_show();")
            self._line("return 0;")
        return "\n".join(self.lines) + "\n"

    def _line(self, code: str) -> None:
        self.lines.append("    " * self.indent + code)

    @contextmanager
    def _block(self, header: str = "") -> Iterator[None]:
        self._line(f"{header} {{" if header else "{")
        self.indent += 1
        try:
            yield
        finally:
            self.indent -= 1
        self._line("}")

    def _store(self, value: str) -> str:
        self.variable_number += 1
        name = f"li_v{self.variable_number}"
        self._line(f"LiValue {name} = {value};")
        return name

    def _body(self, block: syntax.Block, enclosing: _Scope) -> None:
        scope = _Scope(enclosing.visible.copy())
        for statement in block.statements:
            self._statement(statement, scope)

    def _statement(self, statement: syntax.Stmt, scope: _Scope) -> None:
        match statement:
            case syntax.Binding(name=name, initializer=initializer, mutable=mutable):
                value = self._store(self._expression(initializer, scope))
                scope.define(name, _Variable(value, mutable))
            case syntax.Derive(name=name, expression=expression):
                formula = _Formula(expression, scope.visible.copy())
                scope.define(name, formula)
                formula.visible[name.text] = formula
            case syntax.Assign(token=name, value=expression):
                binding = scope.visible.get(name.text)
                if binding is None:
                    raise name.error(f"undefined name '{name.text}'")
                if not isinstance(binding, _Variable) or not binding.mutable:
                    raise name.error(f"cannot assign to immutable name '{name.text}'")
                value = self._expression(expression, scope)
                self._line(f"{binding.c_name} = {value};")
            case syntax.If(condition=condition, consequence=consequence, alternative=alternative):
                value = self._expression(condition, scope)
                with self._block(f"if (li_truth({value}, {_position(condition.token)}))"):
                    self._body(consequence, scope)
                if alternative is not None:
                    with self._block("else"):
                        if isinstance(alternative, syntax.Block):
                            self._body(alternative, scope)
                        else:
                            self._statement(alternative, scope)
            case syntax.While(condition=condition, body=body):
                with self._block("while (true)"):
                    value = self._expression(condition, scope)
                    self._line(f"if (!li_truth({value}, {_position(condition.token)})) break;")
                    self._body(body, scope)
            case syntax.ExpressionStmt(expression=expression):
                value = self._expression(expression, scope)
                self._line(f"(void){value};")
            case syntax.Block():
                with self._block():
                    self._body(statement, scope)
            case syntax.Function() | syntax.Return():
                raise statement.token.error("native compilation does not support user-defined functions yet")
            case _:
                raise AssertionError(f"Unhandled statement {type(statement).__name__}")

    def _expression(self, expression: syntax.Expr, scope: _Scope) -> str:
        match expression:
            case syntax.Literal(token=token, value=value):
                if value is None:
                    return "li_nil()"
                if type(value) is bool:
                    return "li_bool(true)" if value else "li_bool(false)"
                if isinstance(value, str):
                    data = value.encode("utf-8")
                    return f"li_text({_c_text(data)}, {len(data)})"
                if not _MIN_I64 <= value <= _MAX_I64:
                    raise token.error("native integer literal is outside the signed 64-bit range")
                return f"li_int(INT64_C({value}))"
            case syntax.Name(token=name):
                return self._read(name, scope)
            case syntax.Unary(token=operator, operand=operand):
                if (operator.text == "-" and isinstance(operand, syntax.Literal)
                        and operand.value == -_MIN_I64):
                    return "li_int(INT64_MIN)"
                value = self._expression(operand, scope)
                return self._store(f'li_unary("{operator.text}", {value}, {_position(operator)})')
            case syntax.Binary():
                return self._binary(expression, scope)
            case syntax.Call():
                return self._call(expression, scope)
            case syntax.ListExpr() | syntax.Index():
                raise expression.token.error("native compilation does not support lists or indexing yet")
            case _:
                raise AssertionError(f"Unhandled expression {type(expression).__name__}")

    def _read(self, name: syntax.Token, scope: _Scope) -> str:
        binding = scope.visible.get(name.text)
        if isinstance(binding, _Variable):
            return binding.c_name
        if binding is None:
            if name.text in _BUILTINS:
                raise name.error("native compilation requires calling builtins by name")
            raise name.error(f"undefined name '{name.text}'")
        if binding in self.active_formulas:
            self._line(f'li_fail({_position(name)}, "circular dependency in derived binding");')
            return "li_nil()"

        self.active_formulas.add(binding)
        try:
            return self._expression(binding.expression, _Scope(binding.visible))
        finally:
            self.active_formulas.remove(binding)

    def _binary(self, expression: syntax.Binary, scope: _Scope) -> str:
        operator = expression.token
        position = _position(operator)
        left = self._expression(expression.left, scope)
        if operator.text in ("&&", "||"):
            result = self._store(f"li_bool(li_truth({left}, {position}))")
            invert = "!" if operator.text == "||" else ""
            with self._block(f"if ({invert}li_truth({result}, {position}))"):
                right = self._expression(expression.right, scope)
                self._line(f"{result} = li_bool(li_truth({right}, {position}));")
            return result

        right = self._expression(expression.right, scope)
        return self._store(f'li_binary("{operator.text}", {left}, {right}, {position})')

    def _call(self, expression: syntax.Call, scope: _Scope) -> str:
        callee = expression.callee
        if not isinstance(callee, syntax.Name):
            raise expression.token.error("native compilation requires calling builtins by name")
        name = callee.token.text
        if name not in _BUILTINS or name in scope.visible:
            raise callee.token.error("native compilation requires calling builtins by name")
        if len(expression.arguments) != _BUILTINS[name]:
            raise expression.token.error(f"'{name}' expects {_BUILTINS[name]} argument(s)")

        arguments = [self._expression(argument, scope) for argument in expression.arguments]
        position = _position(expression.token)
        call = f"li_{name}({', '.join([*arguments, position])})"
        if name == "len":
            return self._store(call)
        if self.active_formulas:
            self._line(f'''li_fail({position}, "cannot call '{name}' while evaluating a derived binding");''')
        else:
            self._line(f"{call};")
        return "li_nil()"


def build(source: str, output: Path) -> None:
    """Compile Lianshi source to a native Windows executable using GCC."""
    c_source = _Emitter().emit(syntax.parse(source))
    if os.name != "nt":
        raise BuildError("native compilation currently targets Windows")
    compiler = shutil.which("gcc")
    if compiler is None:
        raise BuildError("native compilation requires MinGW-w64 GCC on PATH")

    output = output.resolve()
    include = Path(__file__).resolve().parent
    with TemporaryDirectory(prefix=".lianshi-build-", dir=output.parent) as temporary:
        directory = Path(temporary)
        c_file = directory / "program.c"
        executable = directory / "program.exe"
        c_file.write_text(c_source, encoding="ascii")
        result = subprocess.run(
            [compiler, "-std=c11", "-O2", "-static", "-I", str(include), str(c_file),
             "-o", str(executable), "-luser32", "-lgdi32"],
            capture_output=True, encoding="utf-8", errors="replace", check=False,
        )
        if result.returncode != 0:
            message = result.stderr.strip() or f"compiler exited with status {result.returncode}"
            raise BuildError(message)
        os.replace(executable, output)
