# SPDX-License-Identifier: Apache-2.0
"""Run frozen ELF readers with ordered dependency search and a prior provider.

python -B -m formal.experiments.owner_reads --out /tmp/owners --compiler gcc

Linux x86-64, glibc, GNU ld. Only freshly built fixtures are loaded. The
original executable and its two-word probe run normally. A separate linked
observer follows both relocated GOT words, checks address ownership with
dladdr, and applies the same post-binding page policy to every data DSO.
"""

from __future__ import annotations

import argparse
import json
import os
import re
import shutil
import signal
import struct
import subprocess
from dataclasses import dataclass
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import Any

from elftools.elf.elffile import ELFFile

from . import alias_reads as alias, data_relocation as data, needed_graph as graph
from .alias_reads import LEFT, MODES, RIGHT, SHARED, SLOT, Case

BEFORE = "libbefore.so.1"
PRIMARY = {
    c.name: c
    for c in alias.CASES
    if c.name
    in (
        "equal",
        "aliased",
        "disjoint",
        "missingSlot",
        "missingPeer",
        "missingBoth",
        "wrongVersion",
    )
}
PRELOAD = {
    c.name: c
    for c in (
        Case("onlySlot", symbols=("slot", "lost")),
        Case("onlyPeer", symbols=("gone", "peer")),
        Case("beforeBoth", (0, 4), (8, 251, 0)),
        Case("beforeNeither", (0, 4), (8, 251, 0), ("gone", "lost")),
        Case("beforeWrong", (0, 4), (8, 251, 0), version="TAG_2.0"),
    )
}


@dataclass(frozen=True)
class Scenario:
    name: str
    early: str | None
    late: str | None
    before: str | None = None
    reverse: bool = False

    @property
    def order(self) -> tuple[str, str]:
        return ("late", "early") if self.reverse else ("early", "late")

    @property
    def selected(self) -> str | None:
        return next((k for k in self.order if getattr(self, k)), None)


CASES = (
    Scenario("absent", None, None),
    Scenario("fallback", None, "equal"),
    Scenario("forward", "equal", "disjoint"),
    Scenario("reversed", "equal", "disjoint", reverse=True),
    Scenario("wrongFirst", "wrongVersion", "equal"),
    Scenario("wrongLast", "wrongVersion", "equal", reverse=True),
    Scenario("slotFirst", "missingSlot", "disjoint"),
    Scenario("slotLast", "missingSlot", "disjoint", reverse=True),
    Scenario("peerFirst", "missingPeer", "disjoint"),
    Scenario("bothFirst", "missingBoth", "equal"),
    Scenario("splitSlot", "equal", "disjoint", "onlySlot"),
    Scenario("splitPeer", "equal", "disjoint", "onlyPeer"),
    Scenario("splitDifferent", "aliased", "equal", "onlySlot"),
    Scenario("compensated", "disjoint", "equal", "beforeBoth"),
    Scenario("ignored", "disjoint", "equal", "beforeNeither"),
    Scenario("wrongInterposer", "disjoint", "equal", "beforeWrong"),
    Scenario("rescueSlot", "missingSlot", "equal", "onlySlot"),
    Scenario("rescuePeer", "missingPeer", "equal", "onlyPeer"),
    Scenario("rescueBoth", "missingBoth", "equal", "beforeBoth"),
    Scenario("partialSlot", "missingBoth", "equal", "onlySlot"),
    Scenario("partialPeer", "missingBoth", "equal", "onlyPeer"),
    Scenario("cannotLoad", None, None, "beforeBoth"),
    Scenario("cannotVersion", "wrongVersion", "disjoint", "beforeBoth"),
    Scenario("wrongNoRescue", "missingPeer", "disjoint", "beforeWrong"),
)

