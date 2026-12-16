# SPDX-License-Identifier: Apache-2.0
"""Replay the archived Intel Windows header scopes with the installed MSVC toolset."""

from __future__ import annotations

import argparse
import base64
import gzip
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import tarfile
import urllib.parse
import urllib.request
from collections import defaultdict
from pathlib import Path
from typing import Any

from windows_replay_scope import LEDGER, scopes

from abiforge.run.pypi_constraint_probe import Wheel, materialize_headers
from abiforge.run.pypi_wheel_ranges import validate_wheel_origin

HERE = Path(__file__).resolve().parent
WHEELS = HERE / "toolchains/windows-replay-wheels.json"
CPYTHON = {
    "27": (
        "2.7.18",
        "aa3822dc1615ccaf88352f1c4f2e5687d708be9a45c4c1c93cec64ee123dbec7",
    ),
    "36": (
        "3.6.15",
        "4bd039a54a9d8b169a5dbdfbc1de75f746c24765d2246dc78ee49797d21fb358",
    ),
    "37": (
        "3.7.17",
        "a45db8cde5f53dde1a084d49f04fe1d496f98e6b8aa7b12a0a94a26a3e3f65b3",
    ),
    "39": (
        "3.9.23",
        "abd2b58174149d02c99f481173bc9ea61b144ecd674bd01f2313d07e16316f0c",
    ),
    "310": (
        "3.10.18",
        "c814ea19c92bd3bf7afc7aeaf5cf39df670fc277f4e3581a64d9341a47722d52",
    ),
    "311": (
        "3.11.13",
        "43a6982a2f277463384851a0530f15eafeefff4bc6be3569506dd7b46757d370",
    ),
    "312": (
        "3.12.10",
        "6909b15f0363a203a30c8c84ec411d70d263e6ac5b52db4bc06fa86d2649ba8e",
    ),
    "313": (
        "3.13.5",
        "f313a2f32818c35d95814455311cc3f1e1e09c81b7d00a814f325048404c02eb",
    ),
    "314": (
        "3.14.0",
        "703f51b3c79eeb0c31c044de10c0bdf3e45db86c495e13f735cd3afa01f650ab",
    ),
}
SIDES = ("old", "new")
LIBFABRIC_UIO = (
    "https://raw.githubusercontent.com/ofiwg/libfabric/"
    "5de2d6a2df83595bcc38531cb91bf59495559495/include/windows/sys/uio.h",
    "a8d6ba33a88a025a045fed89ad71bbb1175c1938fee09ca99aba980dc1433fd6",
)
DPNP_TABLE = "dpnp/backend/include/dpnp_gen_1arg_1type_tbl.hpp"
ONEDPL_FPGA_HEADER = "parallel_backend_sycl_fpga.h"
DAAL_INTERNAL_HEADERS = {
    "algorithms/algorithm_base_mode.h",
    "algorithms/algorithm_base_mode_impl.h",
    "algorithms/classifier/classifier_training_online.h",
    "algorithms/linear_model/linear_model_training_online.h",
    "algorithms/moments/low_order_moments_distributed.h",
    "algorithms/regression/regression_training_online.h",
    "data_management/data/factory.h",
    "data_management/data_source/internal/csv_feature_utils.h",
    "data_management/data_source/modifiers/csv/internal/engine.h",
    "data_management/data_source/modifiers/internal/engine.h",
    "data_management/features/identifiers.h",
    "data_management/features/internal/helpers.h",
    "data_management/features/internal/identifiers_impl.h",
    "data_management/features/shortcuts.h",
    "services/internal/dynamic_lib_helper.h",
    "services/internal/status_to_error_id.h",
}
DLFCN = (
    "https://raw.githubusercontent.com/dlfcn-win32/dlfcn-win32/v1.4.2/src/dlfcn.h",
    "11ae64ee5746af8eb1872c292222f865d0ca25fff33868aacd6b5629c2c2b766",
)


def rows() -> list[dict]:
    with gzip.open(LEDGER, "rt", encoding="utf-8") as stream:
        return list(map(json.loads, stream))


def python_tag(row: dict) -> str | None:
    tag = re.search(r"-cp(\d+)-", row["old"])
    return tag[1] if tag else None


