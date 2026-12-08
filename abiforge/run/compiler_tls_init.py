"""Replay the external C++ TLS initialization switch for frozen clients."""

from __future__ import annotations

import argparse
import hashlib
import json
import tempfile
from pathlib import Path
from typing import TYPE_CHECKING, Any

from elftools.elf.elffile import ELFFile
from elftools.elf.sections import SymbolTableSection

from abiforge.checkers.abicheck import CHECKER
from abiforge.model.compiler_tls_init import Profile, minimum_cover
from abiforge.run.compiler_option_interactions import (
    binary_snapshot,
    dynamic_symbols,
    native_gcc,
)
from abiforge.run.compiler_pic_pie import run_exit_client
from abiforge.run.single_factors import run

if TYPE_CHECKING:
    from abiforge.checkers.abicheck import AbiSnapshot

_LIBRARY = "libtls_init.so"
_DATA = "cpp_tls"
_HOOK = "_ZTH7cpp_tls"
_PROVIDER = """\
extern "C" int load_marker() { return 83; }
thread_local int cpp_tls = INITIALIZER;
extern "C" int own_tls() { return cpp_tls; }
"""
_CLIENT = """\
extern thread_local int cpp_tls;
extern "C" int own_tls();
int main() {
    const int before = cpp_tls;
    const int provider = own_tls();
    if (provider != 83) return 99;
    return before == 83 ? 83 : before == 0 ? 2 : 98;
}
"""