# The signal handler writes four words after any completed return words.
# Collect both owner bases before changing permissions on either mapping.
OBSERVER = (
    alias.PROBE.split("int main(")[0]
    + r"""
#include <link.h>
#include <stdio.h>

static uintptr_t base[2];
static const char *path[2];

static int image(struct dl_phdr_info *info, size_t size, void *arg) {
    const char *file = strrchr(info->dlpi_name, '/');
    file = file ? file + 1 : info->dlpi_name;
    if (strcmp(file, "libshared.so.1") && strcmp(file, "libbefore.so.1")) return 0;
    int i = !strcmp(file, "libbefore.so.1");
    if (base[i]) return 1;
    base[i] = info->dlpi_addr;
    path[i] = info->dlpi_name;
    return 0;
}

int main(int argc, char **argv) {
    if (argc != 3 || sysconf(_SC_PAGESIZE) != 4096) return 91;
    if (dl_iterate_phdr(image, NULL) || !base[0]) return 92;
    fprintf(stderr, "%s\n%s\n", path[0], path[1] ? path[1] : "-");
    reader fn[2];
    uint64_t hdr[8] = {base[0], base[1]};
    uintptr_t got = strtoul(argv[2], NULL, 10);
    for (int i=0; i<2; ++i) {
        fn[i] = (reader)dlvsym(RTLD_DEFAULT, i ? "read_b" : "read_a", "TAG_1.0");
        Dl_info lib, slot, pointee;
        if (!fn[i] || !dladdr((void *)fn[i], &lib)) return 93;
        uintptr_t s, p;
        memcpy(&s, (void *)((uintptr_t)lib.dli_fbase + got), 8);
        if (!dladdr((void *)s, &slot)) return 94;
        memcpy(&p, (void *)s, 8);
        if (!dladdr((void *)p, &pointee) || slot.dli_fbase != pointee.dli_fbase) return 95;
        hdr[2+i] = (uintptr_t)fn[i];
        hdr[4+2*i] = s;
        hdr[5+2*i] = p;
    }
    if (write(1, hdr, sizeof hdr) != sizeof hdr) return 96;
    struct sigaction action = {0};
    action.sa_sigaction = fault;
    action.sa_flags = SA_SIGINFO;
    sigemptyset(&action.sa_mask);
    if (sigaction(SIGSEGV, &action, NULL)) return 97;
    const char *mode = argv[1];
    for (int i=0; i<2; ++i) if (base[i]) {
        void *page = (void *)(base[i] + (strstr(mode, "Slot") ? 8192 : 12288));
        if (!strncmp(mode, "protect", 7) && mprotect(page, 4096, PROT_NONE)) return 98;
        if (!strncmp(mode, "unmap", 5) && munmap(page, 4096)) return 99;
    }
    const struct Pair pair = {7, 11};
    for (int i=0; i<2; ++i) {
        uint32_t word = fn[i](&pair);
        if (write(1, &word, 4) != 4) _exit(100);
    }
    _exit(0);
}
"""
)


def build(
    root: Path, compiler: str, std: str, *, cases: tuple[Scenario, ...] = CASES
) -> None:
    with TemporaryDirectory() as temp:
        src = Path(temp)
        alias.build(src, compiler, std, tuple(PRIMARY.values()))
        for name in ("client", "probe"):
            shutil.copy2(src / name, root / name)
        for name in (LEFT, RIGHT):
            shutil.copy2(src / "equal" / name, root / name)
        for case in cases:
            for role in case.order:
                target = root / case.name / role
                target.mkdir(parents=True)
                if name := getattr(case, role):
                    shutil.copy2(src / name / SHARED, target / SHARED)
        for name, offer in PRELOAD.items():
            directory = root / "preload" / name
            directory.mkdir(parents=True)
            source = directory / "owner.s"
            source.write_text(alias.assembly(offer), encoding="ascii")
            obj = src / "before.o"
            subprocess.run([compiler, "-c", source, "-o", obj], check=True)
            subprocess.run(
                [
                    *graph.LINK,
                    "-shared",
                    "-soname",
                    BEFORE,
                    "--version-script",
                    src / offer.version,
                    "-o",
                    directory / BEFORE,
                    obj,
                ],
                check=True,
            )
        observer = root / "observer.c"
        observer.write_text(OBSERVER, encoding="ascii")
        cc = {"g++": "gcc", "clang++": "clang"}.get(compiler, compiler)
        subprocess.run(
            [
                cc,
                "-std=c17",
                "-O2",
                observer,
                "-fuse-ld=bfd",
                "-Wl,-z,now,--no-as-needed",
                "-Wl,-rpath-link," + str(src / "equal"),
                root / LEFT,
                root / RIGHT,
                "-ldl",
                "-o",
                root / "observer",
            ],
            check=True,
        )


