"""Prove the x86-64 GCC TLS matrix through ELF, clients, and ABI findings."""

from __future__ import annotations

import argparse
import hashlib
import json
import re
import subprocess
import tempfile
from pathlib import Path
from typing import TYPE_CHECKING, Any

from elftools.elf.descriptions import describe_reloc_type
from elftools.elf.dynamic import DynamicSection
from elftools.elf.elffile import ELFFile
from elftools.elf.relocation import RelocationSection
from elftools.elf.sections import SymbolTableSection

from abiforge.checkers.abicheck import CHECKER
from abiforge.model.compiler_tls import Profile, minimum_cover
from abiforge.run.compiler_option_interactions import (
    binary_snapshot,
    dynamic_symbols,
    native_gcc,
)
from abiforge.run.compiler_pic_pie import run_exit_client, symbol_relocations
from abiforge.run.single_factors import run

if TYPE_CHECKING:
    from abiforge.checkers.abicheck import AbiSnapshot

_STARTUP_LIBRARY = "libtls_fixture.so"
_LATE_LIBRARY = "liblate_tls_fixture.so"
_STARTUP_SOURCE = """\
extern "C" {
__thread int public_tls = 7;
}
static __thread int private_tls = 3;
extern "C" int dep_probe(int n) {
    public_tls += n;
    private_tls += n * 2;
    return public_tls + private_tls;
}
"""
_LATE_SOURCE = """\
extern "C" {
__thread unsigned char late_tls[32768] = {17};
int dep_probe(unsigned int n) {
    return late_tls[n % sizeof(late_tls)];
}
}
"""
_CLIENT = """\
#include <array>
#include <barrier>
#include <thread>

extern "C" {
extern __thread int public_tls;
int dep_probe(int);
}
int main() {
    std::array<bool, 2> passed{};
    std::array<int*, 2> address{};
    std::barrier synchronized{3};
    auto task = [&](int id) {
        address[id] = &public_tls;
        passed[id] = public_tls == 7 && dep_probe(id + 1) == 13 + 3 * id &&
            public_tls == 8 + id;
        synchronized.arrive_and_wait();
        synchronized.arrive_and_wait();
    };
    std::thread left(task, 0), right(task, 1);
    synchronized.arrive_and_wait();
    bool pass = address[0] != address[1] && address[0] != &public_tls &&
        address[1] != &public_tls && passed[0] && passed[1] && public_tls == 7 &&
        dep_probe(5) == 25 && public_tls == 12;
    synchronized.arrive_and_wait();
    left.join();
    right.join();
    return pass ? 61 : 99;
}
"""
_LOADER = """\
#include <dlfcn.h>
#include <cstdio>
int main(int argc, char** argv) {
    if (argc != 2) return 99;
    void* module = dlopen(argv[1], RTLD_NOW | RTLD_LOCAL);
    if (!module) {
        std::puts(dlerror());
        return 2;
    }
    auto probe = reinterpret_cast<int(*)(unsigned int)>(dlsym(module, "dep_probe"));
    if (!probe) return 99;
    int result = probe(0) == 17 && probe(32767) == 0 ? 17 : 98;
    dlclose(module);
    return result;
}
"""
_OBJECT_TLS_RELOCS = {
    "TLSGD",
    "TLSLD",
    "DTPOFF32",
    "GOTTPOFF",
    "TPOFF32",
    "GOTPC32_TLSDESC",
    "TLSDESC_CALL",
}
_DSO_TLS_RELOCS = {"DTPMOD64", "DTPOFF64", "TPOFF64", "TLSDESC"}
_RESOLVER_REMOVED = [
    ("IMPORTED_SYMBOL_REMOVED", "__tls_get_addr"),
    ("NEEDED_REMOVED", "DT_NEEDED"),
    ("SYMBOL_VERSION_REQUIRED_REMOVED", "GLIBC_2.3"),
]
_NO_STATIC_SPACE = "cannot allocate memory in static TLS block"
_DF_STATIC_TLS = 0x10


