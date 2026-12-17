# Copyright 2026 Nikolay Petrov
# SPDX-License-Identifier: Apache-2.0
#
# Licensed under the Apache License, Version 2.0 (the "License");
# you may not use this file except in compliance with the License.
# You may obtain a copy of the License at
#
#     http://www.apache.org/licenses/LICENSE-2.0
#
# Unless required by applicable law or agreed to in writing, software
# distributed under the License is distributed on an "AS IS" BASIS,
# WITHOUT WARRANTIES OR CONDITIONS OF ANY KIND, either express or implied.
# See the License for the specific language governing permissions and
# limitations under the License.

"""Root command-surface behavior tests (ADR-043, consolidated by ADR-054;
``scan`` retired by ADR-068 Phase 6, ``compat`` removed with ADR-012).

The pre-1.0 CLI reset required the public root surface to show *exactly*
``dump``, ``compare``, ``scan``, ``deps``, ``compat``, plus ``aggregate``
(the multi-target CI fan-in gate) added afterward. G30/G32 then grew three
more root groups (``build-output``, ``project-targets``, ``run-plan``) and a
``plan`` diagnostic command one artifact at a time — by the time all four
existed, the root surface had drifted back into mirroring an internal
pipeline (config -> build-output -> run-plan -> aggregate) instead of
user-facing operations, the exact failure mode ADR-043 reset the CLI to
avoid. ADR-054 consolidates those four into one ``project`` group
(``project validate``/``validate-build``/``plan``; plan Phase 7p then
folded ``validate-build`` and ``validate-use-cases`` into a single
``project validate INPUT`` dispatching on each document's own schema)
and folds the standalone
``plan --dump-manifest`` diagnostic into ``dump --dump-manifest --dry-run``;
``build-output baseline-libraries`` and ``run-plan to-aggregate-manifest``
are dropped from the public CLI entirely (the former stays a library
function, the latter is now `aggregate --run-plan`). ADR-068 Phase 6 then
removed ``scan`` itself outright — it duplicated ``compare``
(with/without a stored baseline) — with no alias and no deprecation period,
and the ABICC drop-in ``compat`` was removed the same way.

The public root surface is therefore *exactly* ``dump``, ``compare``,
``deps``, ``aggregate``, ``project`` — with no hidden
aliases, and no deprecated shims for the deleted commands (``appcompat``,
``plugin-check``, ``baseline``, ``collect``, ``merge``,
``recommend-collect-mode``, ``debian-symbols``, ``doctor``, ``config``,
``init``, ``surface-report``, ``pr-comment``, ``suggest-suppressions``,
``probe``, ``build-output``, ``project-targets``, ``run-plan``, ``plan``,
``scan``). This module pins that contract as an executable behavior test,
distinct from ``test_cli_surface_diff.py`` (which exercises the
CLI-surface-dump scripts used by the CI gate) and ``test_cli_contract.py``
(the Tier-2 chokepoint gate).
"""

from __future__ import annotations

import pathlib
import subprocess

import pytest
from click.testing import CliRunner

from abicheck import cli
from abicheck.cli import main
from abicheck.frontends.cli.runtime import RETIRED_ROOT_COMMANDS
from tests._abicheck_subprocess import abicheck_command

_PUBLIC_COMMANDS = frozenset(
    {
        "dump",
        "compare",
        "deps",
        "aggregate",
        "compare-clients",
        "project",
    }
)

_REMOVED_COMMANDS = (
    "scan",
    "appcompat",
    "plugin-check",
    "baseline",
    "collect",
    "merge",
    "recommend-collect-mode",
    "debian-symbols",
    "doctor",
    "config",
    "init",
    "surface-report",
    "pr-comment",
    "suggest-suppressions",
    "probe",
    "build-output",
    "project-targets",
    "run-plan",
    "plan",
)


def test_root_surface_is_exactly_the_public_commands() -> None:
    assert set(main.commands) == _PUBLIC_COMMANDS


def test_no_hidden_commands_remain() -> None:
    """No registered command is marked hidden — there are no old-name aliases
    quietly kept around for back-compat."""
    for name, cmd in main.commands.items():
        assert not cmd.hidden, f"{name!r} is hidden; ADR-043 forbids CLI aliases"


@pytest.mark.parametrize("removed", _REMOVED_COMMANDS)
def test_removed_command_is_a_usage_error(removed: str) -> None:
    """Every deleted command produces a plain Click 'No such command' usage
    error (exit 64), not a deprecation shim or a different failure mode."""
    result = CliRunner().invoke(main, [removed, "--help"])
    assert result.exit_code == 64, (
        f"`abicheck {removed}` exited {result.exit_code}, expected 64 (usage "
        f"error / No such command). Output: {result.output!r}"
    )
    assert "no such command" in result.output.lower()


@pytest.mark.parametrize("retired", sorted(RETIRED_ROOT_COMMANDS))
def test_a_retired_command_names_its_replacement(retired: str) -> None:
    """A retired command whose replacement is not obvious from its name
    (`scan`) exits 64 like every other removed command, but the error names
    `compare`."""
    result = CliRunner().invoke(main, [retired, "--help"])
    assert result.exit_code == 64, result.output
    assert "no such command" in result.output.lower()
    assert "`compare" in result.output
    assert retired not in main.commands


