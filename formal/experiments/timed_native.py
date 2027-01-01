# SPDX-License-Identifier: Apache-2.0
"""Time ordinary DSO replacement and data writes around two cooperative dlopen calls.

python -B -m formal.experiments.timed_native --origins /tmp/origins --out /tmp/timed
python -B -m formal.experiments.timed_native --fixtures /tmp/timed/gcc/c17/inputs --out /tmp/repeat

Only fixed, role-pinned test DSOs are copied into the private loader path.
The parent changes files between synchronous probe replies, with no calls in
flight. Visibility of writes to a clean private mapping is a Linux observation
for these fixtures, outside the portable guarantees of MAP_PRIVATE.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import platform
import select
import subprocess
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import Any

PROBE = Path(__file__).with_name("timed_probe.c").resolve()
LEFT, RIGHT, OWNER = "libleft.so.1", "libright.so.1", "libshared.so.1"
PATHS = {
    "left": f"old/{LEFT}",
    "right": f"old/{RIGHT}",
    "old": f"old/reversed/late/{OWNER}",
    "new": f"new/reversed/late/{OWNER}",
    "version": f"wrongFirst/wrongFirst/early/{OWNER}",
    "peer": f"peerFirst/peerFirst/early/{OWNER}",
    "slot": f"slotFirst/slotFirst/early/{OWNER}",
}
# Fixed Origin campaign images, identical for all four builds. Never trust
# digests from the supplied directory as authority to load a library.
SHA256 = {
    "left": "aae2ca336261758cf5da9e7b58b7ad3f6363774485367d2478712811b4fd9301",
    "right": "3fdad464783ccb6ecba790037884ac09d3c1d38fa03d162eed7b5230408bdf04",
    "old": "f174214535bae0371b023cdfccde9b56e82452c5eef051cd5f6c1cbf673fae68",
    "new": "67eac1de7182adc1f167d48b84e7fd5560767f230aebbad793fb8ab322cacc0f",
    "version": "1427649236fa389d8086277d5a9611f1cc49dda8254101dbaed33f06ffcfeb89",
    "peer": "911854d270871bc724369da2995e574f40535cff552cc7c9f099600aaa59003e",
    "slot": "a4487c8d643aafbe00a417ea672e7b28639c9cd46af58e7171125809ebfa0e72",
}
BUILDS = {"gcc": ("gcc", "g++"), "clang": ("clang", "clang++")}
OLD, NEW = (7, 11), (6, 27)
OFFSETS = (8188, 8192)


def require(ok: bool, detail: object) -> None:
    if not ok:
        raise ValueError(detail)


def digest(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def inputs(root: Path, packed: bool) -> dict[str, bytes]:
    files = {}
    for name, path in PATHS.items():
        src = root / (name + ".so" if packed else path)
        files[name] = src.read_bytes()
        require(
            digest(files[name]) == SHA256[name], f"unexpected {name} bytes at {src}"
        )
    diff = [
        i
        for i, (a, b) in enumerate(zip(files["old"], files["new"], strict=True))
        if a != b
    ]
    require(diff == list(OFFSETS), diff)
    return files


def schedules(order: str) -> dict[str, list[str]]:
    """Expected complete transcripts, independent of the observed results."""
    x, y = order

    def read(who: str, pair: tuple[int, int]) -> list[str]:
        return [f"read {r} {pair[int(r == 'b')]}" for r in who]

    def start(pair: tuple[int, int]) -> list[str]:
        return [f"open {x} ok", *read(x, pair)]

    end = [f"close {x}", f"close {y}"]
    second = [f"open {y} ok"]

    def cycle(pair: tuple[int, int]) -> list[str]:
        return start(pair) + second + read(order, pair) + end

    def retain(pair: tuple[int, int]) -> list[str]:
        return read(order, pair) + [f"close {x}"] + read(y, pair) + start(pair) + end

    old, rename = ["publish old"], ["publish new"]
    change, restore = ["write 6 27"], ["write 7 11"]
    one = old + start(OLD)
    two = one + second + read(order, OLD)
    # RELATIVE relocation writes privatize the page of the first word.
    # The second word resides on the following clean page.
    revert = (
        start(NEW)
        + second
        + read(order, NEW)
        + restore
        + read(order, (6, 11))
        + end
        + cycle(OLD)
    )
    fresh = old + cycle(OLD)
    cases = {
        "baseline": fresh,
        "publishBefore": old + rename + cycle(NEW),
        "publishBetween": one + rename + second + retain(OLD) + cycle(NEW),
        "publishAfter": two + rename + retain(OLD) + cycle(NEW),
        "writeBefore": old + change + revert,
        "writeBetween": one + change + second + retain((7, 27)) + revert,
        "writeAfter": two + change + retain((7, 27)) + revert,
        "staleWrite": one
        + rename
        + change
        + second
        + read(order, (7, 27))
        + restore
        + read(order, OLD)
        + end
        + cycle(NEW),
        "version": ["publish version", f"open {x} version", f"open {y} version"]
        + fresh,
        "versionAfter": one
        + ["publish version"]
        + second
        + read(order, OLD)
        + end
        + [f"open {x} version"],
    }
    # The two partial providers both use addend 12284 for each pointer.
    for defect, missing, live in (("peer", "b", "a"), ("slot", "a", "b")):
        fail = f"open {missing} {defect}"
        actions = {missing: [fail], live: [f"open {live} ok", f"read {live} 7"]}
        cases[defect] = [
            f"publish {defect}",
            *actions[x],
            *actions[y],
            "publish old",
            fail,
            f"read {live} 7",
            f"close {live}",
            *cycle(OLD),
        ]
    return {name + order.upper(): plan for name, plan in cases.items()}


CASES = schedules("ab") | schedules("ba")


def checked_copy(path: Path, data: bytes) -> None:
    path.write_bytes(data)
    require(path.read_bytes() == data, path)


def loader_check(log: str, tmp: str, events: list[str]) -> dict[str, Any]:
    """Compare glibc diagnostics for each open, including errors and owner lifetime."""
    actual = [
        line.partition("\t")[2].replace(tmp + "/", "")
        for line in log.splitlines()
        if "TAG_" in line or OWNER in line
    ]
    expected = []
    active = 0
    bindings = []
    for event in events:
        op, reader, *result = event.split()
        if op == "close":
            active -= 1
            if active == 0:
                expected.append(f"calling fini: {OWNER} [0]")
        if op != "open":
            continue
        lib, symbol = (LEFT, "slot") if reader == "a" else (RIGHT, "peer")
        expected.append(
            f"checking for version `TAG_1.0' in file {OWNER} [0] required by file {lib} [0]"
        )
        if result == ["version"]:
            expected.append(
                f"{OWNER}: error: version lookup error: version `TAG_1.0' not found (required by {lib}) (fatal)"
            )
        elif result == [symbol]:
            expected.append(
                f"{lib}: error: symbol lookup error: undefined symbol: {symbol}, version TAG_1.0 (fatal)"
            )
        else:
            require(result == ["ok"], event)
            expected.append(
                f"binding file {lib} [0] to {OWNER} [0]: normal symbol `{symbol}' [TAG_1.0]"
            )
            bindings.append(symbol)
            if active == 0:
                expected.append(f"calling init: {OWNER}")
            active += 1
            expected.append(
                f"binding file {lib} [0] to {lib} [0]: normal symbol `read_{reader}' [TAG_1.0]"
            )
    require(actual == expected, (actual, expected))
    return dict(bindings=bindings, owner_loads=actual.count(f"calling init: {OWNER}"))


def step(
    proc: subprocess.Popen[bytes],
    cwd: Path,
    fd: int,
    files: dict[str, bytes],
    expected: str,
) -> str:
    op, arg, *tail = expected.split()
    if op == "publish":
        src = cwd / arg
        if arg != "old":
            checked_copy(src, files[arg])
        os.replace(src, cwd / OWNER)
        require((cwd / OWNER).read_bytes() == files[arg], arg)
        return expected
    if op == "write":
        words = (int(arg), int(tail[0]))
        require(words in (OLD, NEW), words)
        for off, word in zip(OFFSETS, words, strict=True):
            require(os.pwrite(fd, word.to_bytes(4, "little"), off) == 4, off)
        goal = files["old" if words == OLD else "new"]
        require(os.pread(fd, len(goal) + 1, 0) == goal, words)
        return expected
    if proc.stdin is None or proc.stdout is None:
        raise RuntimeError("unavailable probe pipes")
    cmd = f"{op} {arg}"
    proc.stdin.write((cmd + "\n").encode("ascii"))
    proc.stdin.flush()
    require(bool(select.select([proc.stdout], [], [], 5)[0]), cmd)
    response = proc.stdout.readline().decode("ascii").removesuffix("\n")
    return cmd if op == "close" and response == "ok" else f"{cmd} {response}"


def run_case(
    exe: Path,
    files: dict[str, bytes],
    out: Path,
    plan: list[str],
    *,
    final_image: str = "old",
) -> dict[str, Any]:
    require(final_image in ("old", "new"), final_image)
    out.mkdir()
    log = out / "loader.log"
    events = []
    with TemporaryDirectory() as tmp, log.open("wb") as debug:
        cwd = Path(tmp)
        checked_copy(cwd / LEFT, files["left"])
        checked_copy(cwd / RIGHT, files["right"])
        # Keep the old descriptor even if its last path is atomically replaced.
        old = cwd / "old"
        checked_copy(old, files["old"])
        # The child works in this private directory. A TMPDIR containing
        # path-list separators must never add extra loader search paths.
        env = {"LC_ALL": "C", "LD_LIBRARY_PATH": ".", "LD_DEBUG": "versions,bindings"}
        with (
            old.open("r+b", buffering=0) as backing,
            subprocess.Popen(
                [exe],
                cwd=cwd,
                env=env,
                stdin=subprocess.PIPE,
                stdout=subprocess.PIPE,
                stderr=debug,
            ) as proc,
        ):
            try:
                for expected in plan:
                    actual = step(proc, cwd, backing.fileno(), files, expected)
                    require(actual == expected, (out, events, expected, actual))
                    events.append(actual)
                stdout, _ = proc.communicate(timeout=5)
                require(proc.returncode == 0 and not stdout, out)
            finally:
                if proc.poll() is None:
                    proc.kill()
            backing.seek(0)
            require(
                backing.read() == files[final_image],
                f"expected final image {final_image}",
            )
    raw = ("\n".join(events) + "\n").encode("ascii")
    (out / "events.log").write_bytes(raw)
    return dict(
        events_sha256=digest(raw),
        loader_sha256=digest(log.read_bytes()),
        **loader_check(log.read_text("ascii"), ".", events),
    )


def build(
    name: str, cc: str, std: str, out: Path, files: dict[str, bytes]
) -> dict[str, Any]:
    saved = out / "inputs"
    saved.mkdir(parents=True)
    for key, data in files.items():
        checked_copy(saved / f"{key}.so", data)
    flags = [
        "-std=" + std,
        "-x",
        "c" if std == "c17" else "c++",
        "-O2",
        "-Wall",
        "-Wextra",
        "-Werror",
    ]
    with TemporaryDirectory() as tmp:
        exe = Path(tmp) / "probe"
        subprocess.run(
            [cc, *flags, PROBE, "-ldl", "-o", exe], cwd=tmp, check=True, timeout=30
        )
        exe_hash = digest(exe.read_bytes())
        rows = {
            case: run_case(exe, files, out / case, plan) for case, plan in CASES.items()
        }
    compiler = subprocess.check_output([cc, "--version"], text=True).splitlines()[0]
    print(name, len(rows), "schedules verified")
    return dict(
        compiler=compiler, flags=flags + ["-ldl"], probe_sha256=exe_hash, cases=rows
    )


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    source = parser.add_mutually_exclusive_group(required=True)
    source.add_argument("--origins", type=Path)
    source.add_argument("--fixtures", type=Path)
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()
    require(
        platform.system() == "Linux"
        and platform.machine() == "x86_64"
        and os.sysconf("SC_PAGE_SIZE") == 4096,
        "requires Linux x86-64 with 4 KiB pages",
    )
    if args.out.exists() and (not args.out.is_dir() or any(args.out.iterdir())):
        parser.error("use a fresh output directory")
    # Validate every input in memory before any probe executes.
    jobs = {}
    for family, drivers in BUILDS.items():
        for std, cc in zip(("c17", "c++17"), drivers, strict=True):
            name = f"{family}/{std}"
            files = inputs(
                args.fixtures or args.origins / name, args.fixtures is not None
            )
            jobs[name] = (cc, std, args.out / name, files)
    results = {name: build(name, *job) for name, job in jobs.items()}
    data = dict(
        kernel=platform.release(),
        libc=platform.libc_ver(),
        images_sha256=SHA256,
        source_sha256=digest(PROBE.read_bytes()),
        cases=CASES,
        builds=results,
    )
    (args.out / "receipt.json").write_text(
        json.dumps(data, indent=2) + "\n", encoding="ascii"
    )


if __name__ == "__main__":
    main()
