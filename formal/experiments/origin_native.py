# SPDX-License-Identifier: Apache-2.0
"""Capture Linux glibc discovery from retained, write-sealed DSO descriptors.

python -B -m formal.experiments.origin_native --compiler gcc --out /tmp/origin

Only freshly built private fixtures run. The parent controls the symlinks and
checks the backing objects across all three executions. The decimal labels in
strace are correlation keys assigned by this experiment. A label by itself does
not establish the identity of an arbitrary object. Archived inputs are ordinary
files copied from retained handles. The stale path is published after exit.
"""

from __future__ import annotations

import argparse
import fcntl
import hashlib
import os
import re
import secrets
import shutil
import subprocess
from contextlib import ExitStack
from pathlib import Path
from tempfile import TemporaryDirectory

from . import alias_reads as alias, owner_reads as owners
from .data_relocation import LEFT, RIGHT, SHARED, write_json
from .discover_pairs import SELECTED, VARIANTS, offsets
from .live_compare import BOUNDARY, inputs
from .live_tables import boundary, require
from .needed_graph import identity
from .seal_compare import Report, compare
from .seal_log import normalize
from .seal_native import DEBUG, DISCOVERY, SYSCALLS

# Each additional assembly fixture toggles one bit in just one read byte.
ALL_VARIANTS = {
    **VARIANTS,
    **{
        f"{side}{i}": alias.Case(
            f"{side}{i}",
            (0, 4),
            (7 ^ (1 << (8 * i)), 11, 0) if side == "a" else (7, 11 ^ (1 << (8 * i)), 0),
        )
        for side in ("a", "b")
        for i in range(4)
    },
}

# Keep all variants at the same reversed search path. The two full misses
# search the system cache, outside the sealed-fixture profile.
CASES = {
    **dict.fromkeys(ALL_VARIANTS, DISCOVERY["reversed"]),
    **{
        name: case
        for name, case in DISCOVERY.items()
        if case.selected is not None and name != "reversed"
    },
}
FDS = {"left": 32, "right": 33, "early": 34, "late": 35, "before": 36}
SEALS = fcntl.F_SEAL_WRITE | fcntl.F_SEAL_SHRINK | fcntl.F_SEAL_GROW | fcntl.F_SEAL_SEAL


def retained(h: Report, path: Path | None) -> bytes:
    fd = h["fd"]
    stat = os.fstat(fd)
    require(
        (stat.st_dev, stat.st_ino, stat.st_size)
        == (h["device"], h["inode"], h["size"]),
        h,
    )
    require(fcntl.fcntl(fd, fcntl.F_GET_SEALS) == SEALS, h)
    require(
        os.readlink(f"/proc/self/fd/{fd}") == f"/memfd:abicheck-{h['id']} (deleted)", h
    )
    if path is not None:
        require(path.is_symlink() and os.path.samestat(stat, path.stat()), h)
    data = os.pread(fd, h["size"] + 1, 0)
    require(hashlib.sha256(data).hexdigest() == h["sha256"], h)
    return data


def attach(stack: ExitStack, root: Path, role: str, path: Path) -> Report:
    original = path.read_bytes()
    label = secrets.randbits(63)
    raw = os.memfd_create(f"abicheck-{label}", os.MFD_CLOEXEC | os.MFD_ALLOW_SEALING)
    try:
        require(os.write(raw, original) == len(original), role)
        fcntl.fcntl(raw, fcntl.F_ADD_SEALS, SEALS)
        fd = fcntl.fcntl(raw, fcntl.F_DUPFD_CLOEXEC, FDS[role])
    finally:
        os.close(raw)
    stack.callback(os.close, fd)
    require(fd == FDS[role], "fixture descriptor already in use")
    st = os.fstat(fd)
    h = dict(
        id=label,
        fd=fd,
        path=str(path.relative_to(root)),
        device=st.st_dev,
        inode=st.st_ino,
        sha256=identity(path),
        size=len(original),
        seals=SEALS,
    )
    # Restore each private fixture for the next scenario after releasing the link.
    path.unlink()
    stack.callback(path.write_bytes, original)
    stack.callback(path.unlink, missing_ok=True)
    path.symlink_to(f"/proc/self/fd/{fd}")
    require(retained(h, path) == original, role)
    return h