def profile(row: dict) -> str:
    project = row["project"]
    if project in {"dpctl", "dpnp"}:
        return f"{project}-{python_tag(row)}"
    if project == "daal-include":
        return "daal"
    if project in {"onedpl-devel", "intel-sycl-rt", "onednn-devel-cpu-dpcpp-gpu-dpcpp"}:
        return "sycl-libraries"
    if project in {"intel-numpy", "mkl-random"}:
        return "cpu-python"
    return "cpu-libraries"


def wheel(row: dict, side: str) -> Wheel:
    return Wheel(row[side], row["wheel_urls"][side], row["wheel_sha256"][side])


def download(url: str, destination: Path, digest: str) -> None:
    if urllib.parse.urlsplit(url).scheme != "https":
        raise ValueError(f"Expected an HTTPS dependency URL for {destination.name}")
    if not destination.is_file():
        partial = destination.with_suffix(destination.suffix + ".part")
        with (
            urllib.request.urlopen(url, timeout=120) as reader,  # nosec B310
            partial.open("wb") as stream,
        ):
            shutil.copyfileobj(reader, stream)
        with partial.open("rb") as stream:
            if hashlib.file_digest(stream, "sha256").hexdigest() != digest:
                raise ValueError(f"SHA-256 mismatch for {destination.name}")
        partial.replace(destination)


def cpython_headers(work: Path, tag: str) -> list[Path]:
    version, digest = CPYTHON[tag]
    root = work / f"cpython-{version}"
    if not root.is_dir():
        url = f"https://codeload.github.com/python/cpython/tar.gz/refs/tags/v{version}"
        archive = work / f"cpython-{version}.tar.gz"
        download(url, archive, digest)
        with tarfile.open(archive) as stream:
            for directory in ("Include", "PC"):
                selected = [
                    member
                    for member in stream.getmembers()
                    if member.name.startswith(f"{root.name}/{directory}/")
                    and member.isfile()
                    and member.name.endswith((".h", ".h.in"))
                ]
                stream.extractall(work, selected, filter="data")
    config = root / "PC" / "pyconfig.h"
    if not config.exists():
        # PCbuild generates this file from the template for the regular ABI.
        shutil.copyfile(config.with_suffix(".h.in"), config)
    return [root / "PC", root / "Include"]