def offer(path: Path, spec: Case) -> dict[str, Any]:
    """Join the two actual RELATIVE targets with the two dynamic symbols."""
    with path.open("rb") as stream:
        elf = ELFFile(stream)
        _, rw = elf.iter_segments(type="PT_LOAD")
        tags = list(elf.get_section_by_name(".dynamic").iter_tags())
        defs = [
            (v["vd_ndx"], a.name)
            for v, aux in elf.get_section_by_name(".gnu.version_d").iter_versions()
            for a in aux
        ]
        versions = elf.get_section_by_name(".gnu.version")
        objects = {
            s["st_value"]: (s.name, s["st_size"], versions.get_symbol(i)["ndx"])
            for i, s in enumerate(elf.get_section_by_name(".dynsym").iter_symbols())
            if s["st_info"]["type"] == "STT_OBJECT" and isinstance(s["st_shndx"], int)
        }
        rows = [
            (r["r_offset"], r["r_info"], r["r_addend"])
            for r in elf.get_section_by_name(".rela.dyn").iter_relocations()
        ]
        if (
            [t.soname for t in tags if t.entry.d_tag == "DT_SONAME"] != [path.name]
            or any(t.entry.d_tag == "DT_NEEDED" for t in tags)
            or defs != [(1, path.name), (2, spec.version)]
            or objects != {SLOT + 8 * i: (n, 8, 2) for i, n in enumerate(spec.symbols)}
            or rows != [(SLOT + 8 * i, 8, a) for i, a in enumerate(spec.addends)]
            or rw["p_flags"] != 6
            or rw["p_vaddr"] + rw["p_filesz"] != 16384
        ):
            raise ValueError(
                f"{path}: unexpected dynamic symbols, versions or RELATIVE rows"
            )
        values = [
            struct.unpack_from("<I", rw.data(), p - rw["p_vaddr"])[0]
            for _, _, p in rows
        ]
    return dict(
        name=spec.name,
        sha256=graph.identity(path),
        soname=path.name,
        symbols=list(spec.symbols),
        version=spec.version,
        offsets=list(spec.addends),
        values=values,
    )


def inputs(root: Path, case: Scenario) -> dict[str, Any]:
    files = {}
    for role in case.order:
        path = root / case.name / role / SHARED
        name = getattr(case, role)
        if path.exists() != bool(name):
            raise ValueError(f"{path}: unexpected candidate inventory")
        if name:
            files[role] = offer(path, PRIMARY[name])
    if case.before:
        files["before"] = offer(
            root / "preload" / case.before / BEFORE, PRELOAD[case.before]
        )
    return files


def environment(root: Path, case: Scenario) -> dict[str, str]:
    folders = [root, *(root / case.name / k for k in case.order)]
    env = {"LC_ALL": "C", "LD_LIBRARY_PATH": os.pathsep.join(map(str, folders))}
    if case.before:
        env["LD_PRELOAD"] = str(root / "preload" / case.before / BEFORE)
    return env


