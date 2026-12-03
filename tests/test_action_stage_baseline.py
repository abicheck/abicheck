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

"""Behavioral tests for ``actions/stage-baseline/run.sh`` -- the packaging
adapter factored out of ``publish-baseline.yml``'s own "Package
baseline-set" step so an external caller (not just this repository's
release-contract flow) can reuse the identical archive-suffix-dispatch
logic instead of hand-rolling it.

``publish-baseline.yml`` itself now calls this Action (see
``tests/test_publish_baseline_workflows.py``'s
``TestPublishBaselinePackageStepUsesStageBaselineAction``) -- these tests
cover the standalone script directly, the same "parse/run the real file"
discipline ``test_action_resolve_baseline.py`` uses for its sibling.
"""

from __future__ import annotations

import hashlib
import os
import re
import shlex
import subprocess
import sys
import tarfile
from pathlib import Path

import pytest
from _workflow_exec import bash_executable, require_bash

ACTION_DIR = Path(__file__).resolve().parents[1] / "actions" / "stage-baseline"
RUN_SH = ACTION_DIR / "run.sh"


def _tar_zstd_available() -> bool:
    """Probe whether the real ``tar --zstd`` this script shells out to
    actually works on this platform/runner -- not every ``tar`` build links
    zstd support (this is a real, not hypothetical, cross-platform gap;
    see ``test_action_run_sh_baseline_set_fallback.py``'s own zstd/
    zstandard fallback handling for the analogous concern on the consuming
    side). Skip rather than fail when it's unavailable -- this repo's own
    production ``publish-baseline.yml`` step has the identical
    dependency, unguarded, so a skip here does not hide a real gap this
    test suite could otherwise catch.
    """
    import tempfile

    with tempfile.TemporaryDirectory() as td:
        src = Path(td) / "f.txt"
        src.write_text("x", encoding="utf-8")
        try:
            result = subprocess.run(
                [
                    "tar",
                    "--zstd",
                    "-cf",
                    str(Path(td) / "f.tar.zst"),
                    "-C",
                    td,
                    "f.txt",
                ],
                capture_output=True,
                check=False,
            )
        except OSError:
            # `tar` itself is absent (not just missing zstd support) --
            # without this, module collection would raise here and abort
            # the whole file instead of skipping the individual tests that
            # actually need it (Codex review).
            return False
        return result.returncode == 0


_TAR_ZSTD_AVAILABLE = _tar_zstd_available()


def _parse_kv_file(path: Path) -> dict[str, str]:
    out: dict[str, str] = {}
    for line in path.read_text(encoding="utf-8").splitlines():
        if "=" in line:
            k, v = line.split("=", 1)
            out[k] = v
    return out


def _run_action(
    env_extra: dict[str, str], cwd: Path
) -> tuple[subprocess.CompletedProcess[str], dict[str, str]]:
    require_bash()
    github_output = cwd / "github_output"
    github_output.write_text("")
    base_env = {
        k: v
        for k, v in os.environ.items()
        if k not in ("BASELINE_PATH", "ASSET_NAME_TEMPLATE", "PROFILE")
    }
    env = {**base_env, "GITHUB_OUTPUT": str(github_output), **env_extra}
    result = subprocess.run(
        [bash_executable(), str(RUN_SH)],
        capture_output=True,
        text=True,
        env=env,
        cwd=cwd,
        check=False,
    )
    outputs = _parse_kv_file(github_output)
    return result, outputs


def _make_baseline_dir(root: Path) -> Path:
    baseline_dir = root / "baseline-set"
    baseline_dir.mkdir()
    (baseline_dir / "manifest.json").write_text('{"profile": "p"}', encoding="utf-8")
    (baseline_dir / "libfoo.abicheck.json").write_text("{}", encoding="utf-8")
    return baseline_dir