class Dependencies:
    def __init__(self, all_rows: list[dict], work: Path) -> None:
        self.all_rows = all_rows
        self.work = work
        self.pinned = {
            key: Wheel(**item) for key, item in json.loads(WHEELS.read_bytes()).items()
        }
        self.used: dict[str, str] = {}
        self.support: dict[str, dict[str, str]] = {}
        self.wheel_dir = work / "wheels"
        self.wheel_dir.mkdir(exist_ok=True)

    def fetch(self, item: Wheel) -> None:
        validate_wheel_origin(item.url)
        download(item.url, self.wheel_dir / item.filename, item.sha256)

    def headers(self, item: Wheel) -> Path:
        root = self.work / item.filename
        if not root.exists():
            self.fetch(item)
            materialize_headers(item, self.wheel_dir, root)
        self.used[item.filename] = item.sha256
        return root

    def include(self, key: str, header: str) -> Path:
        (path,) = list(self.headers(self.pinned[key]).rglob(header))
        return path.parent

    def dpctl(self, tag: str, side: str) -> Path:
        (row,) = [
            row
            for row in self.all_rows
            if row["project"] == "dpctl"
            and (
                row.get("target_constraint_blockers")
                or row.get("windows_replay_baseline")
            )
            and python_tag(row) == tag
        ]
        return self.headers(wheel(row, side)) / "dpctl" / "include"

    def options(self, row: dict) -> list[str]:
        project = row["project"]
        tag = python_tag(row)
        result = []
        if tag and project in {"dpctl", "dpnp", "intel-numpy", "mkl-random"}:
            result.extend(
                f"--include={path}" for path in cpython_headers(self.work, tag)
            )
        if project in {"dpctl", "dpnp"}:
            version = "3.0.2" if tag == "314" else "2.13.6"
            path = self.include(f"pybind11-{version}", "pybind11.h").parent
            result.append(f"--include={path}")
        if project == "dpnp" and tag:
            for side in SIDES:
                # The previous cp39 observation used 0.21.0 on both releases.
                include = self.dpctl(tag, "new" if tag == "39" else side)
                for path in (include, include / "syclinterface"):
                    result.append(f"--{side}-compiler-option=-I{path}")
        if project == "daal-include":
            result.extend(
                f"--wheel-include=.data/data/Library/include{suffix}"
                for suffix in ("", "/dal")
            )
            result.append(f"--include={self.include('impi-devel', 'mpi.h')}")
            result.append(f"--include={self.include('pyarrow', 'table.h').parent}")
            header = self.work / "dlfcn.h"
            download(DLFCN[0], header, DLFCN[1])
            self.support["dlfcn.h"] = {"url": DLFCN[0], "sha256": DLFCN[1]}
            result.append(f"--include={header.parent}")
        if project == "mkl-random":
            result.append(f"--include={self.include('numpy', 'npy_common.h').parent}")
            result.append(f"--include={self.include('mkl-include', 'mkl_vsl.h')}")
        if project == "intel-numpy":
            result.append("--compiler-option=-Wno-register")
        if project == "onedpl-devel":
            (tbb,) = [
                item
                for item in self.all_rows
                if item["project"] == "tbb-devel"
                and item["new"].endswith("2023.2.0-py3-none-win_amd64.whl")
            ]
            root = self.headers(wheel(tbb, "new"))
            result.append(f"--include={root / '.data/data/Library/include'}")
        if project == "modified-libfabric":
            include = self.work / "libfabric-windows"
            header = include / "sys" / "uio.h"
            header.parent.mkdir(parents=True, exist_ok=True)
            url, digest = LIBFABRIC_UIO
            download(url, header, digest)
            self.support["sys/uio.h"] = {"url": url, "sha256": digest}
            result.append(f"--include={include}")
        return result

    def dpnp_table_prelude(self, row: dict) -> str | None:
        if row["project"] != "dpnp" or python_tag(row) != "39":
            return None
        interface = (
            self.headers(wheel(row, "old")) / "dpnp/backend/include/dpnp_iface.hpp"
        )
        source = interface.read_bytes()
        text = source.decode()
        macro = text[text.index("#define MACRO_1ARG_1TYPE_OP(") :]
        body, separator, _ = macro.partition("#include <dpnp_gen_1arg_1type_tbl.hpp>")
        if not separator or not body.rstrip().endswith(");"):
            raise ValueError(
                "Cannot recover the DPNP table macro from its shipped caller"
            )
        prelude = self.work / "dpnp-table-context.hpp"
        prelude.write_text(
            "#include <sys/types.h>\n#include <dpnp_iface.hpp>\n" + body,
            encoding="utf-8",
            newline="\n",
        )
        self.support[prelude.name] = {
            "sha256": hashlib.sha256(prelude.read_bytes()).hexdigest(),
            "source_sha256": hashlib.sha256(source).hexdigest(),
        }
        return str(prelude)


def _dpctl_prelude(entry: str) -> tuple[str, ...]:
    if entry.startswith("dpctl/include/dpctl/"):
        return ("dpctl_capi.h",)
    if entry.rsplit("/", 1)[-1] in {
        "isfinite.hpp",
        "isinf.hpp",
        "isnan.hpp",
        "logical_not.hpp",
        "signbit.hpp",
    }:
        return ("kernels/elementwise_functions/common.hpp",)
    return ()


def _daal_cpu_prelude(entry: str, previous: object) -> tuple[str, ...]:
    daal_header = entry.partition("/include/dal/")[2]
    if daal_header == "data_management/data/arrow_numeric_table.h":
        return ("arrow/api.h", "daal.h")
    if daal_header in DAAL_INTERNAL_HEADERS or "umbrella" in str(previous):
        return ("daal.h",)
    return ()


def _dpnp_prelude(entry: str, table_prelude: str | None) -> tuple[str, ...]:
    if entry.endswith("_usmarray_api.h"):
        return ("dpctl_sycl_types.h",)
    if entry.endswith(("dpnp_iface_random.hpp", "dpnp_iface_fptr.hpp")):
        return ("sys/types.h", "dpnp_iface.hpp")
    if entry == DPNP_TABLE and table_prelude:
        return (table_prelude,)
    return ()