def execute(root: Path, case: Scenario, exe: str) -> int:
    env = environment(root, case)
    env["LD_DEBUG"] = "files,libs,versions,bindings,reloc"
    result = subprocess.run(
        [root / exe], env=env, capture_output=True, check=False, timeout=5
    )
    directory = root / case.name
    (directory / (exe + ".log")).write_bytes(result.stderr)
    if exe == "probe":
        (directory / "probe.bin").write_bytes(result.stdout)
    elif result.stdout:
        raise ValueError(f"{case.name}: unexpected client output")
    return result.returncode


def observe(root: Path, case: Scenario, mode: str, got: int) -> dict[str, Any]:
    result = subprocess.run(
        [root / "observer", mode, str(got)],
        env=environment(root, case),
        capture_output=True,
        check=False,
        timeout=5,
    )
    raw = result.stdout
    if len(raw) not in (72, 96, 100):
        raise ValueError(
            f"{case.name}/{mode}: observer failed {result.returncode} {result.stderr!r}"
        )
    paths = result.stderr.decode().splitlines()
    primary = root / case.name / str(case.selected) / SHARED
    prior = str(root / "preload" / case.before / BEFORE) if case.before else "-"
    if paths != [str(primary), prior]:
        raise ValueError(f"{case.name}/{mode}: wrong observed owner paths {paths}")
    bases = struct.unpack_from("<2Q", raw)
    pcs = struct.unpack_from("<2Q", raw, 16)
    slots, offsets, owners = [], [], []
    for i in range(2):
        s, p = struct.unpack_from("<QQ", raw, 32 + 16 * i)
        [idx] = [j for j, b in enumerate(bases) if b and s == b + SLOT + 8 * i]
        owners.append(idx == 1)
        slots.append(s - bases[idx])
        offsets.append(p - bases[idx])
    if result.returncode == 0 and len(raw) == 72:
        event = dict(values=list(struct.unpack_from("<II", raw, 64)))
    elif result.returncode == 128 + signal.SIGSEGV and len(raw) in (96, 100):
        second = len(raw) == 100
        sig, code, addr, pc = struct.unpack_from("<4Q", raw, len(raw) - 32)
        if sig != signal.SIGSEGV or code not in (1, 2):
            raise ValueError(f"{case.name}/{mode}: unexpected signal")
        event = dict(
            signal="SIGSEGV",
            si_code="SEGV_MAPERR" if code == 1 else "SEGV_ACCERR",
            si_addr=addr - bases[owners[second]],
            rip=pc - pcs[second],
            reader="b" if second else "a",
            **({"first": struct.unpack_from("<I", raw, 64)[0]} if second else {}),
        )
    else:
        raise ValueError(f"{case.name}/{mode}: invalid observer record")
    return dict(prior=owners, slots=slots, offsets=offsets, event=event)


def expected_link(
    case: Scenario, files: dict[str, Any]
) -> tuple[str | None, list[list[str]]]:
    if not case.selected:
        return "dependency", []
    if files[case.selected]["version"] != "TAG_1.0":
        return "version", []
    bindings = []
    for requester, symbol in ((RIGHT, "peer"), (LEFT, "slot")):
        for provider in ("before", case.selected):
            entry = files.get(provider)
            if entry and entry["version"] == "TAG_1.0" and symbol in entry["symbols"]:
                bindings.append([requester, symbol, provider])
                break
        else:
            return ("missingPeer" if requester == RIGHT else "missingSlot"), bindings
    return None, bindings + [["client", "read_a", LEFT], ["client", "read_b", RIGHT]]


