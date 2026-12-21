# SPDX-License-Identifier: Apache-2.0
"""Show why proving a missing provider requires more than a root ELF and header."""

from __future__ import annotations

import hashlib
import shutil
import subprocess
from pathlib import Path
from typing import Any

from abiforge.checkers.abicheck import CHECKER, snapshot, verify_release_evidence
from abiforge.model.config import Config
from abiforge.model.opkit import EditOp
from abiforge.model.seeds import Seed
from abiforge.run.harness import LinkSpec, build_library
from abiforge.run.linux_calibration import release_sections

_PROVIDER = "libabiforge-kdep.so"
_SYMBOL = "kdep_missing"
_IMPORT = "IMPORTED_SYMBOL_UNPROVIDED"
_UNRESOLVED = "RUNTIME_NEEDED_UNRESOLVED"


def _compile(directory: Path, source: str, *flags: str) -> None:
    subprocess.run(
        ["gcc", "-O2", "-g0", "-s", "-x", "c", "-", *flags],
        cwd=directory,
        input=source,
        text=True,
        check=True,
        timeout=30,
    )


def _release_hash(so: Path) -> str:
    release_sections(
        subprocess.check_output(["readelf", "-SW", so], text=True, timeout=30)
    )
    return hashlib.sha256(so.read_bytes()).hexdigest()


def replay(root: Path, op: EditOp, seed: Seed, cfg: Config) -> dict[str, Any]:
    """Keep the root and header fixed, vary only one DT_NEEDED provider.

    Use the operator's edited library as the baseline here. First satisfy
    its new import, then rerun the same linked client in each installation.
    """
    old = root / "old"
    providers = {
        "old": f"int {_SYMBOL}(int a){{return a;}}",
        "control": f"int {_SYMBOL}(int a){{volatile int x=a;return x;}}",
        "lost_export": "int unrelated(int a){return a;}",
        "unavailable": "",
    }
    hashes = {}
    for name, source in providers.items():
        folder = root / name
        folder.mkdir(parents=True)
        if source:
            _compile(
                folder,
                source,
                "-shared",
                "-fPIC",
                f"-Wl,-soname,{_PROVIDER}",
                "-o",
                _PROVIDER,
            )
            hashes[name] = _release_hash(folder / _PROVIDER)
    if hashes["old"] == hashes["control"]:
        raise ValueError("provider control is not a rebuild")

    lib = build_library(
        seed,
        cfg,
        old,
        op.edit(seed.roles),
        link=LinkSpec(flags=("-L{dir}", f"-l:{_PROVIDER}")),
    )
    subprocess.run(["strip", "--strip-all", lib.so], check=True, timeout=30)
    root_hash = _release_hash(lib.so)
    _compile(
        old,
        f'#include "{lib.header.name}"\nint main(void){{return kdep_use(41)!=42;}}',
        "-Wno-deprecated-declarations",
        "-L.",
        f"-l:{lib.so.name}",
        "-Wl,-rpath-link,.",
        "-o",
        "client",
    )

    installs: dict[str, Any] = {}
    baseline = {}
    for name in providers:
        folder = root / name
        so = folder / lib.so.name
        if folder != old:
            shutil.copyfile(lib.so, so)
            if _release_hash(so) != root_hash:
                raise ValueError("root changed with the provider")

        client = subprocess.run(
            [old / "client"],
            env={"LD_LIBRARY_PATH": str(folder), "LD_BIND_NOW": "1", "LC_ALL": "C"},
            capture_output=True,
            text=True,
            timeout=30,
        )
        expected = {
            "lost_export": f"undefined symbol: {_SYMBOL}",
            "unavailable": _PROVIDER,
        }.get(name)
        if expected is None:
            client.check_returncode()
        elif client.returncode <= 0 or expected not in client.stderr:
            raise ValueError(
                f"{name} did not fail at the loader as expected: {client.stderr}"
            )
        installs[name] = {"client_exit": client.returncode, "loader_error": expected}

        for follow in (False, True):
            snap = snapshot(
                so,
                lib.headers,
                version=name,
                is_cxx=False,
                backend=cfg.header_backend,
                gcc_options=lib.gcc_options,
                public_dump=True,
                follow_deps=follow,
            )
            verify_release_evidence(snap, cfg.header_backend)
            if folder == old:
                baseline[follow] = snap
                continue
            result = CHECKER.judge(baseline[follow], snap)
            claims = {
                (f.kind, f.symbol)
                for f in result.findings
                if f.kind in {_IMPORT, _UNRESOLVED} or f.impact == "BREAKING"
            }
            verdict, required = "NO_CHANGE", set()
            if follow and name == "lost_export":
                verdict, required = "BREAKING", {(_IMPORT, _SYMBOL)}
            if follow and name == "unavailable":
                verdict, required = "COMPATIBLE_WITH_RISK", {(_UNRESOLVED, _PROVIDER)}
            profile = "B+H+deps" if follow else "B+H"
            if (result.verdict, claims) != (verdict, required):
                raise ValueError(
                    f"{name} {profile}: {result.verdict}, {sorted(claims)}"
                )
            installs[name][profile] = {
                "verdict": result.verdict,
                "claims": sorted(claims),
            }

    return {
        "root_sha256": root_hash,
        "header_sha256": hashlib.sha256(lib.header.read_bytes()).hexdigest(),
        "provider_sha256": hashes,
        "installations": installs,
    }