@pytest.mark.skipif(
    not (ACTION_DIR / "action.yml").is_file(), reason="stage-baseline Action not found"
)
class TestStageBaseline:
    @pytest.mark.skipif(
        not _TAR_ZSTD_AVAILABLE, reason="this platform's tar has no zstd support"
    )
    def test_default_template_produces_a_tar_zst(self, tmp_path: Path) -> None:
        baseline_dir = _make_baseline_dir(tmp_path)
        result, outputs = _run_action(
            {"BASELINE_PATH": str(baseline_dir), "PROFILE": "linux-x86_64"},
            tmp_path,
        )
        assert result.returncode == 0, result.stdout + result.stderr
        assert outputs["asset-name"] == "abicheck-baseline-linux-x86_64.tar.zst"
        assert (tmp_path / outputs["asset-name"]).is_file()

    @pytest.mark.parametrize(
        ("template", "expected_name", "open_mode"),
        [
            ("out-{profile}.tar.gz", "out-p1.tar.gz", "r:gz"),
            ("out-{profile}.tgz", "out-p1.tgz", "r:gz"),
            ("out-{profile}.tar", "out-p1.tar", "r:"),
        ],
    )
    def test_each_recognized_suffix_produces_a_real_extractable_archive(
        self, tmp_path: Path, template: str, expected_name: str, open_mode: str
    ) -> None:
        baseline_dir = _make_baseline_dir(tmp_path)
        result, outputs = _run_action(
            {
                "BASELINE_PATH": str(baseline_dir),
                "ASSET_NAME_TEMPLATE": template,
                "PROFILE": "p1",
            },
            tmp_path,
        )
        assert result.returncode == 0, result.stdout + result.stderr
        assert outputs["asset-name"] == expected_name
        archive_path = tmp_path / expected_name
        assert archive_path.is_file()
        with tarfile.open(archive_path, open_mode) as tf:
            names = {Path(m.name).name for m in tf.getmembers()}
        assert "manifest.json" in names
        assert "libfoo.abicheck.json" in names

    def test_unrecognized_suffix_is_a_hard_error(self, tmp_path: Path) -> None:
        baseline_dir = _make_baseline_dir(tmp_path)
        result, _ = _run_action(
            {
                "BASELINE_PATH": str(baseline_dir),
                "ASSET_NAME_TEMPLATE": "out-{profile}.zip",
                "PROFILE": "p1",
            },
            tmp_path,
        )
        assert result.returncode == 1
        assert "no recognized archive extension" in (result.stdout + result.stderr)

    @pytest.mark.skipif(
        not _TAR_ZSTD_AVAILABLE, reason="this platform's tar has no zstd support"
    )
    def test_default_template_brace_is_not_mangled(self, tmp_path: Path) -> None:
        # Regression for the ${VAR:-default} brace-parsing bug found
        # elsewhere in this same review round (action/run.sh's
        # _try_baseline_set_fallback): the default must be computed
        # separately, not embedded in a ${ASSET_NAME_TEMPLATE:-...}
        # expansion, or a literal '}' inside "{profile}" silently mangles
        # the result to "abicheck-baseline-{profile.tar.zst}".
        baseline_dir = _make_baseline_dir(tmp_path)
        result, outputs = _run_action(
            {"BASELINE_PATH": str(baseline_dir), "PROFILE": "linux"},
            tmp_path,
        )
        assert result.returncode == 0, result.stdout + result.stderr
        assert "{profile" not in outputs["asset-name"]
        assert outputs["asset-name"] == "abicheck-baseline-linux.tar.zst"

    def test_ampersand_in_profile_is_substituted_literally(
        self, tmp_path: Path
    ) -> None:
        # Regression (Codex review, P2): Bash 5.2's default
        # `patsub_replacement` shopt gives '&' in a
        # ${var//pattern/REPLACEMENT}'s replacement TEXT the special
        # "insert the matched pattern text" meaning (like sed's `&`
        # backreference) -- a profile containing a literal '&' (e.g.
        # "linux&asan") previously expanded to
        # "abicheck-baseline-linux{profile}asan.tar" instead of the
        # literal string, and resolved DIFFERENTLY on Bash 3.2 (macOS
        # stock, no such interpretation), so the same template/profile
        # pair could resolve to two different asset names purely
        # depending on which runner published vs. consumed it.
        baseline_dir = _make_baseline_dir(tmp_path)
        result, outputs = _run_action(
            {
                "BASELINE_PATH": str(baseline_dir),
                "ASSET_NAME_TEMPLATE": "out-{profile}.tar",
                "PROFILE": "linux&asan",
            },
            tmp_path,
        )
        assert result.returncode == 0, result.stdout + result.stderr
        assert outputs["asset-name"] == "out-linux&asan.tar"
        assert "{profile}" not in outputs["asset-name"]

    def test_generation_placeholder_is_substituted(self, tmp_path: Path) -> None:
        # A caller publishing a new scanner-compatibility generation as its
        # own, separately-named archive (docs/use/baseline-management.md
        # #scanner-upgrades-and-baseline-generations) opts in by including
        # "{generation}" in asset-name-template.
        baseline_dir = _make_baseline_dir(tmp_path)
        result, outputs = _run_action(
            {
                "BASELINE_PATH": str(baseline_dir),
                "ASSET_NAME_TEMPLATE": "abicheck-baseline-g{generation}-{profile}.tar",
                "PROFILE": "linux-x86_64",
                "GENERATION": "3",
            },
            tmp_path,
        )
        assert result.returncode == 0, result.stdout + result.stderr
        assert outputs["asset-name"] == "abicheck-baseline-g3-linux-x86_64.tar"
        assert "{generation}" not in outputs["asset-name"]

    def test_generation_placeholder_left_unsubstituted_when_no_generation_given(
        self, tmp_path: Path
    ) -> None:
        # A template referencing "{generation}" without the generation
        # input set is a caller error (asset name would literally contain
        # "{generation}") -- not this Action's concern to validate, since
        # the default template never references it and is a no-op for a
        # caller not opting into generation-scoped asset names.
        baseline_dir = _make_baseline_dir(tmp_path)
        result, outputs = _run_action(
            {"BASELINE_PATH": str(baseline_dir), "PROFILE": "linux-x86_64"},
            tmp_path,
        )
        assert result.returncode == 0, result.stdout + result.stderr
        assert "{generation}" not in outputs["asset-name"]
        assert outputs["asset-name"] == "abicheck-baseline-linux-x86_64.tar.zst"

    @pytest.mark.skipif(
        os.name == "nt", reason="PATH-shadowing setup below is POSIX-specific"
    )
    @pytest.mark.parametrize("explicit_python", [False, True], ids=["PATH", "action"])
    def test_falls_back_to_python_zstandard_when_zstd_binary_is_absent(
        self, tmp_path: Path, explicit_python: bool
    ) -> None:
        # Regression (Codex review, P2): `tar --zstd` shells out to a
        # separate `zstd` executable, and this composite Action -- unlike
        # actions/baseline -- has no dependency-install step, so a minimal/
        # self-hosted runner without zstd pre-installed would otherwise
        # hard-fail on the DEFAULT asset-name-template alone. Simulates
        # that by giving the subprocess a PATH built from symlinks to every
        # needed tool EXCEPT zstd, so `command -v zstd` genuinely fails,
        # then confirms the script still produces a real, extractable
        # zstd archive via the Python `zstandard` fallback.
        import shutil

        baseline_dir = _make_baseline_dir(tmp_path)
        scratch_bin = tmp_path / "no-zstd-bin"
        scratch_bin.mkdir()
        tools = (
            "bash",
            "tar",
            "sh",
            "env",
            "gzip",
            "rm",
            "mktemp",
            "mv",
            "find",
            "realpath",
        )
        if not explicit_python:
            tools += ("pip",)
            # Invoking the original interpreter path preserves virtualenv lookup.
            python3 = scratch_bin / "python3"
            python3.write_text(
                f'#!/bin/sh\nexec {shlex.quote(sys.executable)} "$@"\n',
                encoding="utf-8",
            )
            python3.chmod(0o755)
        for tool in tools:
            resolved = shutil.which(tool)
            if resolved is not None:
                (scratch_bin / tool).symlink_to(resolved)
        assert (scratch_bin / "tar").exists(), "tar must be on the scratch PATH"
        assert not (scratch_bin / "zstd").exists()

        env = {
            "BASELINE_PATH": str(baseline_dir),
            "PROFILE": "linux",
            "PATH": str(scratch_bin),
        }
        if explicit_python:
            env["ABICHECK_STAGE_PYTHON"] = sys.executable
        result, outputs = _run_action(env, tmp_path)
        assert result.returncode == 0, result.stdout + result.stderr
        assert "zstandard" in (result.stdout + result.stderr)
        archive_path = tmp_path / outputs["asset-name"]
        assert archive_path.is_file()

        # Confirm it's a real, valid zstd archive TarExtractor can read
        # back -- not just that the script exited 0.
        from abicheck.extract.packages import TarExtractor

        extracted = tmp_path / "extracted"
        extracted.mkdir()
        TarExtractor().extract(archive_path, extracted)
        assert (extracted / "manifest.json").is_file()
        assert (extracted / "libfoo.abicheck.json").is_file()

    def test_leading_dash_asset_name_is_moved_into_place_correctly(
        self, tmp_path: Path
    ) -> None:
        # Regression (Codex review, P2): a custom asset-name-template can
        # legally resolve to a name starting with '-' (a perfectly legal
        # leading filename character on every real filesystem, and not
        # rejected by the newline/CR/path-separator/drive-prefix/'#' guard
        # above). The archive-staging refactor (see
        # test_baseline_path_is_the_working_directory_itself above) moves
        # the built archive into place with `mv "$_staging_dir/archive"
        # "./$asset_name"` -- unprefixed, a leading-dash resolved name
        # would be parsed by `mv` as a run of short options instead of a
        # literal filename, exiting nonzero and aborting the whole step
        # under `set -euo pipefail` even though the archive itself was
        # already built successfully. Deliberately uses a plain `.tar`
        # asset name (no zstd/Python fallback dance involved at all) so
        # this test exercises exactly the `mv` step, not an unrelated
        # environment dependency (a real `pip install zstandard` network
        # call previously made an earlier version of this test flaky on a
        # Windows runner where the resolved `python3` lacked zstandard).
        baseline_dir = _make_baseline_dir(tmp_path)

        result, outputs = _run_action(
            {
                "BASELINE_PATH": str(baseline_dir),
                "ASSET_NAME_TEMPLATE": "-nightly.tar",
            },
            tmp_path,
        )
        assert result.returncode == 0, result.stdout + result.stderr
        assert outputs.get("asset-name") == "-nightly.tar", (
            result.stdout + result.stderr
        )
        archive_path = tmp_path / "-nightly.tar"
        assert archive_path.is_file()
        with tarfile.open(archive_path, "r:") as tf:
            names = {Path(m.name).name for m in tf.getmembers()}
        assert "manifest.json" in names
        assert "libfoo.abicheck.json" in names

    def test_newline_in_resolved_name_is_rejected(self, tmp_path: Path) -> None:
        # Regression (Codex review, P1): a newline embedded in profile (or
        # asset-name-template) survives substitution into asset_name, and
        # writing "asset-name=<value-with-a-newline>" straight to
        # $GITHUB_OUTPUT lets the runner parse the remainder as ADDITIONAL,
        # attacker-chosen output key=value lines -- a real GitHub Actions
        # output-injection vector when profile/asset-name-template values
        # are influenced by external/PR-controlled metadata.
        baseline_dir = _make_baseline_dir(tmp_path)
        result, outputs = _run_action(
            {
                "BASELINE_PATH": str(baseline_dir),
                "PROFILE": "linux\nasset-name=injected.tar.zst",
            },
            tmp_path,
        )
        assert result.returncode == 1
        assert "newline" in (result.stdout + result.stderr)
        assert "asset-name" not in outputs

    def test_carriage_return_in_resolved_name_is_rejected(self, tmp_path: Path) -> None:
        baseline_dir = _make_baseline_dir(tmp_path)
        result, outputs = _run_action(
            {"BASELINE_PATH": str(baseline_dir), "PROFILE": "linux\rx"},
            tmp_path,
        )
        assert result.returncode == 1
        assert "carriage return" in (result.stdout + result.stderr)
        assert "asset-name" not in outputs

    def test_path_separator_in_resolved_name_is_rejected(self, tmp_path: Path) -> None:
        baseline_dir = _make_baseline_dir(tmp_path)
        result, outputs = _run_action(
            {
                "BASELINE_PATH": str(baseline_dir),
                "ASSET_NAME_TEMPLATE": "../escaped-{profile}.tar",
                "PROFILE": "x",
            },
            tmp_path,
        )
        assert result.returncode == 1
        assert "path separator" in (result.stdout + result.stderr)
        assert "asset-name" not in outputs

    def test_windows_backslash_in_resolved_name_is_rejected(
        self, tmp_path: Path
    ) -> None:
        # Regression (Codex review, second round): the original guard only
        # rejected '/', not '\' -- on a Windows Git Bash runner, '\' is the
        # OS path separator, so a resolved name like "..\outside.tar.zst"
        # would previously pass this check and let the native tar/Python
        # fallback write the archive outside the intended working
        # directory.
        baseline_dir = _make_baseline_dir(tmp_path)
        result, outputs = _run_action(
            {
                "BASELINE_PATH": str(baseline_dir),
                "ASSET_NAME_TEMPLATE": "..\\escaped-{profile}.tar",
                "PROFILE": "x",
            },
            tmp_path,
        )
        assert result.returncode == 1
        assert "path separator" in (result.stdout + result.stderr)
        assert "asset-name" not in outputs
        assert not (tmp_path.parent / "escaped-x.tar").exists()

    def test_windows_drive_qualified_resolved_name_is_rejected(
        self, tmp_path: Path
    ) -> None:
        # Regression (Codex review, second round): a drive-qualified prefix
        # ("C:...") is an absolute path on Windows even with no explicit
        # separator character immediately after the drive letter -- rejected
        # for the identical reason a leading '/' already is.
        baseline_dir = _make_baseline_dir(tmp_path)
        result, outputs = _run_action(
            {
                "BASELINE_PATH": str(baseline_dir),
                "ASSET_NAME_TEMPLATE": "C:evil-{profile}.tar",
                "PROFILE": "x",
            },
            tmp_path,
        )
        assert result.returncode == 1
        assert "path separator" in (result.stdout + result.stderr)
        assert "asset-name" not in outputs

    def test_hash_character_in_resolved_name_is_rejected(self, tmp_path: Path) -> None:
        # Regression (Codex review, third round): `gh release upload`
        # treats anything after a literal '#' in a file argument as a
        # DISPLAY LABEL, not part of the filename (documented `gh release
        # upload --help` syntax, `<file>#<label>`). An asset name like
        # "baseline#debug.tar.zst" would package and stage just fine here
        # -- '#' is a perfectly legal filename character on every real
        # filesystem -- but publish-baseline.yml's own first-time-publish
        # `gh release upload` call would then try to upload a nonexistent
        # local file named just "baseline" and fail outright.
        baseline_dir = _make_baseline_dir(tmp_path)
        result, outputs = _run_action(
            {
                "BASELINE_PATH": str(baseline_dir),
                "ASSET_NAME_TEMPLATE": "baseline#{profile}.tar",
                "PROFILE": "debug",
            },
            tmp_path,
        )
        assert result.returncode == 1
        assert "'#'" in (result.stdout + result.stderr)
        assert "asset-name" not in outputs
        assert not (tmp_path / "baseline#debug.tar").exists()

    def test_baseline_path_is_the_working_directory_itself(
        self, tmp_path: Path
    ) -> None:
        # Regression (Codex review, P2): building the archive directly at
        # "$asset_name" (implicitly the current working directory) while
        # simultaneously archiving `-C "$BASELINE_PATH" .` is only safe
        # when BASELINE_PATH is disjoint from cwd. When baseline-path IS
        # the working directory itself -- a real, reachable caller shape,
        # e.g. a workflow that runs this Action from inside the very tree
        # it just checked out the baseline-set into -- GNU tar sees its
        # own output file appear mid-archive and fails outright ("file
        # changed as we read it"), aborting an otherwise-valid invocation
        # under this script's own `set -e`. The archive is now staged
        # outside BASELINE_PATH and moved into place afterward, so this
        # works regardless of archive format.
        (tmp_path / "manifest.json").write_text('{"profile": "p"}', encoding="utf-8")
        (tmp_path / "libfoo.abicheck.json").write_text("{}", encoding="utf-8")

        result, outputs = _run_action(
            {
                "BASELINE_PATH": str(tmp_path),
                "ASSET_NAME_TEMPLATE": "out-{profile}.tar",
                "PROFILE": "p1",
            },
            tmp_path,
        )
        assert result.returncode == 0, result.stdout + result.stderr
        assert outputs["asset-name"] == "out-p1.tar"
        archive_path = tmp_path / "out-p1.tar"
        assert archive_path.is_file()
        with tarfile.open(archive_path, "r:") as tf:
            names = {Path(m.name).name for m in tf.getmembers()}
        assert "manifest.json" in names
        assert "libfoo.abicheck.json" in names
        # The archive must not have archived itself.
        assert "out-p1.tar" not in names
        # Pre-fix, GNU tar's own self-inclusion detection kicked in and
        # printed this warning (harmless on this GNU tar version, since it
        # exits 0 and simply skips the self-referential entry -- but not
        # every tar implementation is guaranteed to degrade this
        # gracefully, per Codex's review). Staging outside BASELINE_PATH
        # means tar's traversal never encounters its own output file at
        # all, so this warning must never appear post-fix.
        assert "archive cannot contain itself" not in (result.stdout + result.stderr)

    def test_repeated_invocation_does_not_nest_the_previous_archive(
        self, tmp_path: Path
    ) -> None:
        # Regression (Codex review, P2): staging the new output externally
        # only prevents self-inclusion of the file THIS run is currently
        # writing -- it does nothing about a DIFFERENT, already-on-disk
        # file left behind by an EARLIER invocation. When baseline-path is
        # the working directory itself, a leftover archive from a prior
        # run is an ordinary member of baseline-path as far as
        # `tar -C "$BASELINE_PATH" .` is concerned, so a second invocation
        # would silently package the first archive INTO the second one --
        # and repeated invocations keep nesting/growing it further.
        (tmp_path / "manifest.json").write_text('{"profile": "p"}', encoding="utf-8")
        (tmp_path / "libfoo.abicheck.json").write_text("{}", encoding="utf-8")

        env = {
            "BASELINE_PATH": str(tmp_path),
            "ASSET_NAME_TEMPLATE": "out-{profile}.tar",
            "PROFILE": "p1",
        }
        first, _ = _run_action(env, tmp_path)
        assert first.returncode == 0, first.stdout + first.stderr
        archive_path = tmp_path / "out-p1.tar"
        assert archive_path.is_file()
        with tarfile.open(archive_path, "r:") as tf:
            first_names = {Path(m.name).name for m in tf.getmembers()}
        assert "out-p1.tar" not in first_names

        # Second invocation against the SAME working directory, which now
        # already contains the first run's own output archive.
        second, _ = _run_action(env, tmp_path)
        assert second.returncode == 0, second.stdout + second.stderr
        with tarfile.open(archive_path, "r:") as tf:
            second_names = {Path(m.name).name for m in tf.getmembers()}
        assert "manifest.json" in second_names
        assert "libfoo.abicheck.json" in second_names
        assert "out-p1.tar" not in second_names

    def test_invalid_suffix_does_not_delete_an_aliased_input_file(
        self, tmp_path: Path
    ) -> None:
        # Regression (Codex review, second round): an earlier version of
        # the repeated-invocation fix above used `rm -f "./$asset_name"`
        # unconditionally and BEFORE the archive-suffix validation ran --
        # when baseline-path is cwd and a misconfigured
        # asset-name-template resolves to an existing input filename with
        # an UNSUPPORTED suffix (e.g. "manifest.json" itself), that rm
        # deleted the required manifest before the suffix check even had
        # a chance to reject the template, corrupting the supposedly
        # read-only baseline directory before reporting the (unrelated)
        # "no recognized archive extension" error. Nothing in
        # baseline-path may ever be deleted regardless of validation
        # order.
        (tmp_path / "manifest.json").write_text('{"profile": "p"}', encoding="utf-8")
        (tmp_path / "libfoo.abicheck.json").write_text("{}", encoding="utf-8")

        result, outputs = _run_action(
            {
                "BASELINE_PATH": str(tmp_path),
                "ASSET_NAME_TEMPLATE": "manifest.json",
            },
            tmp_path,
        )
        assert result.returncode == 1
        assert "no recognized archive extension" in (result.stdout + result.stderr)
        assert "asset-name" not in outputs
        # The manifest must survive -- this step never deletes anything
        # from baseline-path.
        assert (tmp_path / "manifest.json").is_file()
        assert (tmp_path / "manifest.json").read_text(encoding="utf-8") == (
            '{"profile": "p"}'
        )

    def test_aliased_source_member_is_excluded_not_deleted(
        self, tmp_path: Path
    ) -> None:
        # A VALID archive suffix that happens to alias a genuine,
        # unrelated source member (not a stale leftover output at all)
        # must still never delete real baseline-set content from disk --
        # only exclude it from THIS run's own archive.
        (tmp_path / "manifest.json").write_text('{"profile": "p"}', encoding="utf-8")
        (tmp_path / "libfoo.abicheck.json").write_text("{}", encoding="utf-8")
        # A pre-existing file that happens to share the resolved asset
        # name, containing content that is NOT a stale output from a
        # prior run of this Action.
        (tmp_path / "out-p1.tar").write_text("not a real archive", encoding="utf-8")

        result, outputs = _run_action(
            {
                "BASELINE_PATH": str(tmp_path),
                "ASSET_NAME_TEMPLATE": "out-{profile}.tar",
                "PROFILE": "p1",
            },
            tmp_path,
        )
        assert result.returncode == 0, result.stdout + result.stderr
        assert outputs["asset-name"] == "out-p1.tar"
        archive_path = tmp_path / "out-p1.tar"
        assert archive_path.is_file()
        with tarfile.open(archive_path, "r:") as tf:
            names = {Path(m.name).name for m in tf.getmembers()}
        assert "manifest.json" in names
        assert "libfoo.abicheck.json" in names
        assert "out-p1.tar" not in names

    def test_tmpdir_inside_baseline_path_falls_back_to_plain_tmp(
        self, tmp_path: Path
    ) -> None:
        # Regression (Codex review, P2): `mktemp -d`'s default location is
        # NOT unconditionally guaranteed to be outside baseline-path --
        # `mktemp -d` honors $TMPDIR, and a self-hosted runner (or a
        # caller) can set TMPDIR to a path under baseline-path. The
        # staging directory is now verified (via realpath) to be outside
        # baseline-path, falling back to a plain /tmp-derived location
        # (ignoring the caller-configurable TMPDIR) when the default
        # collides.
        baseline_dir = _make_baseline_dir(tmp_path)
        bogus_tmpdir = baseline_dir / "tmp-inside-baseline"
        bogus_tmpdir.mkdir()

        result, outputs = _run_action(
            {
                "BASELINE_PATH": str(baseline_dir),
                "ASSET_NAME_TEMPLATE": "out-{profile}.tar",
                "PROFILE": "p1",
                "TMPDIR": str(bogus_tmpdir),
            },
            tmp_path,
        )
        assert result.returncode == 0, result.stdout + result.stderr
        assert outputs["asset-name"] == "out-p1.tar"
        archive_path = tmp_path / "out-p1.tar"
        assert archive_path.is_file()
        with tarfile.open(archive_path, "r:") as tf:
            names = {Path(m.name).name for m in tf.getmembers()}
        assert "manifest.json" in names
        assert "libfoo.abicheck.json" in names
        # Pre-fix, staging directly under $TMPDIR (nested inside
        # baseline-path) meant tar's traversal encountered its own
        # in-progress output file mid-archive -- GNU tar's own
        # self-inclusion detection degrades this to a harmless
        # skip-with-warning on this repo's tested tar version, but that's
        # not a guaranteed cross-implementation behavior. Post-fix, the
        # containment check catches the collision and falls back to a
        # plain /tmp-derived staging directory before tar ever runs, so
        # this warning must never appear.
        assert "archive cannot contain itself" not in (result.stdout + result.stderr)

    def test_missing_baseline_path_fails(self, tmp_path: Path) -> None:
        result, _ = _run_action({}, tmp_path)
        assert result.returncode == 1
        assert "baseline-path" in (result.stdout + result.stderr)

    def test_nonexistent_baseline_path_fails(self, tmp_path: Path) -> None:
        result, _ = _run_action(
            {"BASELINE_PATH": str(tmp_path / "does-not-exist")}, tmp_path
        )
        assert result.returncode == 1
        assert "does not exist" in (result.stdout + result.stderr)

    def test_baseline_path_without_manifest_fails(self, tmp_path: Path) -> None:
        # Regression (Codex review, P2): an existing-but-wrong directory
        # (empty, or simply not a real baseline-set) previously packaged
        # and reported success anyway -- the mistake only surfaced much
        # later, opaquely, when resolve-baseline couldn't find
        # manifest.json inside the extracted archive.
        baseline_dir = tmp_path / "not-a-baseline-set"
        baseline_dir.mkdir()
        (baseline_dir / "some-other-file.txt").write_text("x", encoding="utf-8")

        result, outputs = _run_action(
            {"BASELINE_PATH": str(baseline_dir), "PROFILE": "p1"}, tmp_path
        )
        assert result.returncode == 1
        assert "manifest.json" in (result.stdout + result.stderr)
        assert "asset-name" not in outputs

    def test_symlink_in_baseline_path_is_rejected(self, tmp_path: Path) -> None:
        # Regression (Codex review, P2): both actions/resolve-baseline/
        # run.sh and the root Action's baseline-set fallback reject ANY
        # symlink found after extracting a baseline-set archive -- a
        # source directory that already contains one previously packaged
        # and reported success here anyway, producing an asset neither
        # canonical consumer could actually use.
        baseline_dir = _make_baseline_dir(tmp_path)
        (baseline_dir / "manifest.json.link").symlink_to(baseline_dir / "manifest.json")

        result, outputs = _run_action(
            {"BASELINE_PATH": str(baseline_dir), "PROFILE": "p1"}, tmp_path
        )
        assert result.returncode == 1
        assert "symlink" in (result.stdout + result.stderr)
        assert "asset-name" not in outputs

    def test_empty_profile_still_substitutes(self, tmp_path: Path) -> None:
        baseline_dir = _make_baseline_dir(tmp_path)
        result, outputs = _run_action({"BASELINE_PATH": str(baseline_dir)}, tmp_path)
        assert result.returncode == 0, result.stdout + result.stderr
        assert outputs["asset-name"] == "abicheck-baseline-.tar.zst"


