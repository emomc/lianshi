from __future__ import annotations

from dataclasses import dataclass

from .errors import LanguageError


@dataclass(frozen=True, slots=True)
class Token:
    kind: str
    text: str
    line: int
    column: int
    value: str | None = None

    def error(self, message: str) -> LanguageError:
        return LanguageError(message, self.line, self.column)


@dataclass(frozen=True, slots=True)
class Node:
    token: Token


class Expr(Node):
    __slots__ = ()


class Stmt(Node):
    __slots__ = ()


@dataclass(frozen=True, slots=True)
class Literal(Expr):
    value: int | str | bool | None


@dataclass(frozen=True, slots=True)
class Name(Expr):
    pass


@dataclass(frozen=True, slots=True)
class ListExpr(Expr):
    items: list[Expr]


@dataclass(frozen=True, slots=True)
class Unary(Expr):
    operand: Expr


@dataclass(frozen=True, slots=True)
class Binary(Expr):
    left: Expr
    right: Expr


@dataclass(frozen=True, slots=True)
class Call(Expr):
    callee: Expr
    arguments: list[Expr]


@dataclass(frozen=True, slots=True)
class Index(Expr):
    target: Expr
    index: Expr


@dataclass(frozen=True, slots=True)
class Binding(Stmt):
    name: Token
    initializer: Expr
    mutable: bool


@dataclass(frozen=True, slots=True)
class Derive(Stmt):
    name: Token
    expression: Expr


@dataclass(frozen=True, slots=True)
class Assign(Stmt):
    value: Expr


@dataclass(frozen=True, slots=True)
class Function(Stmt):
    name: Token
    parameters: list[Token]
    body: Block


@dataclass(frozen=True, slots=True)
class Return(Stmt):
    value: Expr | None


@dataclass(frozen=True, slots=True)
class If(Stmt):
    condition: Expr
    consequence: Block
    alternative: Block | If | None


@dataclass(frozen=True, slots=True)
class While(Stmt):
    condition: Expr
    body: Block


@dataclass(frozen=True, slots=True)
class ExpressionStmt(Stmt):
    expression: Expr


@dataclass(frozen=True, slots=True)
class Block(Stmt):
    statements: list[Stmt]


_KEYWORDS = {
    "derive", "else", "false", "fn", "if", "let", "nil", "return", "true", "var", "while",
}
_SINGLE_SYMBOLS = set("(){}[],;+-*/%!<>=")
_DOUBLE_SYMBOLS = {"!=", "==", "<=", ">=", "&&", "||"}
_ESCAPES = {"n": "\n", "r": "\r", "t": "\t", '"': '"', "\\": "\\"}


class _Lexer:
    def __init__(self, source: str):
        self.source = source.replace("\r\n", "\n").replace("\r", "\n")
        self.offset = 0
        self.line = 1
        self.column = 1

    def scan(self) -> list[Token]:
        tokens = []
        while self.offset < len(self.source):
            start = self.offset
            line, column = self.line, self.column
            char = self._take()

            if char in " \t\n":
                continue
            if char == "/" and self._peek() == "/":
                while self._peek() not in ("", "\n"):
                    self._take()
                continue

            value = None
            pair = char + self._peek()
            if pair in _DOUBLE_SYMBOLS:
                self._take()
                kind = pair
            elif char in _SINGLE_SYMBOLS:
                kind = char
            elif char == '"':
                value = self._string(line, column)
                kind = "string"
            elif char.isascii() and char.isdecimal():
                while self._peek().isascii() and self._peek().isdecimal():
                    self._take()
                kind = "integer"
            elif char.isidentifier():
                while (next_char := self._peek()) and ("_" + next_char).isidentifier():
                    self._take()
                word = self.source[start:self.offset]
                kind = word if word in _KEYWORDS else "identifier"
            else:
                raise LanguageError(f"Unexpected character {char!r}.", line, column)

            tokens.append(Token(kind, self.source[start:self.offset], line, column, value))

        tokens.append(Token("eof", "", self.line, self.column))
        return tokens

    def _peek(self) -> str:
        return self.source[self.offset:self.offset + 1]

    def _take(self) -> str:
        char = self.source[self.offset]
        self.offset += 1
        if char == "\n":
            self.line += 1
            self.column = 1
        else:
            self.column += 1
        return char

    def _string(self, line: int, column: int) -> str:
        pieces = []
        while self._peek() not in ("", "\n"):
            escape_column = self.column
            char = self._take()
            if char == '"':
                return "".join(pieces)
            if char == "\\":
                if self._peek() in ("", "\n"):
                    break
                code = self._take()
                if code not in _ESCAPES:
                    raise LanguageError(f"Unknown escape sequence \\{code}.", line, escape_column)
                char = _ESCAPES[code]
            pieces.append(char)
        raise LanguageError("Unterminated string.", line, column)


_PRECEDENCE = {
    "||": 1,
    "&&": 2,
    "==": 3, "!=": 3,
    "<": 4, "<=": 4, ">": 4, ">=": 4,
    "+": 5, "-": 5,
    "*": 6, "/": 6, "%": 6,
}


