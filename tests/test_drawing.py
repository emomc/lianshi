import sys
import unittest
from unittest.mock import patch

from lianshi.drawing import Drawing
from lianshi.errors import LanguageError
from lianshi.runtime import run


class DrawingTests(unittest.TestCase):
    def test_builds_scene_without_tk_and_keeps_circle_order(self):
        with patch.dict(sys.modules, {"tkinter": None}):
            drawing = Drawing()
            self.assertIsNone(drawing.size)
            self.assertEqual(drawing.circles, [])
            run("canvas(160, 120); circle(40, 50, 10); circle(80, 60, 25);", drawing=drawing)

        self.assertEqual(drawing.size, (160, 120))
        self.assertEqual(drawing.circles, [(40, 50, 10), (80, 60, 25)])

    def test_canvas_requires_two_positive_integer_dimensions(self):
        for arguments in ("160", "160, 120, 1", "0, 120", "160, -1", "true, 120", '160, "120"'):
            with self.subTest(arguments=arguments):
                drawing = Drawing()
                with self.assertRaises(LanguageError):
                    run(f"canvas({arguments});", drawing=drawing)
                self.assertIsNone(drawing.size)

    def test_circle_requires_three_integers_and_a_positive_radius(self):
        for arguments in ("40, 50", "40, 50, 10, 1", "true, 50, 10", '40, "50", 10',
                          "40, 50, false", "40, 50, 0", "40, 50, -1"):
            with self.subTest(arguments=arguments):
                drawing = Drawing()
                with self.assertRaises(LanguageError):
                    run(f"canvas(160, 120); circle({arguments});", drawing=drawing)
                self.assertEqual(drawing.circles, [])

    def test_circle_requires_canvas_first(self):
        drawing = Drawing()
        with self.assertRaises(LanguageError):
            run("circle(40, 50, 10); canvas(160, 120);", drawing=drawing)
        self.assertIsNone(drawing.size)
        self.assertEqual(drawing.circles, [])

    def test_canvas_can_be_created_only_once(self):
        drawing = Drawing()
        with self.assertRaises(LanguageError):
            run("canvas(160, 120); circle(40, 50, 10); canvas(320, 240);", drawing=drawing)
        self.assertEqual(drawing.size, (160, 120))
        self.assertEqual(drawing.circles, [(40, 50, 10)])

    def test_drawing_requires_a_scene_to_be_passed(self):
        with self.assertRaises(LanguageError):
            run("canvas(160, 120);")

    def test_formula_cannot_create_canvas(self):
        drawing = Drawing()
        with self.assertRaises(LanguageError):
            run("derive result = canvas(160, 120); result;", drawing=drawing)
        self.assertIsNone(drawing.size)

    def test_formula_cannot_draw_through_a_function_alias(self):
        drawing = Drawing()
        with self.assertRaises(LanguageError):
            run("""
                canvas(160, 120);
                let draw = circle;
                fn render() { return draw(40, 50, 10); }
                derive result = render();
                result;
            """, drawing=drawing)
        self.assertEqual(drawing.size, (160, 120))
        self.assertEqual(drawing.circles, [])


if __name__ == "__main__":
    unittest.main()
