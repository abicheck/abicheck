# SPDX-License-Identifier: Apache-2.0
import json
import os
import shlex
import shutil
import subprocess
import sys
import threading
from pathlib import Path
from zipfile import ZipFile

import pytest
import yaml
from _workflow_exec import run_step
from click.testing import CliRunner

from abicheck import process_resources
from abicheck.frontends.cli.commands.compare_clients import compare_clients
from abicheck.frontends.cli.project_pack_baselines import pack_baselines_cmd
from abicheck.model import AbiSnapshot
from abicheck.model.bundle_facts import BundleFacts
from abicheck.serialization import load_bundle_facts, save_bundle_facts
from abicheck.workflows import client_matrix
from tests._abicheck_subprocess import abicheck_command


@pytest.mark.integration
@pytest.mark.parametrize("packed", [False, True])
def test_two_clients_share_capture_and_both_report_a_break(tmp_path, packed):
    if (
        sys.platform != "linux"
        or not shutil.which("g++")
        or not shutil.which("castxml")
    ):
        pytest.skip("requires Linux ELF, g++ and CastXML")
    env = dict(
        os.environ,
        XDG_CACHE_HOME=str(tmp_path / "cache"),
        ABICHECK_AST_FRONTEND="castxml",
    )
    cli = abicheck_command()
    sdk = tmp_path / "sdk"
    sdk.mkdir()
    config = tmp_path / "client.yml"
    config.write_text("release: {libraries: {libfoo.so: {headers: [api.hpp]}}}")
    baseline = tmp_path / "baseline.zip"
    for name in ("before", "after"):
        (sdk / "api.hpp").write_text(f'extern "C" int {name}();')
        subprocess.run(
            ["g++", "-shared", "-fPIC", "-x", "c++", "-", "-o", sdk / "libfoo.so"],
            text=True,
            input=f'extern "C" int {name}() {{ return 1; }}',
            check=True,
        )
        if name == "before":
            subprocess.run(
                [
                    *cli,
                    "dump",
                    sdk,
                    "--config",
                    config,
                    "--depth",
                    "headers",
                    "--bundle-facts-out",
                    baseline,
                ],
                check=True,
                env=env,
            )
    release = tmp_path / "release.zip"
    if packed:
        profiles = [
            tmp_path / f"{name}.bundlefacts.zip" for name in ("first", "second")
        ]
        for profile in profiles:
            shutil.copyfile(baseline, profile)
        subprocess.run(
            [*cli, "project", "pack-baselines", release, *profiles], check=True, env=env
        )
    else:
        with ZipFile(release, "w") as archive:
            archive.write(baseline, "first.bundlefacts.zip")
            archive.write(baseline, "second.bundlefacts.zip")
    spec = {"baseline": release.name, "config": config.name}
    matrix = tmp_path / "clients.yml"
    matrix.write_text(
        yaml.safe_dump(
            {
                name: {**spec, "baseline-member": f"{name}.bundlefacts.zip"}
                for name in ("first", "second")
            }
        )
    )
    trace = tmp_path / "events.jsonl"
    env["ABICHECK_MEMORY_TRACE"] = str(trace)
    summary = tmp_path / "step-summary.md"
    env["GITHUB_STEP_SUMMARY"] = str(summary)
    result = subprocess.run(
        [
            *cli,
            "compare-clients",
            sdk,
            matrix,
            "--reports",
            tmp_path,
            "--jobs",
            "2",
            "--job-memory-gib",
            "0.25",
        ],
        env=env,
    )
    assert result.returncode == 4
    for name in ("first", "second"):
        assert "BREAKING" in (tmp_path / f"{name}.md").read_text()
        data = json.loads((tmp_path / f"{name}.json").read_text())
        assert data["libraries"][0]["input_provenance"]["new"]["frontend"] == "castxml"
        assert f"| {name} | 1/1 | complete | BREAKING | 4" in summary.read_text()
    events = [json.loads(line)["event"] for line in trace.read_text().splitlines()]
    assert events.count("dump.cache.store:enter") == 1


def test_report_cannot_overwrite_another_clients_baseline(tmp_path):
    baseline = tmp_path / "first.json"
    baseline.write_text("baseline")
    matrix = tmp_path / "clients.yml"
    matrix.write_text(
        yaml.safe_dump(
            {
                name: {"baseline": baseline.name, "config": baseline.name}
                for name in ("first", "second")
            }
        )
    )
    result = CliRunner().invoke(
        compare_clients, [str(tmp_path), str(matrix), "--reports", str(tmp_path)]
    )
    assert result.exit_code == 2
    assert "overwrite an input" in result.output
    assert baseline.read_text() == "baseline"


