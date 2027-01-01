# SPDX-License-Identifier: Apache-2.0
"""Observe ordinary file-backed Linux mappings across renames, COW and reuse.

python -B -m formal.experiments.lifetime_native --origins /tmp/origins --out /tmp/lifetimes

Only a fresh probe is executed. Two archived DSOs supply data bytes for
disposable files, without dlopen, executable mappings or relocation. The
probe logs successful calls and observed bytes, including one child fault.
The independent replay below checks the log against the input images.
Visibility of later file writes in clean private mappings is a Linux
observation for these runs, outside the portable guarantees of MAP_PRIVATE.
"""

from __future__ import annotations

import argparse
import json
import os
import platform
import subprocess
from collections import Counter, defaultdict
from dataclasses import dataclass, field
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import Any

from . import alias_reads
from .data_relocation import write_json
from .discover_pairs import SELECTED, VARIANTS, offsets
from .live_tables import require
from .needed_graph import identity

PROBE = Path(__file__).with_name("lifetime_probe.c").resolve()
PAGE = 4096


@dataclass
class Page:
    key: int
    offset: int
    private: bytearray | None = None
    stored: set[int] = field(default_factory=set)


@dataclass
class _Replay:
    backing: dict[int, bytearray]
    paths: dict[int, int] = field(default_factory=dict)
    descriptors: dict[int, int] = field(default_factory=dict)
    histories: dict[int, list[int]] = field(default_factory=lambda: defaultdict(list))
    mapped: dict[int, Page] = field(default_factory=dict)
    seen: set[int] = field(default_factory=set)
    sources: Counter[str] = field(default_factory=Counter)

    def file(self, tag: str, args: list[int], n: int) -> None:
        if tag == "publish":
            path, key = args
            require(key in self.backing, n)
            self.paths[path] = key
        elif tag == "alias":
            src, dst = args
            require(dst not in self.paths, n)
            self.paths[dst] = self.paths[src]
        elif tag == "unlink":
            (path,) = args
            del self.paths[path]
        elif tag in ("acquire", "dup"):
            src, fd = args
            require(fd >= 3 and fd not in self.descriptors, n)
            key = (self.paths if tag == "acquire" else self.descriptors)[src]
            self.descriptors[fd] = key
            self.histories[fd].append(key)
        elif tag == "close":
            (fd,) = args
            del self.descriptors[fd]
        elif tag == "write":
            fd, position, value = args
            self.backing[self.descriptors[fd]][position] = value

    def mapping(self, tag: str, args: list[int], n: int) -> None:
        if tag == "map":
            fd, start, size, off = args
            key = self.descriptors[fd]
            require(size > 0 and start % PAGE == size % PAGE == off % PAGE == 0, n)
            # The last reservation page can include bytes beyond EOF.
            require(off + size - PAGE < len(self.backing[key]), n)
            for delta in range(0, size, PAGE):
                base = start + delta
                self.mapped[base] = Page(key, off + delta)
                self.seen.add(base)
        elif tag == "unmap":
            start, size = args
            require(start % PAGE == size % PAGE == 0 and size > 0, n)
            for base in range(start, start + size, PAGE):
                del self.mapped[base]
        elif tag == "fault":
            (address,) = args
            base = address - address % PAGE
            require(base in self.seen and base not in self.mapped, n)

    def access(self, tag: str, args: list[int], n: int) -> None:
        address, value = args
        index = address % PAGE
        page = self.mapped[address - index]
        data = self.backing[page.key]
        require(page.offset + index < len(data), n)
        if tag == "store":
            if page.private is None:
                page.private = data[page.offset : page.offset + PAGE]
            page.private[index] = value
            page.stored.add(index)
        elif page.private is None:
            require(data[page.offset + index] == value, n)
            self.sources["file"] += 1
        else:
            require(page.private[index] == value, n)
            self.sources["store" if index in page.stored else "snapshot"] += 1

    def finish(self, images: dict[int, bytes], counts: Counter[str]) -> dict[str, Any]:
        require(
            not self.descriptors
            and not self.paths
            and not self.mapped
            and self.backing == images,
            "cleanup",
        )
        require([1, 2, 1] in self.histories.values() and counts["fault"] == 1, counts)
        require(set(self.sources) == {"file", "store", "snapshot"}, self.sources)
        return dict(
            events=sum(counts.values()),
            counts=counts,
            read_sources=self.sources,
            descriptor_keys=self.histories,
        )