def annotations(
    raw: bytes, root: Path, case: owners.Scenario, handles: dict[str, Report]
) -> tuple[bytes, int]:
    rows = raw.splitlines(keepends=True)
    # Each DSO is independently opened at fd 3, mapped twice, then closed.
    files = [
        s
        for s in rows
        if s.startswith(b"close(")
        or (s.startswith(b"openat(") and b" = -1 ENOENT " not in s)
        or (s.startswith(b"mmap(") and b"MAP_ANONYMOUS" not in s)
    ]
    if case.selected is None:
        raise ValueError("expected a required data DSO")
    order = (["before"] if case.before else []) + ["left", "right", case.selected]
    require(len(files) == 4 * len(order), files)
    for i, role in enumerate(order):
        h = handles[role]
        fd = f"3</memfd:abicheck-{h['id']}>(deleted)".encode()
        a, b, c, d = files[4 * i : 4 * i + 4]
        opened = (
            f'openat(AT_FDCWD</>, "{root / h["path"]}", O_RDONLY|O_CLOEXEC) = '.encode()
        )
        require(a == opened + fd + b"\n", a)
        require(
            all(s.startswith(b"mmap(") and b", " + fd + b", 0)" in s for s in (b, c)),
            (b, c),
        )
        require(d.startswith(b"close(" + fd + b")") and d.endswith(b" = 0\n"), d)
    # Keep the full trace unchanged alongside the earlier write/protection tape.
    (pipe,) = set(re.findall(rb"^writev?\(2<pipe:\[(\d+)\]>", raw, re.M))
    tape = b"".join(
        s
        for s in rows
        if not s.startswith((b"openat(", b"mmap(", b"munmap(", b"close("))
    )
    return tape.replace(b"2<pipe:[" + pipe + b"]>", b"2"), int(pipe)


def capture(
    root: Path, dest: Path, case: owners.Scenario, handles: dict[str, Report]
) -> Report:
    trace = dest / case.name / "trace"
    trace.mkdir(parents=True)
    fds = tuple(h["fd"] for h in handles.values())
    env = owners.environment(root, case)
    env["LD_DEBUG"] = DEBUG

    def execute(args: list, env: dict[str, str]) -> subprocess.CompletedProcess:
        return subprocess.run(
            args,
            cwd="/",
            env=env,
            pass_fds=fds,
            capture_output=True,
            timeout=15,
            check=False,
        )

    normal = execute([root / "client"], env)
    probe = execute([root / "probe"], env)
    require(not normal.stdout, normal.stdout)
    (trace.parent / "client.log").write_bytes(normal.stderr)
    (trace.parent / "probe.log").write_bytes(probe.stderr)
    (trace.parent / "probe.bin").write_bytes(probe.stdout)
    origin = trace / "origin.log"
    run = execute(
        [
            "strace",
            "-qq",
            "-y",
            "-s",
            "1",
            "-e",
            "trace=" + SYSCALLS + ",openat,mmap,munmap,close",
            "-o",
            origin,
            *(arg for k, v in env.items() for arg in ("-E", f"{k}={v}")),
            root / "client",
        ],
        {"LC_ALL": "C"},
    )
    require(not run.stdout and run.returncode == normal.returncode, run.stderr[-400:])
    tape, pipe = annotations(origin.read_bytes(), root, case, handles)
    log = trace / "loader.log"
    log.write_bytes(run.stderr)
    projected = trace / "syscalls.log"
    projected.write_bytes(tape)
    write_json(
        trace / "capture.json",
        dict(
            case=case.name,
            returncode=run.returncode,
            pipe=pipe,
            loader_sha256=identity(log),
            origin_sha256=identity(origin),
            syscalls_sha256=identity(projected),
        ),
    )
    return dict(
        normal=normal.returncode,
        probe=probe.returncode,
        trace=normalize(case, run.stderr, tape, run.returncode),
    )


