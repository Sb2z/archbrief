"""Command line: ``archbrief [PATH] [-o FILE] [--max-lines N] [--json] [--check]``."""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

from archbrief import __version__
from archbrief.overview import build_overview
from archbrief.render import DEFAULT_MAX_LINES, DEFAULT_OUTPUT, render_json, render_markdown

__all__ = ["main"]


def _parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(
        prog="archbrief",
        description="Write an architecture overview of a Python repository for AI coding agents "
        "(static analysis only: the code is never executed or imported).",
    )
    p.add_argument("path", nargs="?", default=".", help="repository to analyse (default: current folder)")
    p.add_argument("-o", "--output", help=f"write to this file instead of stdout (e.g. {DEFAULT_OUTPUT})")
    p.add_argument(
        "--max-lines",
        type=int,
        default=DEFAULT_MAX_LINES,
        help=f"line budget of the Markdown output (default {DEFAULT_MAX_LINES}, minimum 60)",
    )
    p.add_argument("--json", action="store_true", help="print the full analysis as JSON instead of Markdown")
    p.add_argument(
        "--check",
        action="store_true",
        help="do not write: exit 1 if the output file is missing or out of date (for CI)",
    )
    p.add_argument("--version", action="version", version=f"archbrief {__version__}")
    return p


def main(argv: list[str] | None = None) -> int:
    args = _parser().parse_args(argv)
    root = Path(args.path)
    if not root.is_dir():
        print(f"archbrief: not a directory: {root}", file=sys.stderr)
        return 2
    overview = build_overview(root)
    if args.json:
        text = render_json(overview)
    else:
        name = Path(args.output).name if args.output else DEFAULT_OUTPUT
        text = render_markdown(overview, max_lines=args.max_lines, output_name=name)
    if not args.output:
        if args.check:
            print("archbrief: --check needs -o FILE", file=sys.stderr)
            return 2
        sys.stdout.write(text)
        return 0
    out = Path(args.output)
    current = out.read_text(encoding="utf-8") if out.is_file() else None
    if args.check:
        if current != text:
            print(
                f"archbrief: {out} is out of date; run: archbrief {args.path} -o {args.output}",
                file=sys.stderr,
            )
            return 1
        return 0
    if current != text:
        out.write_text(text, encoding="utf-8", newline="\n")
        print(f"archbrief: wrote {out} ({text.count(chr(10))} lines)", file=sys.stderr)
    else:
        print(f"archbrief: {out} is up to date", file=sys.stderr)
    return 0
