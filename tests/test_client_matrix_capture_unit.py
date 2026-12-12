# SPDX-License-Identifier: Apache-2.0
"""Capture, frontend preflight and CLI paths with fake dumps and compilers.

The integration twin (``test_capture_baselines.py``) runs real compilers;
these cover every refusal branch without them.
"""

from __future__ import annotations

import json
import os
import shutil
import stat
from pathlib import Path

import pytest
import yaml
from click.testing import CliRunner

from abicheck.errors import SnapshotError
from abicheck.frontends.cli.commands.compare_clients import compare_clients
from abicheck.frontends.cli.project_capture_baselines import (
    capture_baselines_cmd,
    prepare_frontends_cmd,
)
from abicheck.model import AbiSnapshot
from abicheck.model.bundle_facts import BundleFacts
from abicheck.model.declarations import Function
from abicheck.model.vocabulary import ScopeOrigin
from abicheck.serialization import save_bundle_facts
from abicheck.workflows import (
    client_baseline_capture as capture,
    client_frontends as frontends,
    client_matrix,
)
from abicheck.workflows.client_matrix_spec import load_client_matrix
from abicheck.workflows.release_bundle_facts_dump import profile_map_from_env

CONFIG = {
    "profiles": {
        "native-clang": {"compile": {"frontend": "clang", "standard": "c++17"}},
        "native-gcc": {"compile": {"frontend": "gcc", "binding": "gcc"}},
        "castxml-clang": {"compile": {"frontend": "castxml"}},
        "sycl": {
            "compile": {"frontend": "clang", "binding": "dpcpp", "args": ["-fsycl"]}
        },
    },
    "release": {
        "bindings": {"gcc": "fake-g++", "dpcpp": "fake-icpx"},
        "libraries": {
            "libcpu.so": {
                "profiles": ["native-clang"],
                "headers": ["cpu.hpp"],
                "includes": ["."],
            },
            "libdpc.so": {
                "profiles": ["sycl"],
                "headers": ["dpc.hpp"],
                "includes": ["."],
            },
        },
    },
}
PRODUCER = {"clang": "clang", "castxml": "castxml", "gcc": "gcc-experimental"}


def _tool(directory: Path, name: str, body: str = "exit 0") -> Path:
    path = directory / name
    path.write_text(f"#!/bin/sh\n{body}\n")
    path.chmod(path.stat().st_mode | stat.S_IEXEC)
    return path


@pytest.fixture
def ws(tmp_path, monkeypatch):
    if os.name != "posix" or shutil.which("sh") is None:
        pytest.skip("needs a POSIX shell for fake compilers")
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    _tool(bin_dir, "fake-icpx")
    monkeypatch.setenv("PATH", f"{bin_dir}{os.pathsep}{os.environ['PATH']}")
    sdk = tmp_path / "sdk"
    sdk.mkdir()
    for name in ("cpu", "dpc"):
        (sdk / f"{name}.hpp").write_text("int f();")
    (tmp_path / "sdk.yml").write_text(yaml.safe_dump(CONFIG))
    (tmp_path / "m.yml").write_text(
        yaml.safe_dump(
            {
                "config": "sdk.yml",
                "clients": {
                    "castxml": {
                        "baseline": "out.zip",
                        "profile-map": {"native-clang": "castxml-clang"},
                    },
                    "clang": {"baseline": "out.zip"},
                },
            }
        )
    )
    return tmp_path, sdk, bin_dir


def _snapshot(name: str, sdk: Path, producer: str, **over: object) -> AbiSnapshot:
    stem = name.removeprefix("lib").removesuffix(".so")
    fn = Function(
        name="f",
        mangled="_Z1fv",
        return_type="int",
        source_location=f"{sdk}/{stem}.hpp:1",
    )
    values: dict[str, object] = {
        "from_headers": True,
        "ast_producer": producer,
        "functions": [fn],
    }
    values.update(over)
    return AbiSnapshot(name, "1", **values)  # type: ignore[arg-type]


def _fake_dump(sdk: Path, *, drop=None, degrade=None, producer=None, **snap):
    """A ``_dump`` stand-in writing what the selected profiles would record."""

    def fake(client, _sdk, target, *, label, depth, env):
        plan = frontends.resolve_client_libraries(client)
        snapshots = {
            lib: _snapshot(
                lib, sdk, producer or PRODUCER[item.context.frontend], **snap
            )
            for lib, item in plan.items()
            if lib != drop
        }
        facts = BundleFacts(per_library_snapshots=snapshots)
        if degrade:
            facts.degraded_members[degrade] = "extractor failed"
        save_bundle_facts(facts, target, format="archive")

    return fake


