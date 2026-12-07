from dataclasses import dataclass, field
from fractions import Fraction


_MARGIN = 24
_BORDER = 1
_WINDOW_INSET = 2 * (_MARGIN + _BORDER)
_SURROUND = "#151D28"
_EDGE = "#465467"
_PAPER = "#F3F6FA"
_INK = "#3158AE"


class DrawingError(RuntimeError):
    """The drawing could not be presented in a desktop window."""


@dataclass
class Drawing:
    size: tuple[int, int] | None = field(default=None, init=False)
    circles: list[tuple[int, int, int]] = field(default_factory=list, init=False)

    def canvas(self, width: int, height: int) -> None:
        if self.size is not None:
            raise ValueError("A canvas has already been defined.")
        if type(width) is not int or type(height) is not int or width <= 0 or height <= 0:
            raise ValueError("Canvas width and height must be positive integers.")
        self.size = width, height

    def circle(self, x: int, y: int, radius: int) -> None:
        if self.size is None:
            raise ValueError("Define a canvas before drawing a circle.")
        if type(x) is not int or type(y) is not int or type(radius) is not int:
            raise ValueError("Circle coordinates and radius must be integers.")
        if radius <= 0:
            raise ValueError("Circle radius must be positive.")
        self.circles.append((x, y, radius))

    def show(self) -> None:
        if self.size is None:
            return
        width, height = self.size

        try:
            import tkinter as tk
        except ImportError as error:
            raise DrawingError("Tkinter is unavailable. Install Python with Tcl/Tk support to show the canvas.") from error

        try:
            window = tk.Tk()
        except tk.TclError as error:
            raise DrawingError("Unable to open a drawing window. Run Lianshi in a desktop session with working Tcl/Tk.") from error

        try:
            window.title("联式画布")
            window.configure(background=_SURROUND)
            screen_width = window.winfo_screenwidth()
            screen_height = window.winfo_screenheight()
            scale = min(1, _fit(width, height, screen_width * 4 // 5 - _WINDOW_INSET,
                                screen_height * 4 // 5 - _WINDOW_INSET))
            window_width = max(160, round(width * scale) + _WINDOW_INSET)
            window_height = max(120, round(height * scale) + _WINDOW_INSET)
            left = max(0, (screen_width - window_width) // 2)
            top = max(0, (screen_height - window_height) // 2)
            window.geometry(f"{window_width}x{window_height}+{left}+{top}")
            window.minsize(160, 120)

            viewport = tk.Frame(window, background=_SURROUND, borderwidth=0)
            viewport.pack(fill="both", expand=True, padx=_MARGIN, pady=_MARGIN)
            edge = tk.Frame(viewport, background=_EDGE, borderwidth=0)
            scene = tk.Canvas(edge, background=_PAPER, borderwidth=0, highlightthickness=0)
            scene.pack(fill="both", expand=True, padx=_BORDER, pady=_BORDER)

            ovals = [(scene.create_oval(0, 0, 0, 0, fill=_INK, outline=""), x, y, radius)
                     for x, y, radius in self.circles
                     if x + radius > 0 and y + radius > 0 and x - radius < width and y - radius < height]

            def resize(event):
                scale = _fit(width, height, event.width - 2 * _BORDER, event.height - 2 * _BORDER)
                edge.place(relx=0.5, rely=0.5, anchor="center",
                           width=max(1, round(width * scale)) + 2 * _BORDER,
                           height=max(1, round(height * scale)) + 2 * _BORDER)
                for oval, x, y, radius in ovals:
                    scene.coords(oval, float((x - radius) * scale), float((y - radius) * scale),
                                 float((x + radius) * scale), float((y + radius) * scale))

            viewport.bind("<Configure>", resize)
            window.protocol("WM_DELETE_WINDOW", window.quit)
            window.mainloop()
        except tk.TclError as error:
            raise DrawingError(f"Unable to show the canvas ({error}).") from error
        finally:
            try:
                window.destroy()
            except tk.TclError:
                pass


def _fit(width: int, height: int, available_width: int, available_height: int) -> Fraction:
    return min(Fraction(max(1, available_width), width), Fraction(max(1, available_height), height))