class _Parser:
    def __init__(self, tokens: list[Token]):
        self.tokens = tokens
        self.offset = 0
        self.in_function = False

    def program(self) -> list[Stmt]:
        statements = []
        while self._peek().kind != "eof":
            statements.append(self._statement())
        return statements

    def _peek(self) -> Token:
        return self.tokens[self.offset]

    def _take(self) -> Token:
        token = self._peek()
        self.offset += 1
        return token

    def _match(self, *kinds: str) -> Token | None:
        if self._peek().kind in kinds:
            return self._take()
        return None

    def _expect(self, kind: str, message: str) -> Token:
        token = self._match(kind)
        if token is None:
            raise self._peek().error(message)
        return token

    def _statement(self) -> Stmt:
        if token := self._match("let", "var"):
            name = self._expect("identifier", "Expected a binding name.")
            self._expect("=", "Expected '=' after the binding name.")
            initializer = self._expression()
            self._semicolon()
            return Binding(token, name, initializer, token.kind == "var")
        if token := self._match("derive"):
            name = self._expect("identifier", "Expected a formula name.")
            self._expect("=", "Expected '=' after the formula name.")
            expression = self._expression()
            self._semicolon()
            return Derive(token, name, expression)
        if token := self._match("fn"):
            return self._function(token)
        if token := self._match("return"):
            if not self.in_function:
                raise token.error("'return' must be inside a function.")
            value = None if self._peek().kind == ";" else self._expression()
            self._semicolon()
            return Return(token, value)
        if token := self._match("if"):
            return self._if(token)
        if token := self._match("while"):
            return While(token, self._expression(), self._block())
        start = self._peek()
        if start.kind == "{":
            return self._block()
        if start.kind == "identifier" and self.tokens[self.offset + 1].kind == "=":
            self._take()
            self._take()
            value = self._expression()
            self._semicolon()
            return Assign(start, value)
        expression = self._expression()
        self._semicolon()
        return ExpressionStmt(start, expression)

    def _semicolon(self) -> None:
        self._expect(";", "Expected ';' after the statement.")

    def _function(self, token: Token) -> Function:
        name = self._expect("identifier", "Expected a function name.")
        self._expect("(", "Expected '(' after the function name.")
        parameters = []
        names = set()
        if self._peek().kind != ")":
            while True:
                parameter = self._expect("identifier", "Expected a parameter name.")
                if parameter.text in names:
                    raise parameter.error(f"Duplicate parameter {parameter.text!r}.")
                names.add(parameter.text)
                parameters.append(parameter)
                if not self._match(",") or self._peek().kind == ")":
                    break
        self._expect(")", "Expected ')' after the parameters.")

        saved_function, self.in_function = self.in_function, True
        body = self._block()
        self.in_function = saved_function
        return Function(token, name, parameters, body)

    def _if(self, token: Token) -> If:
        condition = self._expression()
        consequence = self._block()
        alternative = None
        if self._match("else"):
            if next_if := self._match("if"):
                alternative = self._if(next_if)
            else:
                alternative = self._block()
        return If(token, condition, consequence, alternative)

    def _block(self) -> Block:
        token = self._expect("{", "Expected '{' to start a block.")
        statements = []
        while self._peek().kind not in ("}", "eof"):
            statements.append(self._statement())
        self._expect("}", "Expected '}' to close the block.")
        return Block(token, statements)

    def _expression(self, minimum: int = 1) -> Expr:
        left = self._unary()
        while (precedence := _PRECEDENCE.get(self._peek().kind, 0)) >= minimum:
            operator = self._take()
            right = self._expression(precedence + 1)
            left = Binary(operator, left, right)
        return left

    def _unary(self) -> Expr:
        if operator := self._match("-", "!"):
            return Unary(operator, self._unary())
        expression = self._primary()
        while token := self._match("(", "["):
            if token.kind == "(":
                expression = Call(token, expression, self._expression_list(")"))
            else:
                index = self._expression()
                self._expect("]", "Expected ']' after the index.")
                expression = Index(token, expression, index)
        return expression

    def _expression_list(self, end: str) -> list[Expr]:
        expressions = []
        if self._peek().kind != end:
            while True:
                expressions.append(self._expression())
                if not self._match(",") or self._peek().kind == end:
                    break
        self._expect(end, f"Expected {end!r} after the expressions.")
        return expressions

    def _primary(self) -> Expr:
        if token := self._match("integer"):
            try:
                value = int(token.text)
            except ValueError:
                raise token.error("Integer literal is too long.") from None
            return Literal(token, value)
        if token := self._match("string"):
            return Literal(token, token.value)
        if token := self._match("true", "false", "nil"):
            values = {"true": True, "false": False, "nil": None}
            return Literal(token, values[token.kind])
        if token := self._match("identifier"):
            return Name(token)
        if self._match("("):
            expression = self._expression()
            self._expect(")", "Expected ')' after the expression.")
            return expression
        if token := self._match("["):
            return ListExpr(token, self._expression_list("]"))
        raise self._peek().error("Expected an expression.")


def parse(source: str) -> list[Stmt]:
    parser = _Parser(_Lexer(source).scan())
    try:
        return parser.program()
    except RecursionError:
        raise parser._peek().error("Syntax is nested too deeply.") from None