def test_capture_packs_every_client_under_its_name(ws, monkeypatch):
    root, sdk, _ = ws
    monkeypatch.setattr(capture, "_dump", _fake_dump(sdk))
    result = capture.capture_client_baselines(
        load_client_matrix(root / "m.yml", require_baselines=False),
        sdk,
        root / "out.zip",
        label="v1",
    )
    assert result.packed and (root / "out.zip").is_file()
    libs = {c.client: c.libraries for c in result.clients}
    assert libs["castxml"]["libcpu.so"]["frontend"] == "castxml"
    assert libs["clang"]["libcpu.so"]["frontend"] == "clang"
    assert libs["castxml"]["libdpc.so"]["profile"] == "sycl"
    assert libs["castxml"]["libdpc.so"]["compiler"] == "fake-icpx"
    assert result.to_dict()["clients"][0]["member"] == "castxml"
    # compare-clients selects each client's profile without baseline-member.
    assert client_matrix._is_client_baseline_archive(root / "out.zip")
    assert not client_matrix._is_client_baseline_archive(root / "sdk.yml")


def test_identical_clients_share_one_capture(ws, monkeypatch):
    root, sdk, _ = ws
    (root / "m.yml").write_text(
        "config: sdk.yml\nclients:\n  a: {baseline: o.zip}\n  b: {baseline: o.zip}\n"
    )
    calls = []
    fake = _fake_dump(sdk)

    def counting(client, *args, **kwargs):
        calls.append(client.name)
        fake(client, *args, **kwargs)

    monkeypatch.setattr(capture, "_dump", counting)
    result = capture.capture_client_baselines(
        load_client_matrix(root / "m.yml", require_baselines=False),
        sdk,
        root / "o.zip",
        label=None,
    )
    assert calls == ["a"]
    assert [c.reused_from for c in result.clients] == [None, "a"]


@pytest.mark.parametrize(
    ("fake", "message"),
    [
        ({"drop": "libdpc.so"}, "library libdpc.so: missing from the capture"),
        ({"degrade": "libcpu.so"}, "capture degraded: extractor failed"),
        ({"from_headers": False}, "header depth not reached"),
        ({"ast_fallback_reason": "boom"}, "header frontend fell back: boom"),
        (
            {
                "ast_toolchain_supported": False,
                "ast_toolchain_unsupported_reasons": ["castxml 0.4 out of policy"],
            },
            "toolchain is unsupported: castxml 0.4 out of policy",
        ),
        ({"producer": "castxml"}, "selects frontend clang, capture recorded castxml"),
        ({"functions": []}, "no declaration from headers"),
    ],
)
def test_partial_capture_is_refused_and_nothing_published(
    ws, monkeypatch, fake, message
):
    root, sdk, _ = ws
    monkeypatch.setattr(capture, "_dump", _fake_dump(sdk, **fake))
    with pytest.raises(capture.BaselineCaptureError, match=message):
        capture.capture_client_baselines(
            load_client_matrix(root / "m.yml", require_baselines=False),
            sdk,
            root / "out.zip",
            label=None,
        )
    assert not (root / "out.zip").exists()
    assert not list(root.glob(".abicheck-capture-*"))


def test_single_client_without_member_is_plain_bundle_facts(ws, monkeypatch):
    root, sdk, _ = ws
    (root / "main.yml").write_text(
        "config: sdk.yml\nclients:\n  main: {baseline: m.zip}\n"
    )
    monkeypatch.setattr(capture, "_dump", _fake_dump(sdk))
    result = capture.capture_client_baselines(
        load_client_matrix(root / "main.yml", require_baselines=False),
        sdk,
        root / "m.zip",
        label=None,
    )
    assert result.packed is False
    assert not client_matrix._is_client_baseline_archive(root / "m.zip")


@pytest.mark.parametrize(
    ("edit", "message"),
    [
        (
            lambda r: (r / "sdk" / "dpc.hpp").unlink(),
            "required header dpc.hpp is missing",
        ),
        (
            lambda r: (r / "bin" / "fake-icpx").unlink(),
            "profile sycl: compiler 'fake-icpx' is not on PATH",
        ),
        (
            lambda r: (r / "m.yml").write_text(
                "config: sdk.yml\nclients:\n  a: {baseline: o.zip, baseline-member: x}\n"
                "  b: {baseline: o.zip, baseline-member: x}\n"
            ),
            "distinct baseline-member",
        ),
        (
            lambda r: (r / "sdk.yml").write_text("release: {libraries: {}}"),
            "declares no release.libraries",
        ),
    ],
)
def test_capture_cli_reports_named_failures(ws, monkeypatch, edit, message):
    root, sdk, _ = ws
    monkeypatch.setattr(capture, "_dump", _fake_dump(sdk))
    edit(root)
    result = CliRunner().invoke(
        capture_baselines_cmd,
        [str(sdk), str(root / "m.yml"), "-o", str(root / "o.zip")],
    )
    assert result.exit_code == 1, result.output
    assert message in result.output
    assert not (root / "o.zip").exists()


def test_capture_cli_unknown_profile_is_usage_error(ws):
    root, sdk, _ = ws
    (root / "m.yml").write_text(
        "config: sdk.yml\nclients:\n  a: {baseline: o.zip, profile-map: {native-clang: nope}}\n"
    )
    result = CliRunner().invoke(
        capture_baselines_cmd,
        [str(sdk), str(root / "m.yml"), "-o", str(root / "o.zip")],
    )
    assert result.exit_code == 2
    assert "unknown profile 'nope'" in result.output