def scenario(
    root: Path, dest: Path, label: str, variants: dict[str, bytes], tools: Report
) -> None:
    case = CASES[label]
    paths = inputs(root, case)
    if label in variants:
        (root / SELECTED).write_bytes(variants[label])
    with ExitStack() as stack:
        handles = {}
        for key, path in paths.items():
            if key != "client":
                role = {LEFT: "left", RIGHT: "right"}.get(key, key)
                handles[role] = attach(stack, root, role, path)
        require(
            len({h["id"] for h in handles.values()}) == len(handles), "duplicate label"
        )
        require(
            len({(h["device"], h["inode"]) for h in handles.values()}) == len(handles),
            "expected distinct retained objects",
        )
        files = owners.inputs(root, case)
        record = capture(root, dest, case, handles)
        for name in ("client", "probe"):
            shutil.copyfile(root / name, dest / name)
        for h in handles.values():
            data = retained(h, root / h["path"])
            path = dest / h["path"]
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(data)
        row = compare(dest, case, dict(files=files, **record), False)
        stale = None
        if label in ALL_VARIANTS:
            x, y = ALL_VARIANTS[label].words[:2]
            require(
                row["values"] == [x, y] and row["exit"] == (16 * x + y) % 256,
                label,
            )
        if label == "old":
            changed = variants["new"]
            old = handles["late"]
            path = root / old["path"]
            pending = root / "pending"
            pending.write_bytes(changed)
            os.replace(pending, path)
            stale_file = dest / "stale" / SHARED
            stale_file.parent.mkdir()
            stale_file.write_bytes(path.read_bytes())
            require(stale_file.read_bytes() == changed != retained(old, None), label)
            current = alias.owner(stale_file, VARIANTS["new"])
            stale = dict(
                path=str(stale_file.relative_to(dest)),
                sha256=current["sha256"],
                values=current["values"],
                replaced="late",
            )
        write_json(
            dest / "manifest.json",
            dict(
                **tools,
                label=label,
                case=case.name,
                root=str(root),
                handles=handles,
                files=files,
                **record,
                stop=row["stop"],
                values=row["values"],
                stale=stale,
                client_sha256=identity(dest / "client"),
                probe_sha256=identity(dest / "probe"),
            ),
        )
        print(dest, row["stop"], row["values"], row["exit"])


def campaign(out: Path, compiler: str, std: str) -> None:
    def version(name: str) -> str:
        return subprocess.check_output([name, "--version"], text=True).splitlines()[0]

    tools = dict(
        standard=std,
        compiler=version(compiler),
        strace=version("strace"),
        linker=version("ld.bfd"),
        glibc=os.confstr("CS_GNU_LIBC_VERSION"),
    )
    with TemporaryDirectory() as temp, TemporaryDirectory() as other:
        root = Path(temp).resolve()
        require(not any(c in str(root) for c in ":; \t\r\n$"), "unexpected path")
        ordinary = tuple(
            case for case in dict.fromkeys(CASES.values()) if case != BOUNDARY
        )
        owners.build(root, compiler, std, cases=ordinary)
        boundary(root / BOUNDARY.name / "early")
        (root / BOUNDARY.name / "late").mkdir()
        fixed = owners.host(root)
        alternatives = {k: v for k, v in ALL_VARIANTS.items() if k != "old"}
        alias.build(Path(other), compiler, std, tuple(alternatives.values()))
        variants = {}
        for label, spec in alternatives.items():
            dso = Path(other) / spec.name / SHARED
            alias.owner(dso, spec)
            variants[label] = dso.read_bytes()
        for label in CASES:
            scenario(root, out / label, label, variants, tools)
        positions = offsets(out, ALL_VARIANTS)
        baseline = (out / "old" / SELECTED).read_bytes()
        for word, side in enumerate(("a", "b")):
            for i in range(4):
                expected = bytearray(baseline)
                expected[positions[word] + i] ^= 1
                require(
                    (out / f"{side}{i}" / SELECTED).read_bytes() == expected, (side, i)
                )
        require(owners.host(root) == fixed, "host changed")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--compiler", choices=("gcc", "clang"), default="gcc")
    args = parser.parse_args()
    out = args.out.resolve()
    if out.exists() and (not out.is_dir() or any(out.iterdir())):
        parser.error("use a new or empty output directory")
    campaign(out / "c17", args.compiler, "c17")
    campaign(out / "c++17", {"gcc": "g++", "clang": "clang++"}[args.compiler], "c++17")


if __name__ == "__main__":
    main()
