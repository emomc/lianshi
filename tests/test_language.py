import unittest
from textwrap import dedent

from lianshi.errors import LanguageError
from lianshi.runtime import run


class LanguageTests(unittest.TestCase):
    def evaluate(self, source):
        output = []
        run(dedent(source), output.append)
        return output

    def test_functions_control_flow_and_collection_values(self):
        output = self.evaluate("""
            fn sum(values) {
                var total = 0;
                var index = 0;
                while index < len(values) {
                    total = total + values[index];
                    index = index + 1;
                }
                return total;
            }
            let total = sum([2, 3 * 4, 5]);
            if total == 19 {
                print("sum is correct");
            } else {
                print("wrong sum");
            }
            print(len("hello"));
            print(nil);
        """)
        self.assertEqual(output, ["sum is correct", "5", "nil"])

    def test_functions_use_their_defining_scope(self):
        output = self.evaluate("""
            let value = "definition";
            fn read() { return value; }
            fn call(value) { return read(); }
            print(call("caller"));
        """)
        self.assertEqual(output, ["definition"])

    def test_derived_names_recompute_chains_while_let_keeps_its_value(self):
        output = self.evaluate("""
            var count = 3;
            derive subtotal = count * 4;
            derive total = subtotal + 2;
            let initial = total;
            print(total);
            count = 5;
            print(subtotal);
            print(total);
            print(initial);
        """)
        self.assertEqual(output, ["14", "20", "22", "14"])

    def test_formula_reads_the_binding_from_its_defining_scope(self):
        output = self.evaluate("""
            var input = 3;
            derive doubled = input * 2;
            fn show(input) { print(doubled); }
            show(99);
            input = 5;
            show(99);
        """)
        self.assertEqual(output, ["6", "10"])

    def test_formula_can_call_a_function_and_the_length_builtin(self):
        output = self.evaluate("""
            fn doubled(number) { return number * 2; }
            var items = ["a", "b"];
            derive size = doubled(len(items));
            print(size);
            items = ["a", "b", "c"];
            print(size);
        """)
        self.assertEqual(output, ["4", "6"])

    def test_unused_formula_does_not_evaluate(self):
        output = self.evaluate("""
            derive unused = 1 / 0;
            print("still running");
        """)
        self.assertEqual(output, ["still running"])

    def test_formula_errors_surface_when_read(self):
        with self.assertRaises(LanguageError):
            self.evaluate("derive invalid = 1 / 0; print(invalid);")

    def test_formula_rejects_same_scope_redeclarations_and_reassignment(self):
        for source in (
            "derive value = 1; value = 2;",
            "derive value = 1; let value = 2;",
            "var value = 1; derive value = 2;",
            "derive value = 1; derive value = 2;",
        ):
            with self.subTest(source=source), self.assertRaises(LanguageError):
                self.evaluate(source)

    def test_formula_rejects_assignments_in_called_functions(self):
        for body in ("outer = 2; return outer;", "var local = 1; local = 2; return local;"):
            with self.subTest(body=body), self.assertRaises(LanguageError):
                self.evaluate(f"""
                    var outer = 1;
                    fn update() {{ {body} }}
                    derive value = update();
                    print(value);
                """)

    def test_formula_rejects_print_even_when_called_through_an_alias(self):
        output = []
        source = dedent("""
            let output = print;
            fn emit() {
                output("forbidden");
                return 1;
            }
            print("before");
            derive value = emit();
            print(value);
        """)
        with self.assertRaises(LanguageError):
            run(source, output.append)
        self.assertEqual(output, ["before"])

    def test_reading_a_self_referential_formula_raises_language_error(self):
        with self.assertRaisesRegex(LanguageError, "circular dependency"):
            self.evaluate("derive value = value + 1; print(value);")

    def test_short_circuit_can_skip_a_self_reference(self):
        self.assertEqual(self.evaluate("derive ready = true || ready; print(ready);"), ["true"])

    def test_logical_operators_short_circuit(self):
        output = self.evaluate("""
            fn right() {
                print("unexpected call");
                return true;
            }
            print(false && right());
            print(true || right());
        """)
        self.assertEqual(output, ["false", "true"])

    def test_invalid_operations_raise_language_errors(self):
        for source in (
            "let value = 1; value = 2;",
            "if 1 { print(1); }",
            "while 0 { print(1); }",
            "print(true && 1);",
        ):
            with self.subTest(source=source), self.assertRaises(LanguageError):
                self.evaluate(source)

    def test_syntax_error_reports_source_position(self):
        with self.assertRaises(LanguageError) as raised:
            self.evaluate("let value = 1;\n  derive broken 2;")
        self.assertEqual((raised.exception.line, raised.exception.column), (2, 17))

    def test_evaluation_depth_reports_a_language_error(self):
        expression = " + ".join(["1"] * 1500)
        with self.assertRaises(LanguageError):
            self.evaluate(f"print({expression});")


if __name__ == "__main__":
    unittest.main()