def test_capture_cli_writes_receipt(ws, monkeypatch):
    root, sdk, _ = ws
    monkeypatch.setattr(capture, "_dump", _fake_dump(sdk))
    result = CliRunner().invoke(
        capture_baselines_cmd,
        [
            str(sdk),
            str(root / "m.yml"),
            "-o",
            str(root / "o.zip"),
            "--receipt",
            str(root / "r.json"),
        ],
    )
    assert result.exit_code == 0, result.output
    receipt = json.loads((root / "r.json").read_text(encoding="utf-8"))
    assert [c["client"] for c in receipt["clients"]] == ["castxml", "clang"]
    assert "castxml: 2 libraries (castxml-clang:castxml, sycl:clang)" in result.output


def _gcc_matrix(root: Path) -> None:
    (root / "m.yml").write_text(
        "config: sdk.yml\nclients:\n"
        "  gcc: {baseline: o.zip, profile-map: {native-clang: native-gcc}}\n"
    )


def test_prepare_frontends_needs_nothing_without_native_gcc(ws):
    root, _, _ = ws
    result = CliRunner().invoke(prepare_frontends_cmd, [str(root / "m.yml")])
    assert result.exit_code == 0
    assert "no GCC plugin needed" in result.output
    listed = CliRunner().invoke(
        prepare_frontends_cmd, [str(root / "m.yml"), "--list-gcc"]
    )
    assert listed.output == ""


def test_prepare_frontends_lists_and_checks_native_gcc(ws, monkeypatch):
    root, _, bin_dir = ws
    _tool(bin_dir, "fake-g++")
    _gcc_matrix(root)
    monkeypatch.setattr(
        frontends, "gcc_plugin_dev_package", lambda c: "gcc-13-plugin-dev"
    )
    listed = CliRunner().invoke(
        prepare_frontends_cmd, [str(root / "m.yml"), "--list-gcc"]
    )
    assert listed.output.strip() == "fake-g++\tgcc-13-plugin-dev"
    seen = []

    def ensure(compiler, *, build, language):
        seen.append((compiler, build, language))
        if not build:
            raise SnapshotError("Native GCC plugin is missing for fake-g++")
        return Path("/plugins/gcc_cpp_facts.so")

    monkeypatch.setattr(frontends, "ensure_gcc_plugin", ensure)
    missing = CliRunner().invoke(prepare_frontends_cmd, [str(root / "m.yml")])
    assert missing.exit_code == 1
    assert (
        "client gcc, library libcpu.so, profile native-gcc: Native GCC plugin is missing"
        in missing.output
    )
    built = CliRunner().invoke(
        prepare_frontends_cmd, [str(root / "m.yml"), "--build-gcc-plugin"]
    )
    assert built.exit_code == 0
    assert "fake-g++: /plugins/gcc_cpp_facts.so" in built.output
    # No compile.lang: the backend may pick either language, so both are
    # tried before the run is refused; the first that works is enough.
    assert seen == [
        ("fake-g++", False, "c++"),
        ("fake-g++", False, "c"),
        ("fake-g++", True, "c++"),
    ]


def _discovery(monkeypatch, tmp_path, *, found: bool, headers: bool):
    from abicheck.extract.headers.gcc import build, discovery

    plugin = tmp_path / "gcc_cpp_facts.so"
    plugin_root = tmp_path / "plugin"
    (plugin_root / "include").mkdir(parents=True, exist_ok=True)
    if headers:
        (plugin_root / "include" / "gcc-plugin.h").write_text("")
    built = []

    def find(compiler, language):
        if found or built:
            plugin.write_text("so")
            return plugin
        raise SnapshotError("Native GCC plugin is missing")

    monkeypatch.setattr(discovery, "resolve_compiler", lambda c: c)
    monkeypatch.setattr(discovery, "find_plugin", find)
    monkeypatch.setattr(discovery, "cache_directory", lambda c: tmp_path / "cache")
    monkeypatch.setattr(
        discovery,
        "compiler_output",
        lambda c, opt: str(plugin_root) if "plugin" in opt else "13.3.0",
    )
    monkeypatch.setattr(build, "build_plugin", lambda *a: built.append(a[3]))
    return built


@pytest.mark.parametrize("loads", [True, False])
def test_ensure_gcc_plugin_probes_the_exact_compiler(ws, monkeypatch, loads):
    root, _, bin_dir = ws
    # A fake GCC that writes the plugin's output file only when it "loads".
    body = (
        'for a in "$@"; do case "$a" in -fplugin-arg-*-output=*) '
        'echo "{}" > "${a#*-output=}";; esac; done; exit 0'
        if loads
        else 'echo "cc1plus: error: incompatible plugin" >&2; exit 1'
    )
    compiler = _tool(bin_dir, "probe-g++", body)
    _discovery(monkeypatch, root, found=True, headers=True)
    if loads:
        assert frontends.ensure_gcc_plugin(str(compiler)).name == "gcc_cpp_facts.so"
    else:
        with pytest.raises(SnapshotError, match="incompatible with .*: cc1plus: error"):
            frontends.ensure_gcc_plugin(str(compiler))


