#!/usr/bin/env python3
"""Emit the executable CLI argument contract; no hand-maintained command tables."""

import argparse
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
from mac.cli import build_parser


def schema(parser, path=()):
    arguments = []
    children = []
    for action in parser._actions:
        if isinstance(action, argparse._SubParsersAction):
            for name, child in sorted(action.choices.items()):
                children.extend(schema(child, path + (name,)))
        else:
            arguments.append(
                {
                    "name": action.dest,
                    "flags": list(action.option_strings),
                    "required": action.required,
                    "nargs": action.nargs,
                    "choices": list(action.choices) if action.choices is not None else None,
                }
            )
    return [{"path": list(path), "arguments": arguments}, *children]


if __name__ == "__main__":
    print(
        json.dumps(
            {"schema": "mac.cli.arguments.v1", "commands": schema(build_parser())}, sort_keys=True
        )
    )
