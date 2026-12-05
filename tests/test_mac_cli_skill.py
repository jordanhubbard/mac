"""CLI behavior comes from executable parser contracts, not copied skill examples."""

import sys
import pytest


def _command_tree() -> set[tuple[str, ...]]:
    """Every valid command path in the real parser."""
    sys.argv = ["mac"]
    from mac import cli as C

    parser = C.build_parser()
    found: set[tuple[str, ...]] = set()

    def walk(node, prefix: tuple[str, ...]) -> None:
        for action in node._actions:
            mapping = getattr(action, "_name_parser_map", None)
            if not mapping:
                continue
            for name, sub in mapping.items():
                path = prefix + (name,)
                found.add(path)
                walk(sub, path)

    walk(parser, ())
    return found


@pytest.fixture(scope="module")
def tree():
    return _command_tree()


def test_the_traps_it_documents_are_real(tree):
    """Pin public command placement and lifecycle verbs."""
    # A paused project is activated, not resumed.
    assert ("project", "activate") in tree
    assert ("project", "resume") not in tree
    # Agents use the opposite pair.
    assert ("agent", "hold") in tree and ("agent", "resume") in tree
    # The first-class objects stayed at the top level.
    for obj in ("project", "task", "agent"):
        assert (obj,) in tree
    # And the rest really did move under admin.
    for moved in ("dispatch", "human", "memory", "machine", "fleet"):
        assert ("admin", moved) in tree, "admin %s should exist" % moved
        assert (moved,) not in tree, "%s should have moved under admin" % moved
    # ADR 0023: the installer is admin plugin, not agent install.
    assert ("admin", "plugin", "install") in tree
    assert ("agent", "install") not in tree


def test_agent_update_still_cannot_set_status():
    """Status updates remain heartbeat operations."""
    sys.argv = ["mac"]
    from mac import cli as C

    parser = C.build_parser()

    def find(node, path):
        for action in node._actions:
            mapping = getattr(action, "_name_parser_map", None)
            if not mapping:
                continue
            if path[0] in mapping:
                sub = mapping[path[0]]
                return find(sub, path[1:]) if path[1:] else sub
        return None

    update = find(parser, ("agent", "update"))
    assert update is not None
    flags = {opt for action in update._actions for opt in action.option_strings}
    assert "--status" not in flags