def test_ensure_gcc_plugin_builds_or_names_the_missing_package(ws, monkeypatch):
    root, _, bin_dir = ws
    compiler = _tool(
        bin_dir,
        "build-g++",
        'for a in "$@"; do case "$a" in -fplugin-arg-*-output=*) '
        'echo "{}" > "${a#*-output=}";; esac; done',
    )
    monkeypatch.setattr(
        frontends, "gcc_plugin_dev_package", lambda c: "gcc-13-plugin-dev"
    )
    _discovery(monkeypatch, root, found=False, headers=False)
    with pytest.raises(SnapshotError, match="Native GCC plugin is missing"):
        frontends.ensure_gcc_plugin(str(compiler))
    with pytest.raises(SnapshotError, match=r"install gcc-13-plugin-dev"):
        frontends.ensure_gcc_plugin(str(compiler), build=True)
    built = _discovery(monkeypatch, root, found=False, headers=True)
    frontends.ensure_gcc_plugin(str(compiler), build=True)
    assert built == ["gcc_facts.so", "gcc_cpp_facts.so"]


def test_incompatible_installed_plugin_is_rebuilt_when_allowed(ws, monkeypatch):
    root, _, bin_dir = ws
    # Loads only a plugin from the rebuild cache; the installed one is stale.
    compiler = _tool(
        bin_dir,
        "stale-g++",
        'ok=; for a in "$@"; do case "$a" in -fplugin=*/cache/*) ok=1;; esac; done; '
        '[ -n "$ok" ] || { echo "cc1plus: error: incompatible plugin" >&2; exit 1; }; '
        'for a in "$@"; do case "$a" in -fplugin-arg-*-output=*) '
        'echo "{}" > "${a#*-output=}";; esac; done',
    )
    built = _discovery(monkeypatch, root, found=True, headers=True)
    with pytest.raises(SnapshotError, match="incompatible"):
        frontends.ensure_gcc_plugin(str(compiler))  # no permission to rebuild
    assert built == []
    rebuilt = frontends.ensure_gcc_plugin(str(compiler), build=True)
    assert built == ["gcc_facts.so", "gcc_cpp_facts.so"]
    assert rebuilt.parent.name == "cache"
    assert rebuilt.name == "gcc_cpp_facts.so"
    # A stale ABICHECK_GCC_PLUGIN override is not rebuilt around: the
    # extractor would select the override again, so it stays the error.
    built.clear()
    monkeypatch.setenv("ABICHECK_GCC_PLUGIN", str(root / "gcc_cpp_facts.so"))
    with pytest.raises(SnapshotError, match="ABICHECK_GCC_PLUGIN selects"):
        frontends.ensure_gcc_plugin(str(compiler), build=True)
    assert built == []


def test_missing_plugin_override_is_not_built_around(ws, monkeypatch):
    root, _, bin_dir = ws
    compiler = _tool(bin_dir, "any-g++", "exit 0")
    built = _discovery(monkeypatch, root, found=False, headers=True)
    monkeypatch.setenv("ABICHECK_GCC_PLUGIN", str(root / "missing.so"))
    with pytest.raises(SnapshotError, match="Native GCC plugin is missing"):
        frontends.ensure_gcc_plugin(str(compiler), build=True)
    assert built == []
    monkeypatch.delenv("ABICHECK_GCC_PLUGIN")


@pytest.mark.parametrize(
    ("lang", "languages", "compilers"),
    [
        ("c", ("c",), ("x-gcc",)),
        ("c++", ("c++",), ("x-g++",)),
        ("cpp", ("c++",), ("x-g++",)),
        (None, ("c++", "c"), ("x-g++", "x-gcc")),
    ],
)
def test_native_gcc_language_selects_compiler_spelling(lang, languages, compilers):
    from abicheck.compile_context import CompileContext

    item = frontends.ResolvedLibrary(
        "libc.so",
        "p",
        "p",
        CompileContext(frontend="gcc", gcc_prefix="x-"),
        (),
        (),
        lang,
    )
    assert item.languages == languages
    assert tuple(item.compiler_for(lang) for lang in languages) == compilers
    assert item.compiler == compilers[0]
    pinned = frontends.ResolvedLibrary(
        "libc.so",
        "p",
        "p",
        CompileContext(frontend="gcc", gcc_path="/opt/g++"),
        (),
        (),
        lang,
    )
    assert {pinned.compiler_for(lang) for lang in languages} == {"/opt/g++"}