@pytest.mark.parametrize(
    ("client_overrides", "message"),
    [
        ({"config": "sdk.yml"}, "expected baseline"),
        ({"baseline": "missing.zip"}, "baseline file"),
        ({"baseline-member": "../outside"}, "archive filename"),
        ({"profile-map": {"native-clang": None}}, "nonempty profile names"),
    ],
)
def test_shared_matrix_rejects_invalid_client(tmp_path, client_overrides, message):
    (tmp_path / "sdk.yml").touch()
    (tmp_path / "base.zip").touch()
    matrix = tmp_path / "clients.yml"
    matrix.write_text(
        yaml.safe_dump(
            {
                "config": "sdk.yml",
                "clients": {"gcc": {"baseline": "base.zip", **client_overrides}},
            }
        )
    )
    result = CliRunner().invoke(
        compare_clients, [str(tmp_path), str(matrix), "--reports", str(tmp_path)]
    )
    assert result.exit_code == 2
    assert message in result.output


@pytest.mark.parametrize("packed", [False, True])
@pytest.mark.parametrize("member", ["gcc.bundlefacts.zip", "manifest.json"])
def test_matrix_reports_other_clients_when_archive_member_is_missing(
    tmp_path, monkeypatch, packed, member
):
    config = tmp_path / "sdk.yml"
    config.touch()
    baseline = tmp_path / "base.zip"
    if packed:
        profile = tmp_path / member
        save_bundle_facts(
            BundleFacts(per_library_snapshots={"lib.so": AbiSnapshot("lib.so", "1")}),
            profile,
            format="archive",
        )
        result = CliRunner().invoke(pack_baselines_cmd, [str(baseline), str(profile)])
        assert result.exit_code == 0, result.output
    else:
        with ZipFile(baseline, "w") as archive:
            archive.writestr(member, b'{"version":"1"}')
    matrix = tmp_path / "clients.yml"
    matrix.write_text(
        yaml.safe_dump(
            {
                "config": config.name,
                "clients": {
                    "clang": {
                        "baseline": baseline.name,
                        "baseline-member": "absent.bundlefacts.zip",
                    },
                    "gcc": {
                        "baseline": baseline.name,
                        "baseline-member": member,
                        "profile-map": {"native-clang": "castxml-gcc"},
                    },
                },
            }
        )
    )
    summary = tmp_path / "summary.md"
    stale = tmp_path / "clang.json"
    stale.write_text("{}")
    monkeypatch.setenv("GITHUB_STEP_SUMMARY", str(summary))
    monkeypatch.setattr(client_matrix, "mem_cap", lambda memory: 1)

    def compare(args, *, env, timeout):
        staged = Path(args[5])
        if packed:
            from abicheck.storage.client_baseline_archive import (
                CLIENT_BASELINE_PROFILE_ENV,
            )

            assert staged == baseline
            assert env[CLIENT_BASELINE_PROFILE_ENV] == member
            monkeypatch.setenv(
                CLIENT_BASELINE_PROFILE_ENV, env[CLIENT_BASELINE_PROFILE_ENV]
            )
            assert list(load_bundle_facts(staged).per_library_snapshots) == ["lib.so"]
        else:
            assert staged.read_bytes() == b'{"version":"1"}'
        assert args[args.index("--config") + 1] == str(config)
        assert args[-4:] == ["--policy", "strict", "--label", "new=revision"]
        selection = Path(args[args.index("--bundle-facts-library-manifest") + 1])
        assert json.loads(selection.read_text()) == {
            "schema": "abicheck.release-profile-selection/v1",
            "profile-map": {"native-clang": "castxml-gcc"},
        }
        assert env["ABICHECK_SNAPSHOT_CACHE_WRITE"] == "1"
        assert timeout > 0
        (tmp_path / "gcc.json").write_text(
            json.dumps(
                {
                    "verdict": "BREAKING",
                    "libraries": [{"verdict": "BREAKING"}],
                    "exit_decision": {"reasons": ["abi_break"]},
                }
            )
        )
        return subprocess.CompletedProcess(args, 4)

    monkeypatch.setattr(client_matrix, "run_bounded", compare)
    result = CliRunner().invoke(
        compare_clients,
        [
            str(tmp_path),
            str(matrix),
            "--reports",
            str(tmp_path),
            "--jobs",
            "2",
            "--policy",
            "strict",
            "--new-label",
            "revision",
        ],
    )
    assert result.exit_code == 125, result.exception
    assert "with 1 worker(s)" in result.output
    missing = "no baseline profile named" if packed else "Expected a single file named"
    assert f"{missing} 'absent.bundlefacts.zip'" in result.output
    assert not stale.exists()
    rendered = summary.read_text(encoding="utf-8")
    assert "| gcc | 1/1 | complete | BREAKING | 4 (abi_break) |" in rendered
    assert (
        "| clang | — | unavailable | — | 125 (comparison did not produce JSON) |"
        in rendered
    )