def _sha(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _build_provider(
    work: Path, cc: str, profile: Profile
) -> tuple[Path, dict[str, Any]]:
    work.mkdir(parents=True)
    library = work / _LIBRARY
    source = _PROVIDER.replace(
        "INITIALIZER", "load_marker()" if profile.dynamic else "83"
    )
    proc = run(
        [
            cc,
            "-shared",
            "-fPIC",
            "-O2",
            *profile.provider_flags,
            "-Wl,--build-id=none",
            f"-Wl,-soname,{_LIBRARY}",
            "-x",
            "c++",
            "-",
            "-o",
            library,
        ],
        work,
        source,
    )
    exports = dynamic_symbols(library, "--defined-only")
    expected = {_DATA, "load_marker", "own_tls"}
    if profile.dynamic:
        expected.add(_HOOK)
    if proc.stdout or proc.stderr or exports.keys() != expected:
        raise ValueError(
            f"{library}: unexpected build output {proc} or exports {exports}"
        )
    with library.open("rb") as stream:
        elf = ELFFile(stream)
        symtab = elf.get_section_by_name(".dynsym")
        if not isinstance(symtab, SymbolTableSection):
            raise ValueError(f"{library}: missing dynamic symbol table")
        entries = symtab.get_symbol_by_name(_DATA) or []
        if len(entries) != 1:
            raise ValueError(f"{library}: expected one dynamic TLS symbol")
        (symbol,) = entries
        section = elf.get_section(symbol["st_shndx"]).name
        if symbol["st_info"]["type"] != "STT_TLS" or section != (
            ".tbss" if profile.dynamic else ".tdata"
        ):
            raise ValueError(f"{library}: unexpected storage for {_DATA}: {section}")
    return library, {
        "sha256": _sha(library),
        "exports": sorted(exports),
        "tls_section": section,
    }


def _freeze_client(
    work: Path, cc: str, baseline: Path, profile: Profile
) -> tuple[Path, dict[str, Any]]:
    work.mkdir(parents=True)
    obj = work / "client.o"
    exe = work / "client"
    compile_result = run(
        [cc, "-O2", *profile.client_flags, "-x", "c++", "-c", "-", "-o", obj],
        work,
        _CLIENT,
    )
    link_result = run([cc, "-Wl,--build-id=none", obj, baseline, "-o", exe], work)
    if any(p.stdout or p.stderr for p in (compile_result, link_result)):
        raise ValueError(f"{profile.name}: unexpected client build diagnostics")
    imports = dynamic_symbols(exe, "--undefined-only")
    hook = imports.get(_HOOK)
    if not {_DATA, "own_tls"} <= imports.keys() or (
        hook != (["w"] if profile.client_uses_hook else None)
    ):
        raise ValueError(f"{profile.name}: unexpected frozen imports {imports}")
    control = run_exit_client(
        exe, baseline.parent, 83 if profile.client_uses_hook else 2
    )
    return exe, {
        "object_sha256": _sha(obj),
        "sha256": _sha(exe),
        "weak_initializer_import": hook is not None,
        "dynamic_control_exit": control,
    }


def _compare(
    baselines: dict[bool, AbiSnapshot], library: Path, dynamic: bool
) -> dict[str, Any]:
    current = binary_snapshot(library, "new")
    observations = {}
    for old_dynamic, old in baselines.items():
        result = CHECKER.judge(old, current)
        actual = sorted((finding.kind, finding.symbol) for finding in result.findings)
        if old_dynamic == dynamic:
            expected, verdict = [], "NO_CHANGE"
        elif dynamic:
            expected, verdict = [("FUNC_ADDED", _HOOK)], "COMPATIBLE"
        else:
            expected = [
                ("FUNC_REMOVED_ELF_ONLY", _HOOK),
                ("SONAME_BUMP_RECOMMENDED", "DT_SONAME"),
            ]
            verdict = "BREAKING"
        if (result.verdict, actual) != (verdict, expected):
            raise ValueError(
                f"{library}: unexpected ABI result from old dynamic={old_dynamic}: {result}"
            )
        observations["dynamic" if old_dynamic else "constant"] = {
            "verdict": result.verdict,
            "findings": actual,
        }
    return observations


def replay(work: Path, cc: str = "g++", *, compact: bool = False) -> dict[str, Any]:
    cc, compiler, target = native_gcc(cc)
    work = work.resolve()
    constant, _ = _build_provider(
        work / "baseline" / "constant", cc, Profile(False, (), ())
    )
    dynamic, _ = _build_provider(
        work / "baseline" / "dynamic", cc, Profile(True, (), ())
    )
    baselines = {
        False: binary_snapshot(constant, "old"),
        True: binary_snapshot(dynamic, "old"),
    }
    cover = minimum_cover()
    reps = tuple(dict.fromkeys(cover.values()))
    profiles = reps if compact else cover
    clients: dict[tuple[str, ...], tuple[Path, dict[str, Any]]] = {}
    providers: dict[tuple[bool, tuple[str, ...]], tuple[Path, dict[str, Any]]] = {}
    rows = {}
    for profile in profiles:
        if profile.client_flags not in clients:
            directory = work / "clients" / str(len(clients))
            clients[profile.client_flags] = _freeze_client(
                directory, cc, dynamic, profile
            )
        key = profile.dynamic, profile.provider_flags
        if key not in providers:
            directory = work / "providers" / str(len(providers))
            library, provider = _build_provider(directory, cc, profile)
            providers[key] = (
                library,
                {**provider, "checker": _compare(baselines, library, profile.dynamic)},
            )
        exe, client = clients[profile.client_flags]
        library, provider = providers[key]
        expected_exit = 2 if profile.dynamic and not profile.client_uses_hook else 83
        rows[profile.name] = {
            "flags": profile.flags,
            "provider_flags": profile.provider_flags,
            "client_flags": profile.client_flags,
            "observation": {
                "provider": provider,
                "client": {
                    **client,
                    "replacement_exit": run_exit_client(
                        exe, library.parent, expected_exit
                    ),
                },
            },
        }
    for profile in profiles:
        rep = cover[profile]
        if rows[profile.name]["observation"] != rows[rep.name]["observation"]:
            raise ValueError(
                f"{profile.name}: TLS initializer observation differs from {rep.name}"
            )
    if len(
        {json.dumps(rows[rep.name]["observation"], sort_keys=True) for rep in reps}
    ) != len(reps):
        raise ValueError(
            "two TLS initializer representatives produce identical observations"
        )
    return {
        "compiler": compiler,
        "target": target,
        "mode": "compact" if compact else "reference",
        "rows": rows,
        "certificate": {
            "profile_to_representative": {
                profile.name: rep.name for profile, rep in cover.items()
            },
            "minimum_replacements": len(reps),
        },
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path)
    parser.add_argument("--cc", default="g++")
    parser.add_argument("--compact", action="store_true")
    args = parser.parse_args()
    with tempfile.TemporaryDirectory() as tmp:
        receipt = replay(Path(tmp), args.cc, compact=args.compact)
    args.output.write_text(json.dumps(receipt, indent=2) + "\n")


if __name__ == "__main__":
    main()