def test_c_library_preflight_uses_the_c_plugin_and_c_probe(ws, monkeypatch):
    from abicheck.extract.headers.gcc import discovery

    root, _, bin_dir = ws
    # Loads only the C plugin, and only on a C source.
    compiler = _tool(
        bin_dir,
        "c-gcc",
        'c=; p=; for a in "$@"; do case "$a" in *.c) c=1;; '
        "-fplugin=*/gcc_facts.so) p=1;; esac; done; "
        '[ -n "$c$p" ] && [ "$c" = "$p" ] || { echo "cc1: bad" >&2; exit 1; }; '
        'for a in "$@"; do case "$a" in -fplugin-arg-gcc_facts-output=*) '
        'echo "{}" > "${a#*-output=}";; esac; done',
    )
    looked = []

    def find(c, language):
        looked.append(language)
        path = root / ("gcc_facts.so" if language == "c" else "gcc_cpp_facts.so")
        path.write_text("so")
        return path

    monkeypatch.setattr(discovery, "resolve_compiler", lambda c: c)
    monkeypatch.setattr(discovery, "find_plugin", find)
    plugin = frontends.ensure_gcc_plugin(str(compiler), language="c")
    assert plugin.name == "gcc_facts.so"
    assert looked == ["c"]
    with pytest.raises(SnapshotError, match="incompatible"):
        frontends.ensure_gcc_plugin(str(compiler))  # the C++ plugin does not load


def test_gcc_plugin_dev_package_uses_the_major_version(monkeypatch):
    from abicheck.extract.headers.gcc import discovery

    monkeypatch.setattr(discovery, "compiler_output", lambda c, o: "13.3.0")
    assert frontends.gcc_plugin_dev_package("g++-13") == "gcc-13-plugin-dev"


@pytest.mark.parametrize(
    ("raw", "expected"),
    [(None, ()), ("", ()), ('{"b": "c", "a": "d"}', (("a", "d"), ("b", "c")))],
)
def test_profile_map_handoff_parses(raw, expected):
    assert profile_map_from_env(raw) == expected


@pytest.mark.parametrize("raw", ["{", "[]", '{"a": ""}', '{"a": 1}'])
def test_profile_map_handoff_rejects_malformed(raw):
    with pytest.raises(ValueError, match="ABICHECK_RELEASE_PROFILE_MAP"):
        profile_map_from_env(raw)


def test_compare_clients_preflight_fails_before_any_comparison(ws, monkeypatch):
    root, sdk, bin_dir = ws
    (root / "out.zip").write_text("placeholder")
    (bin_dir / "fake-icpx").unlink()
    ran = []
    monkeypatch.setattr(
        "abicheck.frontends.cli.commands.compare_clients.run_client_matrix",
        lambda *a, **k: ran.append(1) or [0, 0],
    )
    result = CliRunner().invoke(
        compare_clients, [str(sdk), str(root / "m.yml"), "--reports", str(root / "r")]
    )
    assert result.exit_code == 1
    flat = " ".join(result.output.replace("│", " ").split())
    assert "compiler 'fake-icpx' is not on PATH" in flat
    assert ran == []


@pytest.mark.parametrize(
    ("allow", "codes", "expected_exit", "status"),
    [
        (False, [4, 0], 4, "fail_break"),
        (True, [4, 0], 0, "pass_with_approved_break"),
        (True, [4, 125], 125, "fail"),
    ],
)
def test_compare_clients_gate_exit_and_summary(
    ws, monkeypatch, allow, codes, expected_exit, status
):
    root, sdk, _ = ws
    (root / "out.zip").write_text("placeholder")
    reports = root / "r"

    def fake_matrix(clients, *, reports, **_):
        for client, code in zip(clients, codes):
            if code == 125:
                continue  # the worker died before writing its report
            verdict = "BREAKING" if code == 4 else "COMPATIBLE"
            (reports / f"{client.name}.json").write_text(
                json.dumps(
                    {
                        "verdict": verdict,
                        "exit": {"code": code, "compatibility_contribution": code},
                        "run_outcome": {"scope": "complete", "operational": "none"},
                        "libraries": [
                            {"library": lib, "verdict": verdict}
                            for lib in ("libcpu.so", "libdpc.so")
                        ],
                    }
                )
            )
        return codes

    monkeypatch.setattr(
        "abicheck.frontends.cli.commands.compare_clients.run_client_matrix", fake_matrix
    )
    summary = root / "summary.md"
    monkeypatch.setenv("GITHUB_STEP_SUMMARY", str(summary))
    monkeypatch.setenv("ABICHECK_GATE_RUN_ID", f"run-{status}")
    args = [str(sdk), str(root / "m.yml"), "--reports", str(reports)]
    result = CliRunner().invoke(
        compare_clients, args + (["--allow-breaking"] if allow else [])
    )
    assert result.exit_code == expected_exit, result.output
    gate = json.loads((reports / "gate.json").read_text(encoding="utf-8"))
    assert gate["status"] == status
    assert gate["run_id"] == f"run-{status}"  # the Action's freshness token
    assert f"Client matrix gate: {status}" in result.output
    text = summary.read_text(encoding="utf-8")
    assert "**Gate:**" in text
    assert "| castxml | 2/2 | complete | BREAKING | 4" in text