def trace(path: Path, case: Scenario, files: dict[str, Any]) -> dict[str, Any]:
    """Match exact observed paths, including which search candidate was skipped."""
    text = path.read_text(encoding="utf-8")
    app = re.search(r"needed by (.+) \[0\]", text)
    if not app or Path(app[1]).name != path.stem:
        raise ValueError(f"{path}: missing initial loader request")
    root = Path(app[1]).parent
    dirs = {str(root / case.name / role / SHARED): role for role in case.order}
    names = {app[1]: "client", **dirs, **{str(root / n): n for n in (LEFT, RIGHT)}}
    earlier = []
    if case.before:
        names[str(root / "preload" / case.before / BEFORE)] = "before"
        earlier.append("before")
    searched, loads, checks, order, bindings = [], [], [], [], []
    for line in text.splitlines():
        if m := re.search(r"trying file=(.+)", line):
            if m[1] in dirs:
                searched.append(dirs[m[1]])
        elif m := re.search(r"file=(.+) \[0\];\s+generating link map", line):
            loads.append(names.get(m[1], m[1]))
        elif m := re.search(
            r"checking for version \x60TAG_1\.0' in file (.+) \[0\] required by file (.+) \[0\]",
            line,
        ):
            checks.append([names[m[2]], names[m[1]]])
        elif m := re.search(r"relocation processing: (.+)", line):
            order.append(names[m[1]])
        elif m := re.search(
            r"binding file (/.+) \[0\] to (.+) \[0\]: normal symbol \x60(.+)' \[TAG_1\.0\]",
            line,
        ):
            if names[m[1]] != order[-1]:
                raise ValueError(f"{path}: wrong binding requester")
            bindings.append([names[m[1]], m[3], names[m[2]]])
    missing = re.findall(
        r"error while loading shared libraries: (\S+): cannot open shared object file",
        text,
    )
    versions = re.findall(
        r"error: version lookup error: version \x60TAG_1\.0' not found \(required by (.+?)\)",
        text,
    )
    symbols = re.findall(
        r"error: symbol lookup error: undefined symbol: (\w+), version TAG_1\.0", text
    )
    failure, wanted = expected_link(case, files)
    dependency = case.selected
    sequence = [dependency, RIGHT, LEFT, *earlier, "client"]
    count = {"dependency": 0, "version": 0, "missingPeer": 2, "missingSlot": 3}.get(
        failure, len(sequence)
    )
    if (
        searched != list(case.order[:1] if dependency == case.order[0] else case.order)
        or loads != [*earlier, LEFT, RIGHT] + ([SHARED] if dependency else [])
        or checks
        != (
            [
                ["client", RIGHT],
                ["client", LEFT],
                [LEFT, dependency],
                [RIGHT, dependency],
            ]
            if dependency
            else []
        )
        or order != sequence[:count]
        or bindings != wanted
        or missing != ([SHARED] if failure == "dependency" else [])
        or [names[v] for v in versions]
        != ([LEFT, RIGHT] if failure == "version" else [])
        or symbols
        != {"missingPeer": ["peer"], "missingSlot": ["slot"]}.get(failure, [])
    ):
        raise ValueError(
            f"{path}: inconsistent loader evidence {searched} {loads} {checks} {order} {bindings}"
        )
    return dict(
        searched=searched,
        loads=loads,
        checks=checks,
        relocation_order=order,
        bindings=bindings,
        failure=failure,
    )


def host(root: Path) -> dict[str, Any]:
    left = data.facts(root / LEFT, Case("fixed"))
    return dict(
        client=data.facts(root / "client", Case("fixed"))["sha256"],
        probe=data.facts(root / "probe", Case("fixed"))["sha256"],
        left=left["sha256"],
        right=alias.second_reader(root / RIGHT, left)["sha256"],
        got=left["rela_target"],
        observer=graph.identity(root / "observer"),
    )