def test_reference_mode_preserves_client_order_and_exit_codes(tmp_path, monkeypatch):
    clients = [
        client_matrix.ClientProfile(name, tmp_path / "base.zip", tmp_path / "sdk.yml")
        for name in ("gcc", "clang")
    ]
    exit_codes = {"gcc": 16, "clang": 4}
    threads = set()
    submitting_thread = threading.get_ident()

    def compare(client, **kwargs):
        threads.add(threading.get_ident())
        return exit_codes[client.name]

    monkeypatch.setattr(client_matrix, "_compare_client", compare)
    monkeypatch.setattr(client_matrix, "mem_cap", lambda memory: 2)
    monkeypatch.setattr(client_matrix.os, "cpu_count", lambda: 2)
    # The suite can also have live pools. Give this test its own thread budget.
    monkeypatch.setattr(
        process_resources, "THREAD_BUDGET", process_resources._ThreadBudget()
    )
    monkeypatch.setenv("ABICHECK_MAX_THREADS", "2")

    def run():
        return client_matrix.run_client_matrix(
            clients,
            sdk=tmp_path,
            reports=tmp_path,
            policy=None,
            new_label=None,
            jobs=2,
            job_memory_gib=0.25,
            notify=lambda message: None,
        )

    monkeypatch.setenv("ABICHECK_REFERENCE_MODE", "0")
    assert run() == [16, 4]
    assert threads and submitting_thread not in threads
    threads.clear()
    monkeypatch.setenv("ABICHECK_REFERENCE_MODE", "1")
    assert run() == [16, 4]
    assert threads == {submitting_thread}


def _compare_clients_action(tmp_path, cli_script):
    source = Path(__file__).resolve().parents[1] / "actions/compare-clients/action.yml"
    steps = yaml.safe_load(source.read_text(encoding="utf-8"))["runs"]["steps"]
    step = next(step for step in steps if "run" in step)
    root = tmp_path / "repo"
    (root / "action").mkdir(parents=True)
    for script in (
        "install-abicheck.sh",
        "run-compare-clients.sh",
        "release_baseline.py",
    ):
        shutil.copyfile(source.parents[2] / "action" / script, root / "action" / script)
    (root / "pyproject.toml").touch()
    (root / "abicheck").mkdir()
    action = root / "actions/compare-clients"
    action.mkdir(parents=True)
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    ambient = bin_dir / "abicheck"
    ambient.write_bytes(b"#!/bin/bash\necho 'No module named abicheck' >&2\nexit 1\n")
    ambient.chmod(0o755)
    cli = tmp_path / "venv-python"
    cli.write_bytes(
        (
            "#!/bin/bash -e\n"
            'case "$1 $2 $3" in\n'
            '  "-I -m pip") [[ "$PIP_USER" == 0 && "$4" == install ]]; '
            'touch "$0.installed"; exit ;;\n'
            '  "-I -c import abicheck") [[ -f "$0.installed" ]]; exit ;;\n'
            '  "-I -c import sys; print(sys.version)") echo "$PYTHON_VERSION"; exit ;;\n'
            '  "-I -m abicheck") [[ -f "$0.installed" ]]; shift 3 ;;\n'
            '  "-I "*release_baseline.py*) exec "$REAL_PYTHON" "$@" ;;\n'
            "  *) exit 64 ;;\n"
            "esac\n"
            f"{cli_script}\n"
        ).encode()
    )
    cli.chmod(0o755)
    base_python = tmp_path / "setup python"
    base_python.write_bytes(
        b"#!/bin/bash -e\n"
        b'if [[ "$1 $2" == "-I -c" ]]; then printf "%s\\n" "$0" | cksum | cut -d " " -f 1; exit; fi\n'
        b'[[ "$1 $2 $3" == "-I -m venv" ]]\n'
        b'if [[ "$RUNNER_OS" == Windows ]]; then bin="$4/Scripts"; exe=python.exe; '
        b'else bin="$4/bin"; exe=python; fi\n'
        b'mkdir -p "$bin"\ncp "$VENV_PYTHON" "$bin/$exe"\n'
    )
    base_python.chmod(0o755)
    return step, {
        "PATH": f"{bin_dir}{os.pathsep}{os.environ['PATH']}",
        "GITHUB_ACTION_PATH": str(action),
        "BASE_PYTHON": str(base_python),
        "PYTHON_VERSION": "3.14.10",
        "RUNNER_OS": "Windows" if sys.platform == "win32" else "Linux",
        "RUNNER_TEMP": str(tmp_path / "runner temp"),
        "PIP_USER": "1",
        "VENV_PYTHON": str(cli),
        "RELEASE_MANIFEST": "",
        "GH_TOKEN": "",
    }