@pytest.mark.parametrize(
    ("profile_map", "code", "error"),
    [((("a", "b"),), 0, None), ((), 0, None), ((), 64, "dump exited with 64")],
)
def test_dump_worker_gets_the_profile_map_handoff(
    tmp_path, monkeypatch, profile_map, code, error
):
    from types import SimpleNamespace

    from abicheck.workflows.client_matrix import ClientProfile

    seen = {}

    def fake_run(args, *, env, timeout):
        seen.update(args=args, env=env)
        return SimpleNamespace(returncode=code)

    monkeypatch.setattr(capture, "run_bounded", fake_run)
    client = ClientProfile(
        "c", tmp_path / "b.zip", tmp_path / "s.yml", None, profile_map
    )
    env = {"ABICHECK_RELEASE_PROFILE_MAP": '{"stale": "x"}'}
    call = lambda: capture._dump(  # noqa: E731
        client, tmp_path, tmp_path / "o.zip", label="v1", depth="headers", env=env
    )
    if error:
        with pytest.raises(capture.BaselineCaptureError, match=error):
            call()
        return
    call()
    assert seen["args"][-2:] == ["--label", "v1"]
    handoff = seen["env"].get("ABICHECK_RELEASE_PROFILE_MAP")
    assert handoff == (json.dumps(dict(profile_map)) if profile_map else None)


def test_dump_cli_rejects_a_malformed_handoff(tmp_path, monkeypatch):
    from abicheck.cli import main

    monkeypatch.setenv("ABICHECK_RELEASE_PROFILE_MAP", "not json")
    sdk = tmp_path / "sdk"
    sdk.mkdir()
    (sdk / "libx.so").write_bytes(b"\x7fELF")
    result = CliRunner().invoke(
        main, ["dump", str(sdk), "--bundle-facts-out", str(tmp_path / "o.zip")]
    )
    assert result.exit_code == 64  # abicheck's usage-error exit
    assert "ABICHECK_RELEASE_PROFILE_MAP is not JSON" in result.output


# --- review follow-ups -------------------------------------------------------


def test_header_directory_input_is_accepted_but_empty_one_is_not(ws, monkeypatch):
    root, sdk, _ = ws
    config = yaml.safe_load((root / "sdk.yml").read_text(encoding="utf-8"))
    config["release"]["libraries"]["libcpu.so"]["headers"] = ["inc"]
    (root / "sdk.yml").write_text(yaml.safe_dump(config))
    (sdk / "inc").mkdir()
    monkeypatch.setattr(capture, "_dump", _fake_dump(sdk))
    spec = load_client_matrix(root / "m.yml", require_baselines=False)
    for stray in (None, "README.md"):  # empty, then holding no header file
        if stray:
            (sdk / "inc" / stray).write_text("docs")
        with pytest.raises(
            capture.BaselineCaptureError, match="required header inc is missing"
        ):
            capture.capture_client_baselines(spec, sdk, root / "o.zip", label=None)
        assert not (root / "o.zip").exists()
    (sdk / "inc" / "cpu.hpp").write_text("int f();")
    plan = frontends.resolve_client_libraries(spec.clients[0])
    capture._require_headers(spec.clients[0], plan, sdk)  # no error


@pytest.mark.parametrize(
    "key", ["header_parse_excluded", "unparseable_headers_excluded"]
)
def test_capture_refuses_a_required_header_the_parse_excluded(ws, monkeypatch, key):
    from abicheck.model.header_exclusion_record import EXCLUDED_HEADERS_TOOLCHAIN_KEY

    root, sdk, _ = ws
    record = key if key == "header_parse_excluded" else EXCLUDED_HEADERS_TOOLCHAIN_KEY
    monkeypatch.setattr(
        capture,
        "_dump",
        _fake_dump(sdk, ast_toolchain={record: json.dumps([str(sdk / "dpc.hpp")])}),
    )
    with pytest.raises(capture.BaselineCaptureError, match="excluded required header"):
        capture.capture_client_baselines(
            load_client_matrix(root / "m.yml", require_baselines=False),
            sdk,
            root / "o.zip",
            label=None,
        )


@pytest.mark.parametrize(
    ("origin", "passes"),
    [
        (ScopeOrigin.PUBLIC_HEADER, True),
        (ScopeOrigin.SYSTEM_HEADER, False),  # unrelated system typedef
        (None, False),  # origin not recorded
    ],
)
def test_typedef_only_header_needs_a_public_header_typedef(
    ws, monkeypatch, origin, passes
):
    root, sdk, _ = ws
    origins = {"api_int": origin} if origin else None
    monkeypatch.setattr(
        capture,
        "_dump",
        _fake_dump(
            sdk, functions=[], typedefs={"api_int": "int"}, typedef_origins=origins
        ),
    )
    run = lambda: capture.capture_client_baselines(  # noqa: E731
        load_client_matrix(root / "m.yml", require_baselines=False),
        sdk,
        root / "o.zip",
        label=None,
    )
    if passes:
        assert len(run().clients) == 2
    else:
        with pytest.raises(capture.BaselineCaptureError, match="no declaration"):
            run()
        assert not (root / "o.zip").exists()