def observation(
    root: Path, case: Scenario, native: int, probe_exit: int
) -> dict[str, Any]:
    files = inputs(root, case)
    directory = root / case.name
    events = trace(directory / "client.log", case, files)
    if trace(directory / "probe.log", case, files) != events:
        raise ValueError(f"{case.name}: client and probe bind differently")
    raw = (directory / "probe.bin").read_bytes()
    modes = json.loads((directory / "modes.json").read_text(encoding="utf-8"))
    route = None
    if failure := events["failure"]:
        if raw or modes or native <= 0 or native != probe_exit:
            raise ValueError(f"{case.name}: expected a pre-policy loader failure")
        outcomes = {m: dict(status=failure) for m in MODES}
    else:
        # Loaders process the two GLOB_DATs in reverse call order.
        targets = [entry[2] for entry in reversed(events["bindings"][:2])]
        offsets = [files[t]["offsets"][i] for i, t in enumerate(targets)]
        values = [files[t]["values"][i] for i, t in enumerate(targets)]
        if (
            probe_exit
            or raw != struct.pack("<II", *values)
            or native != (16 * values[0] + values[1]) % 256
        ):
            raise ValueError(f"{case.name}: inconsistent loaded words or exit")
        prior = [t == "before" for t in targets]
        for record in modes.values():
            if (
                record["prior"] != prior
                or record["offsets"] != offsets
                or record["slots"] != [SLOT, SLOT + 8]
            ):
                raise ValueError(
                    f"{case.name}: GOT cells disagree with loader or RELATIVE"
                )
        route = [*prior, *offsets]
        effective = Case(
            case.name, (offsets[0] - alias.START, offsets[1] - alias.START)
        )
        outcomes = alias.outcomes(
            effective, {k: v["event"] for k, v in modes.items()}, values, native
        )
    return dict(
        case=case.name,
        order=list(case.order),
        selected=case.selected,
        files=files,
        native_exit=native,
        probe_exit=probe_exit,
        **events,
        modes=modes,
        route=route,
        expected=outcomes,
    )


def recheck(root: Path, case: Scenario) -> dict[str, Any]:
    path = root / case.name / "receipt.json"
    saved = json.loads(path.read_text(encoding="utf-8"))
    if saved != observation(root, case, saved["native_exit"], saved["probe_exit"]):
        raise ValueError(f"{path}: files or native evidence changed")
    return saved


def campaign(root: Path, compiler: str, std: str) -> dict[str, Any]:
    if any(ch in str(root) for ch in ":; \t\n$"):
        raise ValueError(
            "temporary path contains a loader separator or expansion token"
        )
    build(root, compiler, std)
    fixed = host(root)
    rows = []
    for case in CASES:
        directory = root / case.name
        before = inputs(root, case)
        native = execute(root, case, "client")
        probe = execute(root, case, "probe")
        modes = (
            {} if probe else {m: observe(root, case, m, fixed["got"]) for m in MODES}
        )
        data.write_json(directory / "modes.json", modes)
        row = observation(root, case, native, probe)
        if before != row["files"]:
            raise ValueError(f"{case.name}: data files changed during replay")
        data.write_json(directory / "receipt.json", row)
        rows.append(row)
    if host(root) != fixed:
        raise ValueError("frozen executables or readers changed")
    result = dict(host=fixed, cases=rows)
    report = dict(
        standard=std,
        compiler=subprocess.check_output(
            [compiler, "--version"], text=True
        ).splitlines()[0],
        linker=subprocess.check_output(
            [graph.LINK[0], "--version"], text=True
        ).splitlines()[0],
        glibc=os.confstr("CS_GNU_LIBC_VERSION"),
        **result,
    )
    data.write_json(root / "receipt.json", report)
    return result


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--compiler", choices=("gcc", "clang"), default="gcc")
    args = parser.parse_args()
    cpp = "clang++" if args.compiler == "clang" else "g++"
    results = {}
    for std, cc in (("c17", args.compiler), ("c++17", cpp)):
        with TemporaryDirectory() as temp:
            root = Path(temp).resolve()
            results[std] = campaign(root, cc, std)
            shutil.copytree(root, args.out / std, dirs_exist_ok=True)
    if results["c17"] != results["c++17"]:
        raise ValueError("C and C++ images or observations differ")
    print(
        f"{args.compiler}: {len(CASES)} owner deployments per language (C17 and C++17)"
    )


if __name__ == "__main__":
    main()