def _sha(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _tls_relocations(elf: ELFFile, types: set[str]) -> list[str]:
    return sorted(
        {
            describe_reloc_type(reloc["r_info_type"], elf).removeprefix("R_X86_64_")
            for section in elf.iter_sections()
            if isinstance(section, RelocationSection)
            for reloc in section.iter_relocations()
        }
        & types
    )


def _inspect_object(path: Path, profile: Profile, *, late: bool) -> dict[str, Any]:
    symbols = ("late_tls",) if late else ("public_tls", "_ZL11private_tls")
    with path.open("rb") as stream:
        elf = ELFFile(stream)
        references = {symbol: symbol_relocations(elf, symbol) for symbol in symbols}
        actual_types = _tls_relocations(elf, _OBJECT_TLS_RELOCS)
    if tuple(actual_types) != profile.relocation_types(late=late) or not all(
        references.values()
    ):
        raise ValueError(
            f"{profile.name}: unexpected TLS relocations {actual_types} {references}"
        )
    disassembly = run(
        ["objdump", "-dw", "--no-show-raw-insn", path], path.parent
    ).stdout
    segment_refs = [
        line.partition(":")[2].strip()
        for line in disassembly.splitlines()
        if "%fs:" in line
    ]
    if late:
        segment_form = "resolver"
        if segment_refs:
            segment_form = (
                "indexed"
                if re.search(r"%fs:(?:0x0)?\(", segment_refs[0])
                else "thread-pointer"
            )
        if len(segment_refs) > 1 or segment_form != profile.late_segment_access:
            raise ValueError(
                f"{profile.name}: unexpected late TLS segment access {segment_refs}"
            )
    return {
        "sha256": _sha(path),
        "relocations": references,
        "segment_refs": segment_refs,
    }


def _compile(
    work: Path, cc: str, profile: Profile, *, late: bool
) -> tuple[Path, dict[str, Any]]:
    work.mkdir(parents=True)
    obj = work / "provider.o"
    source = _LATE_SOURCE if late else _STARTUP_SOURCE
    proc = run(
        [cc, "-O2", "-fPIC", *profile.flags, "-x", "c++", "-c", "-", "-o", obj],
        work,
        source,
    )
    if proc.stdout or proc.stderr:
        raise ValueError(f"{profile.name}: unexpected compile diagnostics {proc}")
    return obj, _inspect_object(obj, profile, late=late)


def _inspect_shared(library: Path, profile: Profile, *, late: bool) -> dict[str, Any]:
    name, size, segment_size = (
        ("late_tls", 32768, 32768) if late else ("public_tls", 4, 8)
    )
    with library.open("rb") as stream:
        elf = ELFFile(stream)
        symbols = elf.get_section_by_name(".dynsym")
        dynamic = elf.get_section_by_name(".dynamic")
        if not isinstance(symbols, SymbolTableSection) or not isinstance(
            dynamic, DynamicSection
        ):
            raise ValueError(f"{library}: missing dynamic metadata")
        exports = {
            sym.name: (sym["st_info"]["type"], sym["st_size"])
            for sym in symbols.iter_symbols()
            if sym["st_shndx"] != "SHN_UNDEF"
        }
        segments = [
            segment["p_memsz"]
            for segment in elf.iter_segments()
            if segment["p_type"] == "PT_TLS"
        ]
        static = any(
            bool(tag["d_val"] & _DF_STATIC_TLS) for tag in dynamic.iter_tags("DT_FLAGS")
        )
        tls_relocs = _tls_relocations(elf, _DSO_TLS_RELOCS)
    if (
        exports.keys() != {name, "dep_probe"}
        or exports[name] != ("STT_TLS", size)
        or exports["dep_probe"][0] != "STT_FUNC"
        or segments != [segment_size]
        or static != (profile.model == "initial-exec")
        or tuple(tls_relocs) != profile.linked_relocation_types
    ):
        raise ValueError(
            f"{profile.name}: unexpected TLS ELF metadata {exports}, {segments}, {static}, {tls_relocs}"
        )
    return {
        "sha256": _sha(library),
        "tls_export": name,
        "tls_export_size": size,
        "tls_segment_size": segment_size,
        "static_tls": static,
        "relocations": tls_relocs,
    }


def _link(
    work: Path, cc: str, obj: Path, profile: Profile, *, late: bool
) -> tuple[Path | None, dict[str, Any]]:
    work.mkdir(parents=True)
    soname = _LATE_LIBRARY if late else _STARTUP_LIBRARY
    lib = work / soname
    proc = run(
        [cc, "-shared", "-Wl,--build-id=none", f"-Wl,-soname,{soname}", obj, "-o", lib],
        work,
        check=False,
    )
    if not profile.builds_shared_library:
        if (
            proc.returncode != 1
            or proc.stdout
            or lib.exists()
            or "R_X86_64_TPOFF32" not in proc.stderr
            or not re.search(
                r"can ?not be used when making a shared object", proc.stderr
            )
        ):
            raise ValueError(f"{profile.name}: unexpected shared link rejection {proc}")
        return None, {
            "exit": proc.returncode,
            "rejected_relocation": "R_X86_64_TPOFF32",
        }
    if proc.returncode or proc.stdout or proc.stderr or not lib.is_file():
        raise ValueError(f"{profile.name}: unexpected shared link result {proc}")
    return lib, {"exit": proc.returncode, **_inspect_shared(lib, profile, late=late)}


def _check_abi(old: AbiSnapshot, library: Path, profile: Profile) -> dict[str, Any]:
    result = CHECKER.judge(old, binary_snapshot(library, "new"))
    actual = sorted((finding.kind, finding.symbol) for finding in result.findings)
    expected: list[tuple[str, str]] = []
    verdict = "NO_CHANGE"
    if profile.model == "initial-exec":
        expected = sorted(
            (*_RESOLVER_REMOVED, ("STATIC_TLS_INTRODUCED", "DF_STATIC_TLS"))
        )
        verdict = "COMPATIBLE_WITH_RISK"
    elif profile.dialect == "gnu2":
        expected = _RESOLVER_REMOVED
        verdict = "COMPATIBLE"
    if (result.verdict, actual) != (verdict, expected):
        raise ValueError(f"{profile.name}: unexpected checker result {result}")
    return {"verdict": result.verdict, "findings": actual}


def _load_late(loader: Path, library: Path, profile: Profile) -> dict[str, Any]:
    proc = subprocess.run(
        [loader, library],
        cwd=library.parent,
        env={"LC_ALL": "C"},
        capture_output=True,
        text=True,
        check=False,
        timeout=60,
    )
    if profile.loads_large_tls_late:
        if proc.returncode != 17 or proc.stdout or proc.stderr:
            raise ValueError(f"{profile.name}: unexpected late TLS load result {proc}")
        return {"exit": proc.returncode}
    if (
        proc.returncode != 2
        or proc.stdout.strip() != f"{library}: {_NO_STATIC_SPACE}"
        or proc.stderr
    ):
        raise ValueError(f"{profile.name}: unexpected late TLS rejection {proc}")
    return {"exit": proc.returncode, "error": _NO_STATIC_SPACE}


def _freeze(
    work: Path, cc: str
) -> tuple[Path, Path, Path, AbiSnapshot, AbiSnapshot, dict[str, Any]]:
    profile = Profile((), (), ())
    startup_obj, _ = _compile(
        work / "baseline-objects" / "startup", cc, profile, late=False
    )
    late_obj, _ = _compile(work / "baseline-objects" / "late", cc, profile, late=True)
    startup, _ = _link(
        work / "baseline" / "startup", cc, startup_obj, profile, late=False
    )
    late, _ = _link(work / "baseline" / "late", cc, late_obj, profile, late=True)
    assert startup is not None and late is not None
    client = work / "frozen-client"
    client_obj = work / "frozen-client.o"
    loader = work / "frozen-loader"
    run(
        [cc, "-std=c++20", "-O2", "-pthread", "-x", "c++", "-c", "-", "-o", client_obj],
        work,
        _CLIENT,
    )
    run([cc, "-pthread", client_obj, startup, "-o", client], work)
    run([cc, "-O2", "-x", "c++", "-", "-ldl", "-o", loader], work, _LOADER)
    if (
        not {"public_tls", "dep_probe"}
        <= dynamic_symbols(client, "--undefined-only").keys()
    ):
        raise ValueError("the frozen client must import the TLS object and its updater")
    if "dep_probe" in dynamic_symbols(loader, "--undefined-only"):
        raise ValueError("the late loader must resolve the probe via dlsym")
    return (
        client,
        client_obj,
        loader,
        binary_snapshot(startup, "old"),
        binary_snapshot(late, "old"),
        {
            "startup": run_exit_client(client, startup.parent, 61),
            "late": _load_late(loader, late, profile),
        },
    )


def replay(work: Path, cc: str = "g++", *, compact: bool = False) -> dict[str, Any]:
    cc, compiler, target = native_gcc(cc)
    work = work.resolve()
    client, client_obj, loader, startup_old, late_old, control = _freeze(work, cc)
    cover = minimum_cover()
    representatives = tuple(dict.fromkeys(cover.values()))
    profiles = representatives if compact else cover
    rows = {}
    for profile in profiles:
        case = work / "profiles" / profile.name
        startup_obj, startup_object = _compile(
            case / "objects" / "startup", cc, profile, late=False
        )
        late_obj, late_object = _compile(
            case / "objects" / "late", cc, profile, late=True
        )
        exe = case / "linked-client"
        run(
            [cc, "-pthread", "-Wl,--build-id=none", client_obj, startup_obj, "-o", exe],
            case,
        )
        direct = {"sha256": _sha(exe), "client_exit": run_exit_client(exe, case, 61)}
        startup, startup_result = _link(
            case / "startup", cc, startup_obj, profile, late=False
        )
        late, late_result = _link(case / "late", cc, late_obj, profile, late=True)
        if startup is not None and late is not None:
            startup_result.update(
                client_exit=run_exit_client(client, startup.parent, 61),
                checker=_check_abi(startup_old, startup, profile),
            )
            late_result.update(
                client=_load_late(loader, late, profile),
                checker=_check_abi(late_old, late, profile),
            )
        rows[profile.name] = {
            "flags": profile.flags,
            "observation": {
                "startup_object": startup_object,
                "late_object": late_object,
                "direct_executable": direct,
                "startup": startup_result,
                "late": late_result,
            },
        }
    for profile in profiles:
        rep = cover[profile]
        if rows[profile.name]["observation"] != rows[rep.name]["observation"]:
            raise ValueError(f"{profile.name}: TLS observation differs from {rep.name}")
    if len(
        {
            json.dumps(rows[p.name]["observation"], sort_keys=True)
            for p in representatives
        }
    ) != len(representatives):
        raise ValueError("two TLS representatives produce identical observations")
    return {
        "compiler": compiler,
        "target": target,
        "mode": "compact" if compact else "reference",
        "controls": control,
        "rows": rows,
        "certificate": {
            "profile_to_representative": {
                profile.name: rep.name for profile, rep in cover.items()
            },
            "minimum_replacements": len(representatives),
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