def test_versioned_library_name_maps_to_capture_key():
    facts = BundleFacts(
        per_library_snapshots={"libfoo.so": AbiSnapshot("libfoo.so", "1")},
        library_filenames={"libfoo.so": "libfoo.so.1"},
    )
    assert capture._capture_key_for(facts, "libfoo.so.1") == "libfoo.so"
    assert capture._capture_key_for(facts, "libfoo.so") == "libfoo.so"
    bare = BundleFacts(
        per_library_snapshots={"libbar.so": AbiSnapshot("libbar.so", "1")}
    )
    assert capture._capture_key_for(bare, "libbar.so.2") == "libbar.so"
    assert capture._capture_key_for(bare, "libother.so") == "libother.so"


@pytest.mark.parametrize("target", ["o.zip", "m.yml", "sdk.yml"])
def test_receipt_cannot_overwrite_baseline_or_input(ws, target):
    root, sdk, _ = ws
    result = CliRunner().invoke(
        capture_baselines_cmd,
        [
            str(sdk),
            str(root / "m.yml"),
            "-o",
            str(root / "o.zip"),
            "--receipt",
            str(root / target),
        ],
    )
    assert result.exit_code == 2
    assert "would overwrite" in result.output


def test_matrix_gate_cannot_overwrite_input_or_client_report(ws):
    root, sdk, _ = ws
    (root / "out.zip").write_text("placeholder")
    reports = root / "r"
    reports.mkdir()
    (reports / "gate.json").write_text(
        (root / "m.yml")
        .read_text(encoding="utf-8")
        .replace("sdk.yml", "../sdk.yml")
        .replace("out.zip", "../out.zip")
    )
    clash = CliRunner().invoke(
        compare_clients,
        [str(sdk), str(reports / "gate.json"), "--reports", str(reports)],
    )
    assert clash.exit_code == 2
    assert "Matrix gate would overwrite an input" in " ".join(
        clash.output.replace("│", " ").split()
    )
    # The reserved name is matched case-insensitively: ``Gate.json`` is
    # ``gate.json`` on a case-insensitive filesystem.
    for spelling in ("gate", "Gate", "GATE"):
        (root / "g.yml").write_text(
            f"config: sdk.yml\nclients:\n  {spelling}: {{baseline: out.zip}}\n"
        )
        reserved = CliRunner().invoke(
            compare_clients,
            [str(sdk), str(root / "g.yml"), "--reports", str(root / "r2")],
        )
        assert reserved.exit_code == 2, spelling
        assert "reserved for the matrix gate" in " ".join(
            reserved.output.replace("│", " ").split()
        )


def test_unconfirmed_under_warn_is_not_a_gate_failure(tmp_path):
    from abicheck.workflows.client_gate import PASS, evaluate_client

    report = tmp_path / "c.json"
    report.write_text(
        json.dumps(
            {
                "verdict": "UNCONFIRMED",
                "exit": {"code": 0, "unconfirmed_contribution": 0},
                "run_outcome": {"scope": "complete", "operational": "none"},
                "libraries": [{"library": "libcpu.so", "verdict": "UNCONFIRMED"}],
            }
        )
    )
    assert evaluate_client("c", 0, report, frozenset({"libcpu.so"})).status == PASS
    data = json.loads(report.read_text(encoding="utf-8"))
    data["exit"] = {"code": 1, "unconfirmed_contribution": 1}
    report.write_text(json.dumps(data))
    blocked = evaluate_client("c", 1, report, frozenset({"libcpu.so"}))
    assert blocked.problems == ("unconfirmed=1",)


@pytest.mark.parametrize(
    ("configured", "expected"),
    [("g++-13", "g++-13"), ("aarch64-linux-gnu-", "aarch64-linux-gnu-g++")],
)
def test_profiles_inherit_the_configs_compiler(ws, configured, expected):
    root, _, _ = ws
    config = yaml.safe_load((root / "sdk.yml").read_text(encoding="utf-8"))
    config["compile"] = {"compiler": configured, "sysroot": str(root)}
    config["profiles"]["native-gcc"] = {"compile": {"frontend": "gcc"}}
    config["release"]["libraries"]["libplain.so"] = {"headers": ["cpu.hpp"]}
    (root / "sdk.yml").write_text(yaml.safe_dump(config))
    _gcc_matrix(root)
    plan = frontends.resolve_client_libraries(
        load_client_matrix(root / "m.yml", require_baselines=False).clients[0]
    )
    assert plan["libcpu.so"].compiler == expected
    assert plan["libcpu.so"].native_gcc
    # Settings beyond the compiler come from the same resolved base.
    assert plan["libcpu.so"].context.sysroot == root
    assert plan["libplain.so"].context.sysroot == root
    inherited = plan["libplain.so"].context
    assert (inherited.gcc_prefix or "") + (inherited.gcc_path or "g++") == expected
    assert plan["libdpc.so"].compiler == "fake-icpx"


# --- in-process coverage of the CLI/plugin seams ---------------------------


