import argparse
import sys
from pathlib import Path

from .drawing import Drawing, DrawingError
from .errors import LanguageError
from .native import BuildError, build
from .runtime import run
from .syntax import parse


def main() -> int:
    cli = argparse.ArgumentParser(prog="lianshi", description="Run or build a Lianshi program.")
    mode = cli.add_mutually_exclusive_group()
    mode.add_argument("--check", action="store_true", help="check source syntax without running it")
    mode.add_argument("--build", action="store_true", help="compile a native Windows executable")
    cli.add_argument("-o", "--output", type=Path, help="output executable path for --build")
    cli.add_argument("file", type=Path, help="UTF-8 Lianshi source file")
    args = cli.parse_args()
    if args.output is not None and not args.build:
        cli.error("--output requires --build")

    try:
        source = args.file.read_text(encoding="utf-8-sig")
        if args.check:
            parse(source)
        elif args.build:
            output = args.output or args.file.with_suffix(".exe")
            if output.resolve() == args.file.resolve():
                cli.error("the output executable must have a different path from the source")
            build(source, output)
        else:
            drawing = Drawing()
            run(source, drawing=drawing)
            drawing.show()
    except LanguageError as error:
        print(f"{args.file}:{error.line}:{error.column}: {error}", file=sys.stderr)
        return 1
    except (BuildError, DrawingError) as error:
        print(f"{args.file}: {error}", file=sys.stderr)
        return 1
    except UnicodeDecodeError:
        print(f"{args.file}: source must be UTF-8", file=sys.stderr)
        return 1
    except OSError as error:
        print(f"{args.file}: {error.strerror or error}", file=sys.stderr)
        return 1

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