@pytest.mark.parametrize("pip_user", [None, "0", "1"], ids=["unset", "off", "on"])
def test_composite_action_forwards_job_value_as_one_argument(tmp_path, pip_user):
    step, action_env = _compare_clients_action(
        tmp_path, 'printf "%s\\n" "$@" > "$CAPTURE"'
    )
    capture = tmp_path / "argv"
    hostile = "2; touch injected"
    env = dict(
        action_env,
        CAPTURE=str(capture),
        SDK="sdk",
        MATRIX="matrix.yml",
        REPORTS="reports",
        POLICY="",
        LABEL="",
        JOBS=hostile,
        JOB_MEMORY_GIB="6",
    )
    if pip_user is None:
        env.pop("PIP_USER")
    else:
        env["PIP_USER"] = pip_user
    result = run_step(step, workspace=tmp_path, env=env)
    assert result.returncode == 0, result.stderr
    args = capture.read_text().splitlines()
    assert args[args.index("--jobs") + 1] == hostile
    assert not (tmp_path / "injected").exists()


@pytest.mark.parametrize("tamper", [False, True], ids=["verified", "wrong-digest"])
def test_composite_action_release_manifest_gates_the_comparison(tmp_path, tamper):
    import hashlib

    step, env = _compare_clients_action(tmp_path, 'printf "%s\\n" "$@" > "$CAPTURE"')
    payload = b"archive bytes"
    (tmp_path / "served").write_bytes(payload)
    gh = tmp_path / "gh.py"
    gh.write_text(
        "import json, os, sys\n"
        "url = sys.argv[-1]\n"
        "if url.endswith('/releases/tags/2026.0.0'):\n"
        "    print(json.dumps({'assets': [{'id': 3, 'name': 'b.zip'}]})); sys.exit(0)\n"
        "if url.endswith('/releases/assets/3'):\n"
        "    sys.stdout.buffer.write(open(os.environ['SERVED'], 'rb').read()); sys.exit(0)\n"
        "sys.exit(1)\n"
    )
    digest = hashlib.sha256(b"other" if tamper else payload).hexdigest()
    (tmp_path / "m.sha256").write_text(f"# release_tag=2026.0.0\n{digest}  b.zip\n")
    (tmp_path / "shared.yml").write_text("release: {libraries: {}}\n")
    (tmp_path / "matrix.yml").write_text(
        "config: shared.yml\nclients:\n"
        "  a: {baseline: base.zip, baseline-member: a.zip}\n"
        "  b: {baseline: base.zip, baseline-member: b.zip}\n"
    )
    capture = tmp_path / "argv"
    env.update(
        CAPTURE=str(capture),
        SDK="sdk",
        MATRIX="matrix.yml",
        REPORTS="reports",
        POLICY="",
        LABEL="",
        JOBS="1",
        JOB_MEMORY_GIB="6",
        PREPARE_GCC="false",
        RELEASE_MANIFEST="m.sha256",
        GITHUB_REPOSITORY="o/r",
        ABICHECK_GH=shlex.join([sys.executable, str(gh)]),
        SERVED=str(tmp_path / "served"),
        REAL_PYTHON=sys.executable,
        PYTHONPATH=str(Path(__file__).resolve().parents[1]),
    )
    result = run_step(step, workspace=tmp_path, env=env)
    if tamper:
        assert result.returncode == 1
        assert "does not match the manifest" in result.stderr
        assert not capture.exists()
        assert not (tmp_path / "base.zip").exists()
    else:
        assert result.returncode == 0, result.stderr
        assert (tmp_path / "base.zip").read_bytes() == payload
        assert capture.read_text().splitlines()[:3] == [
            "compare-clients",
            "sdk",
            "matrix.yml",
        ]