@pytest.mark.skipif(
    not (ACTION_DIR / "action.yml").is_file(), reason="stage-baseline Action not found"
)
class TestArchiveSha256Output:
    """The producer's archive-sha256 output is the consumer's pin: it must be the
    SHA-256 of the file this step wrote, byte for byte, in every encoding."""

    @pytest.mark.parametrize(
        ("template", "expected_name", "open_mode"),
        [
            ("set-{profile}.tar.gz", "set-p1.tar.gz", "r:gz"),
            ("set-{profile}.tar", "set-p1.tar", "r:"),
        ],
    )
    def test_output_matches_the_sha256_of_the_written_archive(
        self,
        tmp_path: Path,
        template: str,
        expected_name: str,
        open_mode: str,
    ) -> None:
        baseline_dir = _make_baseline_dir(tmp_path)
        result, outputs = _run_action(
            {
                "BASELINE_PATH": str(baseline_dir),
                "ASSET_NAME_TEMPLATE": template,
                "PROFILE": "p1",
            },
            tmp_path,
        )
        assert result.returncode == 0, result.stdout + result.stderr
        archive_path = tmp_path / expected_name
        expected = hashlib.sha256(archive_path.read_bytes()).hexdigest()
        # Bare lowercase hex, the form a consumer accepts with or without its
        # 'sha256:' prefix.
        assert outputs["archive-sha256"] == expected
        assert re.fullmatch(r"[0-9a-f]{64}", outputs["archive-sha256"])

    def test_digest_changes_when_the_archive_is_repacked(self, tmp_path: Path) -> None:
        # The property a pin relies on: a consistent repack of the same set (one
        # snapshot byte changed, manifest left matching) yields a different
        # archive-sha256, so an old pin refuses it.
        first_dir = tmp_path / "first"
        second_dir = tmp_path / "second"
        first_dir.mkdir()
        second_dir.mkdir()
        baseline_a = _make_baseline_dir(first_dir)
        baseline_b = _make_baseline_dir(second_dir)
        (baseline_b / "libfoo.abicheck.json").write_text("{ }", encoding="utf-8")
        template = {"ASSET_NAME_TEMPLATE": "set-{profile}.tar.gz", "PROFILE": "p1"}
        _, outputs_a = _run_action(
            {"BASELINE_PATH": str(baseline_a), **template}, first_dir
        )
        _, outputs_b = _run_action(
            {"BASELINE_PATH": str(baseline_b), **template}, second_dir
        )
        assert outputs_a["archive-sha256"] != outputs_b["archive-sha256"]