def test_compat_is_an_ordinary_unknown_command() -> None:
    """The ABICC `compat` drop-in is gone with no tombstone: it is a plain
    Click usage error (exit 64), like any word that was never a command.
    Kept out of `_REMOVED_COMMANDS` only because "compat" is a substring of
    ordinary help text ("compatibility"), which that list's strict help-text
    check cannot tolerate."""
    assert "compat" not in main.commands
    assert "compat" not in RETIRED_ROOT_COMMANDS
    result = CliRunner().invoke(main, ["compat", "check"])
    assert result.exit_code == 64
    assert "no such command" in result.output.lower()


def test_help_shows_exactly_the_public_commands() -> None:
    result = CliRunner().invoke(main, ["--help"])
    assert result.exit_code == 0
    for cmd in _PUBLIC_COMMANDS:
        assert cmd in result.output, f"{cmd!r} missing from `abicheck --help`"
    # "baseline" names dump's artifact here. Keep the strict retired-command
    # check everywhere else, including the command list itself.
    help_text = " ".join(result.output.split()).replace(
        "dump to save a baseline", "dump", 1
    )
    for removed in _REMOVED_COMMANDS:
        assert removed not in help_text, (
            f"deleted command {removed!r} still mentioned in `abicheck --help`"
        )


def test_help_groups_commands_by_role() -> None:
    """Root help groups the verbs into role panels (rich-click COMMAND_GROUPS):
    core-analysis verbs, `aggregate` under workflow composition, `project` under
    project integration — not one flat list. Falls back cleanly when rich-click is absent."""
    pytest.importorskip("rich_click")
    result = CliRunner().invoke(main, ["--help"])
    assert result.exit_code == 0
    # The panels render (grouping active) and aggregate is presented as workflow
    # composition, not a sixth core-analysis peer.
    assert "Core analysis" in result.output
    assert "Workflow composition" in result.output
    # Every public command is still reachable in the help regardless of panel.
    for cmd in _PUBLIC_COMMANDS:
        assert cmd in result.output


def test_python_dash_m_abicheck_shows_public_commands() -> None:
    """``python -m abicheck --help`` (the documented entry point) surfaces the
    same public commands as in-process ``main.commands`` introspection."""
    result = subprocess.run(
        abicheck_command("--help"),
        capture_output=True,
        text=True,
        encoding="utf-8",
        check=True,
    )
    for cmd in _PUBLIC_COMMANDS:
        assert cmd in result.stdout, f"{cmd!r} missing from `python -m abicheck --help`"


def test_deps_compare_rejects_old_flag_names(tmp_path) -> None:  # type: ignore[no-untyped-def]
    """``deps compare``'s pre-reset ``--baseline``/``--candidate`` spellings
    (renamed to ``--root old=PATH``/``--root new=PATH``) are gone, not kept as aliases."""
    old_root = tmp_path / "old-root"
    new_root = tmp_path / "new-root"
    old_root.mkdir()
    new_root.mkdir()
    for flag in ("--baseline", "--candidate"):
        result = CliRunner().invoke(
            main,
            [
                "deps",
                "compare",
                "usr/bin/myapp",
                flag,
                str(old_root),
                "--root",
                f"old={str(old_root)}",
                "--root",
                f"new={str(new_root)}",
            ],
        )
        assert result.exit_code == 64, f"{flag} was unexpectedly accepted"
        assert "no such option" in result.output.lower()


def test_python_dash_m_abicheck_cli_matches_python_dash_m_abicheck() -> None:
    """``python -m abicheck.cli --help`` (a common typo/alternative spelling)
    must show the identical command set as ``python -m abicheck --help`` —
    a past bug made the sibling-module commands silently vanish under this
    invocation path (see test_main_entrypoint.py)."""
    via_package = subprocess.run(
        abicheck_command("--help"),
        capture_output=True,
        text=True,
        encoding="utf-8",
        check=True,
    ).stdout
    via_module = subprocess.run(
        abicheck_command("--help"),
        capture_output=True,
        text=True,
        encoding="utf-8",
        check=True,
    ).stdout
    for cmd in _PUBLIC_COMMANDS:
        assert cmd in via_package
        assert cmd in via_module


def test_root_module_declares_all_and_stays_small() -> None:
    """ADR-061 Phase 4's acceptance for the root facade, as an executable check.

    Moved here when ``tests/test_cli_moved_surface.py`` was retired: that file
    existed to prove ~80 lazily-resolved compatibility aliases still resolved,
    and every caller now imports from the owner instead, so the aliases, the
    ``__getattr__`` resolving them and the module class guarding them are gone.
    This one assertion was the only behavioral claim in it and outlives them.

    Deliberately pinned here rather than by adding ``abicheck.cli`` to
    ``architecture/modules.yaml``'s ``facades`` list. That gate's ``facade``
    rule means something narrower than the ADR's prose does: it permits only
    imports, inert assignments and a ``TYPE_CHECKING`` block, so *any* module
    defining a Click root group fails it -- ``main`` is a ``FunctionDef``, and
    ``configure_rich_help()`` is an executable expression. Both are
    registration, not product logic, which is what the acceptance criterion
    actually asks about. Widening that gate to admit this file would weaken it
    for the pure re-export modules it was written for, so the budget is
    enforced here instead.
    """
    source = pathlib.Path(cli.__file__).read_text(encoding="utf-8")
    assert cli.__all__ == ["main"]
    assert len(source.splitlines()) < 150