def test_plugin_build_failure_is_a_snapshot_error_and_a_cli_error(
    tmp_path, monkeypatch
):
    from types import SimpleNamespace

    from click.testing import CliRunner

    from abicheck.errors import SnapshotError
    from abicheck.extract.headers.gcc import build

    monkeypatch.setattr(
        build,
        "run_bounded",
        lambda cmd, **kw: SimpleNamespace(returncode=1, stderr="no gcc-plugin.h"),
    )
    with pytest.raises(SnapshotError, match="Building gcc_facts.so failed \\(1\\)"):
        build.build_plugin("g++", tmp_path, tmp_path, "gcc_facts.so", [])
    headers = tmp_path / "inc"
    headers.mkdir()
    (headers / "gcc-plugin.h").write_text("")
    monkeypatch.setattr(build, "resolve_compiler", lambda c: c)
    result = CliRunner().invoke(
        build.main,
        ["--compiler", "g++", "--headers", str(headers), "--output", str(tmp_path)],
    )
    assert result.exit_code == 1
    assert "Building gcc_facts.so failed (1)" in result.output


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        (None, ()),
        ('{"native-clang": "native-gcc"}', (("native-clang", "native-gcc"),)),
    ],
)
def test_profile_map_env_parses(monkeypatch, raw, expected):
    from abicheck.frontends.cli.commands.dump_bundle_facts import _profile_map
    from abicheck.workflows.release_bundle_facts_dump import (
        RELEASE_PROFILE_MAP_ENV,
        profile_map_from_env,
    )

    if raw is None:
        monkeypatch.delenv(RELEASE_PROFILE_MAP_ENV, raising=False)
    else:
        monkeypatch.setenv(RELEASE_PROFILE_MAP_ENV, raw)
    assert _profile_map(profile_map_from_env, RELEASE_PROFILE_MAP_ENV) == expected


@pytest.mark.parametrize("raw", ["[1]", "{", '{"a": ""}'])
def test_profile_map_env_rejects_malformed(monkeypatch, raw):
    import click

    from abicheck.frontends.cli.commands.dump_bundle_facts import _profile_map
    from abicheck.workflows.release_bundle_facts_dump import (
        RELEASE_PROFILE_MAP_ENV,
        profile_map_from_env,
    )

    monkeypatch.setenv(RELEASE_PROFILE_MAP_ENV, raw)
    with pytest.raises(click.UsageError):
        _profile_map(profile_map_from_env, RELEASE_PROFILE_MAP_ENV)


def test_project_group_lists_and_routes_the_new_commands():
    from click.testing import CliRunner

    from abicheck.cli import main

    listing = CliRunner().invoke(main, ["project", "--help"])
    assert listing.exit_code == 0
    assert "capture-baselines" in listing.output
    assert "prepare-frontends" in listing.output
    for command in ("capture-baselines", "prepare-frontends"):
        result = CliRunner().invoke(main, ["project", command, "--help"])
        assert result.exit_code == 0, result.output
        assert "MATRIX" in result.output


@pytest.mark.parametrize(
    ("matrix", "clients"),
    [
        ("m.yml", None),  # two clients: packed archive, validated twice
        ("one.yml", "config: sdk.yml\nclients:\n  main: {baseline: o.zip}\n"),
        (
            "member.yml",
            "config: sdk.yml\nclients:\n  main: {baseline: o.zip, baseline-member: x}\n",
        ),
    ],
)
@pytest.mark.parametrize("configured", [None, 10_000_000])
def test_capture_validates_under_the_client_config_decode_budget(
    ws, monkeypatch, matrix, clients, configured
):
    """The capture is read back with the budget its own config declares.

    The default budget is shrunk so a real capture exceeds it; only the
    configured ``resource_limits.max_bundle_facts_decode_nodes`` -- the
    same one ``dump`` and ``compare-clients`` honor -- lets it validate.
    """
    from abicheck.model import bundle_facts as bundle_facts_model

    root, sdk, _ = ws
    if clients is not None:
        (root / matrix).write_text(clients)
    config = dict(CONFIG)
    if configured is not None:
        config["resource_limits"] = {"max_bundle_facts_decode_nodes": configured}
    (root / "sdk.yml").write_text(yaml.safe_dump(config))
    monkeypatch.setattr(bundle_facts_model, "DEFAULT_MAX_JSON_OBJECT_NODES", 8)
    monkeypatch.setattr(capture, "_dump", _fake_dump(sdk))
    spec = load_client_matrix(root / matrix, require_baselines=False)
    if configured is None:
        with pytest.raises(capture.BaselineCaptureError, match="unreadable capture"):
            capture.capture_client_baselines(spec, sdk, root / "o.zip", label=None)
        assert not (root / "o.zip").exists()
        return
    result = capture.capture_client_baselines(spec, sdk, root / "o.zip", label=None)
    assert (root / "o.zip").is_file()
    assert {c.client for c in result.clients} == {c.name for c in spec.clients}


def test_decode_budget_names_the_client_for_a_malformed_config(tmp_path):
    bad = tmp_path / "bad.yml"
    bad.write_text("resource_limits: {max_bundle_facts_decode_nodes: lots}\n")
    client = client_matrix.ClientProfile("c1", tmp_path / "o.zip", bad)
    with pytest.raises(capture.BaselineCaptureError, match="client c1: "):
        capture.decode_budget(client)