def replay(raw: bytes, images: dict[int, bytes]) -> dict[str, Any]:
    """Follow each fd lifetime and each mapping separately, including aliases."""
    state = _Replay({k: bytearray(data) for k, data in images.items()})
    counts: Counter[str] = Counter()
    require(raw.endswith(b"\n"), "incomplete log")
    for n, line in enumerate(raw.decode("ascii").split("\n")[:-1], 1):
        tag, *fields = line.split(" ")
        require(all(f.isdecimal() for f in fields), line)
        args = [int(v) for v in fields]
        counts[tag] += 1
        if tag in ("publish", "alias", "unlink", "acquire", "dup", "close", "write"):
            state.file(tag, args, n)
        elif tag in ("map", "unmap", "fault"):
            state.mapping(tag, args, n)
        elif tag in ("store", "read"):
            state.access(tag, args, n)
        else:
            raise ValueError(line)
    return state.finish(images, counts)


def run(origin: Path, out: Path, cc: str, std: str) -> None:
    out.mkdir(parents=True)
    positions = offsets(origin, VARIANTS)
    require(positions == [8188, 8192], positions)
    images = {}
    digests = {}
    for key, (name, spec) in enumerate(VARIANTS.items(), 1):
        path = origin / name / SELECTED
        manifest = json.loads((origin / name / "manifest.json").read_bytes())
        facts = alias_reads.owner(path, spec)
        digest = manifest["handles"]["late"]["sha256"]
        data = path.read_bytes()
        require(facts["sha256"] == digest and 3 * PAGE < len(data) <= 4 * PAGE, name)
        saved = out / f"{name}.so"
        saved.write_bytes(data)
        require(identity(saved) == digest, saved)
        images[key] = data
        digests[name] = digest
    flags = [
        "-std=" + std,
        "-x",
        "c" if std == "c17" else "c++",
        "-O2",
        "-Wall",
        "-Wextra",
        "-Werror",
    ]
    with TemporaryDirectory() as temp:
        root = Path(temp)
        for key, filename in ((1, "a.raw"), (2, "b.raw")):
            (root / filename).write_bytes(images[key])
        exe = root / "probe"
        subprocess.run([cc, *flags, PROBE, "-o", exe], cwd=root, check=True, timeout=30)
        proc = subprocess.run(
            [exe], cwd=root, env={"LC_ALL": "C"}, capture_output=True, timeout=15
        )
        require(
            proc.returncode == 0 and not proc.stderr, (proc.returncode, proc.stderr)
        )
    result = replay(proc.stdout, images)
    event_log = out / "events.log"
    event_log.write_bytes(proc.stdout)
    compiler = subprocess.check_output([cc, "--version"], text=True).splitlines()[0]
    write_json(
        out / "receipt.json",
        dict(
            **result,
            compiler=compiler,
            flags=flags,
            kernel=platform.release(),
            probe_source_sha256=identity(PROBE),
            events_sha256=identity(event_log),
            files_sha256=digests,
            lengths=[len(x) for x in images.values()],
            file_offsets=positions,
            virtual_offsets=[12284, 12288],
            fault_signal="SIGSEGV/SEGV_MAPERR",
        ),
    )
    print(out, result["events"], result["read_sources"])


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--origins", type=Path, required=True)
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()
    require(
        platform.system() == "Linux"
        and platform.machine() == "x86_64"
        and os.sysconf("SC_PAGE_SIZE") == PAGE,
        "requires Linux x86-64 with 4 KiB pages",
    )
    if args.out.exists() and (not args.out.is_dir() or any(args.out.iterdir())):
        parser.error("use a fresh output directory")
    for family, cxx in (("gcc", "g++"), ("clang", "clang++")):
        for std, cc in (("c17", family), ("c++17", cxx)):
            run(args.origins / family / std, args.out / family / std, cc, std)


if __name__ == "__main__":
    main()
