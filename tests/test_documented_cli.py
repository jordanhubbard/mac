from pathlib import Path

import pytest

from mac.cli import build_parser
from mac.documented_cli import check, commands, signature_error


@pytest.fixture(scope="module")
def parser():
    return build_parser()


@pytest.mark.parametrize(
    "command,problem",
    [
        ('mac --db "$DSN" fleet doctor', "moved to mac admin fleet"),
        (
            "mac admin notifier configure --name alerts --channel-type slack",
            "unknown option --name",
        ),
        ("mac platform-binding create", "unknown command platform-binding"),
        ("mac admin observability events", "unknown command events"),
    ],
)
def test_stale_real_documentation_examples_fail_against_parser(parser, command, problem):
    assert problem in signature_error(command, parser)


@pytest.mark.parametrize(
    "command",
    [
        "mac --profile production admin diagnostics",
        'mac admin notifier configure alerts slack --event-types task.failed --target \'{"agent_id":"agent_test"}\'',
        "mac admin binding register tenant_1 instance_1 telegram -1001234567890 --display-name ops",
        "mac admin client enroll|renew|revoke|list",
        "mac agent hold/resume",
    ],
)
def test_current_signatures_and_explicit_prose_shorthands(parser, command):
    assert signature_error(command, parser) is None


def test_extracts_inline_and_continued_shell_without_running_them():
    text = '`mac login status`\n```bash\nmac --profile test \\\n admin diagnostics\n```\n```json\n"mac bogus"\n```\n'
    found = list(commands(text))
    assert [(line, " ".join(command.split())) for line, command in found] == [
        (1, "mac login status"),
        (3, "mac --profile test admin diagnostics"),
    ]


def test_current_documentation_uses_live_paths_and_option_names(parser):
    root = Path(__file__).resolve().parents[1]
    assert check(root, parser) == []


@pytest.mark.parametrize(
    "prefix", ["uv run mac", '"$HOME/.mac/venv/bin/mac"', "MAC_LOG_LEVEL=debug mac"]
)
def test_shell_wrappers_and_quoted_binary_paths_are_checked(parser, prefix):
    found = list(commands("```bash\n" + prefix + ' --db "$DSN" fleet doctor\n```\n'))
    assert len(found) == 1
    assert "moved to mac admin fleet" in signature_error(found[0][1], parser)


@pytest.mark.parametrize(
    "command",
    [
        "grep MAC_API_TOKEN ~/.mac/.env",
        'printf "%s" "$MAC_API_TOKEN"',
        "printenv MAC_API_TOKEN__FLEET",
    ],
)
def test_demo_commands_do_not_expose_credentials(command):
    from mac.documented_cli import credential_output_errors

    assert list(credential_output_errors("```bash\n" + command + "\n```"))


def test_presence_checks_and_ordinary_reference_text_are_allowed():
    from mac.documented_cli import credential_output_errors

    assert not list(credential_output_errors("```sh\ngrep -q MAC_API_TOKEN ~/.mac/.env\n```"))
    assert not list(credential_output_errors("The MAC_API_TOKEN variable authenticates requests."))