def prelude(
    project: str,
    entry: str,
    previous: object,
    phase: str,
    table_prelude: str | None,
) -> tuple[str, ...]:
    match project:
        case "dpctl":
            return _dpctl_prelude(entry)
        case "dpnp":
            return _dpnp_prelude(entry, table_prelude)
        case "daal-include" if phase == "cpu":
            return _daal_cpu_prelude(entry, previous)
        case "intel-numpy" if entry.endswith("/ufuncobject.h"):
            return ("numpy/ndarraytypes.h",)
        case "intel-sycl-rt" if not entry.endswith(("version.hpp", "sycl.hpp")):
            return ("sycl/sycl.hpp",)
        case "tbb-devel" if not entry.endswith(".cppm"):
            return ("oneapi/tbb.h",)
        case "onedpl-devel":
            owner = ("oneapi/dpl/execution", "oneapi/dpl/algorithm")
            if entry.endswith("/radix_sort_submitters.h"):
                return (
                    *owner,
                    "oneapi/dpl/experimental/kt/internal/radix_sort_utils.h",
                )
            return owner
        case _:
            return ()


def replay_scope(
    row: dict,
    scope: str,
    target: dict,
    args: argparse.Namespace,
    dep_options: list[str],
    directory: Path,
    wheel_dir: Path,
    table_prelude: str | None,
) -> dict[str, Any]:
    phase = scope.partition("/")[0]
    compiler = args.clang if phase == "cpu" else args.dpcpp
    if not compiler:
        raise ValueError(f"provide the compiler for {scope}")
    blocked = target["blocked_entries"]
    selected = set(blocked) | set(target["covered_entries"])
    if args.group == "onedpl-fpga-retry":
        selected = {
            entry for entry in selected if entry.endswith("/" + ONEDPL_FPGA_HEADER)
        }
    elif args.group.endswith("-retry"):
        selected &= set(row["changed_header_constraint_coverage"][scope]["pending"])
    plan = directory / "plan.jsonl"
    directory.mkdir(parents=True, exist_ok=True)
    plan.write_text(
        json.dumps(
            {
                "project": row["project"],
                "tags": row["tags"],
                **{
                    side: {
                        "filename": row[side],
                        "url": row["wheel_urls"][side],
                        "sha256": row["wheel_sha256"][side],
                    }
                    for side in SIDES
                },
                "changed_headers": sorted(selected),
                "candidate_headers": {},
                "status": "changed_headers",
            }
        )
        + "\n",
        encoding="utf-8",
    )
    groups: dict[tuple[str, ...], list[str]] = defaultdict(list)
    for entry in sorted(selected):
        context = prelude(
            row["project"], entry, blocked.get(entry), phase, table_prelude
        )
        groups[context].append(entry)
    options = list(dep_options)
    if args.group == "onedpl-fpga-retry":
        options.extend(
            (
                "--compiler-option=-fintelfpga",
                "--compiler-option=-DONEDPL_FPGA_DEVICE=1",
            )
        )
        if phase == "host":
            options.append("--legacy-sycl-host")
    if row["project"] == "daal-include" and phase != "cpu":
        options.append("--compiler-option=-DONEDAL_DATA_PARALLEL")
    evidence = {}
    findings: dict[str, dict] = {}
    diagnostics = {}
    ast_diagnostics = {}
    provenances = []
    for index, (headers, entries) in enumerate(groups.items()):
        out = directory / str(index)
        command = [
            sys.executable,
            "-m",
            "abiforge.run.pypi_constraint_probe",
            str(plan),
            "--platform",
            "win_amd64",
            "--frontend",
            phase,
            "--compiler",
            compiler,
            "--standard",
            target["standard"],
            "--language",
            "c" if target["standard"] == "c11" else "c++",
            "--out",
            str(out),
            "--wheel-dir",
            str(wheel_dir),
            "--compare-constraints",
            "--constraint-report-only",
            "--capture-one-sided-constraints",
            "--split-failed-batches",
            "--comparison-batch-size",
            "4",
            "--comparison-timeout",
            "450",
            "--workers",
            "2",
            *options,
            *(
                f"--compiler-option={x}"
                for header in headers
                for x in ("-include", header)
            ),
            *(f"--header={entry}" for entry in entries),
        ]
        subprocess.run(command, check=True)
        path = out / "receipts.jsonl"
        data = path.read_bytes()
        receipt = json.loads(data)
        provenances.append(
            {
                "sha256": hashlib.sha256(data).hexdigest(),
                "preinclude": list(headers),
                "compiler": receipt["probe_compiler"]
                .get("version", "")
                .splitlines()[:3],
            }
        )
        evidence.update(receipt["constraint_coverage"]["entries"])
        for entry, sides in receipt["probes"].items():
            if entry not in evidence:
                diagnostics[entry] = {
                    side: probe.get(
                        "primary_diagnostic", probe.get("error", probe["status"])
                    )
                    for side, probe in sides.items()
                }
        comparison = receipt["constraint_comparison"]
        for batch in comparison.get("batches", [comparison]):
            if batch.get("status") not in {"reported", "no_jointly_compiled_headers"}:
                details = {
                    side: {
                        key: step.get(key)
                        for key in ("exit", "stderr_tail", "timed_out")
                    }
                    for side, step in batch.get("dumps", {}).items()
                }
                for entry in batch.get("entries", ()):
                    ast_diagnostics[entry] = {
                        "status": batch["status"],
                        "steps": details,
                    }
            for finding in batch.get("constraint_findings", ()):
                findings[json.dumps(finding, sort_keys=True)] = finding
    return {
        "selection": sorted(selected),
        "entries": evidence,
        "pending": sorted(selected - evidence.keys()),
        "required": len(selected),
        "diagnostics": diagnostics,
        "ast_diagnostics": ast_diagnostics,
        "findings": list(findings.values()),
        "receipts": provenances,
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("group")
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--clang", default="clang++")
    parser.add_argument("--dpcpp")
    parser.add_argument("--frontend", choices=("cpu", "host", "device"))
    args = parser.parse_args()
    all_rows = rows()
    selected = [
        r
        for r in all_rows
        if (r.get("target_constraint_blockers") or r.get("windows_replay_baseline"))
        and (
            profile(r) == args.group
            or (args.group == "cpu-numpy" and r["project"] == "intel-numpy")
            or (args.group == "onedpl" and r["project"] == "onedpl-devel")
            or (args.group == "onedpl-fpga-retry" and r["project"] == "onedpl-devel")
            or (args.group == "daal-retry" and r["project"] == "daal-include")
            or (args.group == "dpctl-39-retry" and profile(r) == "dpctl-39")
        )
    ]
    if not selected:
        parser.error(f"unknown Windows replay group {args.group}")
    if args.frontend and not any(
        scope.partition("/")[0] == args.frontend
        for row in selected
        for scope in scopes(row)
    ):
        parser.error(f"{args.group} has no {args.frontend} scope")
    args.out = args.out.resolve()
    dep_root = args.out / "dependencies"
    dep_root.mkdir(parents=True, exist_ok=True)
    deps = Dependencies(all_rows, dep_root)
    context = {
        name: os.environ.get(name)
        for name in ("VCToolsVersion", "WindowsSDKVersion", "ImageVersion")
    }
    result = []
    for index, row in enumerate(selected):
        deps.used.clear()
        deps.support.clear()
        for side in SIDES:
            deps.fetch(wheel(row, side))
        options = deps.options(row)
        table_prelude = deps.dpnp_table_prelude(row)
        record = {
            "old": row["old"],
            "new": row["new"],
            "toolchain": context,
            "wheel_sha256": row["wheel_sha256"],
            "dependency_wheels": dict(deps.used),
            "support_headers": dict(deps.support),
            "scopes": {},
        }
        result.append(record)
        for scope, target in scopes(row).items():
            if args.frontend and scope.partition("/")[0] != args.frontend:
                continue
            print(f"{row['old']} {scope}", flush=True)
            record["scopes"][scope] = replay_scope(
                row,
                scope,
                target,
                args,
                options,
                args.out / str(index) / scope.replace("/", "-"),
                deps.wheel_dir,
                table_prelude,
            )
            payload = json.dumps(result, sort_keys=True, separators=(",", ":")).encode()
            (args.out / "evidence.json").write_bytes(payload)
    # Emit an alternate transport for environments where the Actions artifact CDN
    # cannot be reached. This contains machine results, never compiler headers.
    encoded = base64.b64encode(gzip.compress(payload, mtime=0)).decode()
    for offset in range(0, len(encoded), 1800):
        print(f"WINDOWS_REPLAY:{encoded[offset : offset + 1800]}")


if __name__ == "__main__":
    main()