def test_composite_action_separates_builds_with_the_same_version(tmp_path):
    step, env = _compare_clients_action(tmp_path, 'printf "%s\\n" "$0" >> "$CAPTURE"')
    capture = tmp_path / "interpreters"
    base = Path(env["BASE_PYTHON"])
    alternate = base.with_name("alternate python")
    shutil.copy2(base, alternate)
    env.update(
        CAPTURE=str(capture),
        SDK="sdk",
        MATRIX="matrix.yml",
        REPORTS="reports",
        POLICY="",
        LABEL="",
        JOBS="1",
        JOB_MEMORY_GIB="6",
    )
    for selected in (base, alternate, base):
        result = run_step(
            step, workspace=tmp_path, env={**env, "BASE_PYTHON": str(selected)}
        )
        assert result.returncode == 0, result.stderr
    first, second, third = capture.read_text().splitlines()
    assert first != second
    assert first == third


@pytest.mark.integration
def test_mixed_compiler_matrix_shares_two_sycl_captures(tmp_path):
    gcc, clang, castxml = (shutil.which(cc) for cc in ("g++", "clang++", "castxml"))
    if sys.platform != "linux" or not (gcc and clang and castxml):
        pytest.skip("requires ELF, GCC, Clang and CastXML")
    sycl_probe = subprocess.run(
        [clang, "-fsycl", "-x", "c++", "-fsyntax-only", "-"],
        input="",
        text=True,
        capture_output=True,
    )
    if sycl_probe.returncode:
        pytest.skip("requires Clang with -fsycl support")
    sdk = tmp_path / "sdk"
    sdk.mkdir()
    cpu = ("libcpu.so", "libcore.so", "libparams.so", "libthread.so")
    sycl = ("libdpc.so", "libparams_dpc.so")
    libraries = {}
    for i, filename in enumerate(cpu + sycl):
        header = f"api{i}.hpp"
        macro = "CPU_PROFILE" if filename in cpu else "ONEDAL_DATA_PARALLEL"
        sycl_check = (
            ""
            if filename in cpu
            else ("#ifndef SYCL_LANGUAGE_VERSION\n#error missing -fsycl\n#endif\n")
        )
        signature = f'extern "C" int f{i}()'
        (sdk / header).write_text(
            f"#ifndef {macro}\n#error missing profile macro\n#endif\n"
            f"{sycl_check}{signature};\n"
        )
        subprocess.run(
            [gcc, "-shared", "-fPIC", "-x", "c++", "-", "-o", str(sdk / filename)],
            input=f"{signature} {{ return {i}; }}\n",
            text=True,
            check=True,
        )
        libraries[filename] = {
            "headers": [header],
            "profiles": ["clang" if filename in cpu else "sycl"],
        }

    common = {
        "profiles": {
            "clang": {
                "compile": {
                    "frontend": "clang",
                    "binding": "clang",
                    "abi_macros": {"CPU_PROFILE": "1"},
                }
            },
            "gcc": {
                "compile": {
                    "frontend": "castxml",
                    "binding": "gcc",
                    "abi_macros": {"CPU_PROFILE": "2"},
                }
            },
            "sycl": {
                "compile": {
                    "frontend": "clang",
                    "binding": "clang",
                    "args": ["-fsycl"],
                    "abi_macros": {"ONEDAL_DATA_PARALLEL": "1"},
                }
            },
        },
        "release": {"bindings": {"clang": clang, "gcc": gcc}, "libraries": libraries},
        "scope": {"on_incomplete": "block"},
    }
    config = tmp_path / "sdk.yml"
    config.write_text(yaml.safe_dump(common))
    env = dict(os.environ, XDG_CACHE_HOME=str(tmp_path / "cache"))
    cli = abicheck_command()
    matrix = {"config": config.name, "clients": {}}
    release = tmp_path / "release-baseline.zip"
    for host in ("gcc", "clang"):
        host_config = tmp_path / f"{host}.yml"
        host_config.write_text(
            yaml.safe_dump(
                {
                    **common,
                    "release": {
                        **common["release"],
                        "libraries": {
                            name: {**spec, "profiles": [host]} if name in cpu else spec
                            for name, spec in libraries.items()
                        },
                    },
                }
            )
        )
        baseline = tmp_path / f"{host}.bundlefacts.zip"
        subprocess.run(
            [
                *cli,
                "dump",
                sdk,
                "--config",
                host_config,
                "--depth",
                "headers",
                "--bundle-facts-out",
                baseline,
            ],
            env=env,
            check=True,
        )
        with ZipFile(release, "a") as archive:
            archive.write(baseline, baseline.name)
        matrix["clients"][host] = {
            "baseline": release.name,
            "baseline-member": baseline.name,
            **({"profile-map": {"clang": "gcc"}} if host == "gcc" else {}),
        }
    manifest = tmp_path / "clients.yml"
    manifest.write_text(yaml.safe_dump(matrix))
    trace = tmp_path / "events.jsonl"
    summary = tmp_path / "summary.md"
    reports = tmp_path / "reports"
    step, action_env = _compare_clients_action(tmp_path, f'exec {shlex.join(cli)} "$@"')
    env.update(
        action_env,
        SDK=str(sdk),
        MATRIX=str(manifest),
        REPORTS=str(reports),
        POLICY="",
        JOBS="2",
        JOB_MEMORY_GIB="0.25",
        LABEL="candidate-build",
        GITHUB_STEP_SUMMARY=str(summary),
        ABICHECK_MEMORY_TRACE=str(trace),
    )
    result = run_step(step, workspace=tmp_path, env=env)
    assert result.returncode == 0, result.stderr
    results = {}
    rendered = summary.read_text(encoding="utf-8")
    for host in ("gcc", "clang"):
        assert f"| {host} | 6/6 | complete | NO_CHANGE | 0 (clean) |" in rendered
        assert (reports / f"{host}.md").is_file()
        report = json.loads((reports / f"{host}.json").read_text())
        assert report["verdict"] == "NO_CHANGE"
        results[host] = {row["library"]: row for row in report["libraries"]}
        assert set(results[host]) == set(cpu + sycl)
        for filename in cpu + sycl:
            sides = results[host][filename]["input_provenance"]
            expected = "castxml" if host == "gcc" and filename in cpu else "clang"
            assert sides["old"]["frontend"] == sides["new"]["frontend"] == expected
            assert (
                sides["old"]["profile_fingerprint"]
                == sides["new"]["profile_fingerprint"]
            )
    for filename in sycl:
        gcc_side = results["gcc"][filename]["input_provenance"]["new"]
        clang_side = results["clang"][filename]["input_provenance"]["new"]
        assert gcc_side["profile_fingerprint"] == clang_side["profile_fingerprint"]
        assert "-fsycl" in gcc_side["compiler_arguments"]
    events = [json.loads(line)["event"] for line in trace.read_text().splitlines()]
    assert events.count("dump.primary:done") == 10

    matrix["clients"]["gcc"]["baseline-member"] = "clang.bundlefacts.zip"
    manifest.write_text(yaml.safe_dump(matrix))
    summary.unlink()
    result = run_step(step, workspace=tmp_path, env=env)
    assert result.returncode == 16, result.stderr
    rendered = summary.read_text(encoding="utf-8")
    assert "| gcc | 2/6 |" in rendered
    assert "| clang | 6/6 | complete | NO_CHANGE | 0 (clean) |" in rendered
    report = json.loads((reports / "gcc.json").read_text())
    for row in report["libraries"]:
        expected = "not_comparable" if row["library"] in cpu else "NO_CHANGE"
        assert row["verdict"] == expected


def test_pack_baselines_cli_reports_invalid_archive(tmp_path):
    source = tmp_path / "input.zip"
    with ZipFile(source, "w"):
        pass
    target = tmp_path / "release.zip"

    result = CliRunner().invoke(pack_baselines_cmd, [str(target), str(source)])

    assert result.exit_code == 1
    assert "manifest.json" in result.output
    assert not target.exists()
