"""Check documented CLI command paths and option names against argparse."""

from __future__ import annotations

import argparse
import re
import shlex
from pathlib import Path

from mac.cli_surface import moved_to_admin


def commands(text: str):
    for match in re.finditer(r"(?<!`)`(mac\s+[^`]+)`(?!`)", text):
        yield text[: match.start()].count("\n") + 1, match[1].replace("\n", " ")
    fence = None
    pending = ""
    start = 0
    for number, line in enumerate(text.splitlines(), 1):
        if line.lstrip().startswith("```"):
            fence = None if fence is not None else line.lstrip()[3:].strip()
            continue
        if fence not in {"bash", "sh", "shell", "console"}:
            continue
        if not pending:
            if line.lstrip().startswith("#"):
                continue
            match = re.search(
                r"""^\s*(?:\$\s+)?(?:[A-Z_][A-Z0-9_]*=\S+\s+)*(?:(?:uv run|exec|command|sudo(?: -n)?)\s+)?(?P<binary>mac|["'][^"'\n]+/mac["']|[\w~./${}-]+/mac)(?=\s)""",
                line,
            )
            if match is None:
                continue
            start = number
            pending = line[match.start("binary") :].strip()
        else:
            pending += " " + line.strip()
        if pending.endswith("\\"):
            pending = pending[:-1]
            continue
        yield start, pending
        pending = ""


def credential_output_errors(text: str):
    fence = None
    for number, line in enumerate(text.splitlines(), 1):
        if line.lstrip().startswith("```"):
            fence = None if fence is not None else line.lstrip()[3:].strip()
            continue
        if fence not in {"bash", "sh", "shell", "console"}:
            continue
        try:
            tokens = shlex.split(line, comments=True)
        except ValueError:
            continue
        if not tokens:
            continue
        if tokens[0] == "$":
            tokens = tokens[1:]
        if not tokens:
            continue
        command = Path(tokens[0]).name
        if command in {"grep", "rg"}:
            quiet = {"-q", "--quiet", "-l", "--files-with-matches", "-c", "--count"}
            if quiet.intersection(tokens):
                continue
            if any(re.search(r"MAC_\w*(?:TOKEN|SECRET|PASSWORD)", t) for t in tokens) and any(
                Path(t).name in {".env", "mac.env"} for t in tokens
            ):
                yield number, "example prints credential values from an environment file"
        elif command in {"echo", "printf", "printenv"} and re.search(
            r"MAC_\w*(?:TOKEN|SECRET|PASSWORD)", " ".join(tokens[1:])
        ):
            yield number, "example prints a credential environment variable"


def signature_error(command: str, parser: argparse.ArgumentParser) -> str | None:
    try:
        tokens = shlex.split(command, comments=True)[1:]
    except ValueError:
        return "unparseable shell example"
    node = parser
    options = dict(parser._option_string_actions)
    position = 0
    root = True
    while position < len(tokens):
        token = tokens[position]
        position += 1
        if token in {"|", "||", "&&", ";", ">", ">>", "<", "help", "--help", "..."}:
            break
        if token.startswith("-") and token != "-" and not re.fullmatch(r"-\d+(?:\.\d+)?", token):
            name, equals, _ = token.partition("=")
            action = options.get(name)
            if action is None:
                return "unknown option " + name
            if equals or action.nargs == 0:
                continue
            if action.nargs in (None, 1):
                position += 1
            elif isinstance(action.nargs, int):
                position += action.nargs
            elif action.nargs == "?":
                position += int(position < len(tokens) and not tokens[position].startswith("-"))
            else:
                while position < len(tokens) and not tokens[position].startswith("-"):
                    position += 1
            continue
        sub = next((a for a in node._actions if isinstance(a, argparse._SubParsersAction)), None)
        if sub is None:
            continue  # Positional values are data, not additional command names.
        if token.startswith(("<", "$", "[")) or "|" in token or "/" in token:
            break
        if root and moved_to_admin(token):
            return "command moved to mac admin " + token
        if token not in sub.choices:
            return "unknown command " + token
        node = sub.choices[token]
        options.update(node._option_string_actions)
        root = False
    return None


def active_documents(root: Path):
    paths = [
        root / name
        for name in (
            "README.md",
            "CONTRIBUTING.md",
            "QUICKDEMO.md",
            "desktop/README.md",
            "ide/README.md",
        )
    ]
    excluded = {"archive", "adr", "investigations", "releases", "presentations", "reference"}
    paths.extend(
        path
        for path in (root / "docs").rglob("*.md")
        if not excluded.intersection(path.relative_to(root / "docs").parts)
        and "design" not in path.stem
        and path.name != "roadmap.md"
    )
    return sorted(path for path in paths if path.is_file())


def check(root: Path, parser: argparse.ArgumentParser) -> list[str]:
    errors = []
    for path in active_documents(root):
        text = path.read_text()
        for line, error in credential_output_errors(text):
            errors.append(f"{path.relative_to(root)}:{line}: {error}")
        for line, command in commands(text):
            if error := signature_error(command, parser):
                errors.append(f"{path.relative_to(root)}:{line}: {error}")
    return sorted(set(errors))
