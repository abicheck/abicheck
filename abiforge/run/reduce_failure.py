# SPDX-License-Identifier: Apache-2.0
"""Reduce a reproducible failure without replacing it by another fault."""

from __future__ import annotations

import argparse
import json
import subprocess
from collections.abc import Callable
from dataclasses import asdict, dataclass
from pathlib import Path
from tempfile import TemporaryDirectory

Axes = dict[str, tuple[str, ...]]


@dataclass(frozen=True)
class Failure:
    phase: str
    rule: str
    owner: str
    expected: tuple[str, ...]
    observed: tuple[str, ...]


@dataclass(frozen=True)
class Reduction:
    axes: Axes
    cause: Failure
    trials: int
    single_deletion_minimal: bool


def reduce(
    axes: Axes,
    replay: Callable[[Axes, Path], Failure | None],
    out: Path,
    budget: int = 64,
) -> Reduction:
    """Each runner must supply a standalone witness and return None for invalid inputs."""
    if budget < 0:
        raise ValueError("negative budget")
    out.mkdir(parents=True)
    current = dict(axes)

    def attempt(candidate: Axes) -> Failure | None:
        with TemporaryDirectory(dir=out) as scratch:
            return replay(candidate, Path(scratch))

    cause = attempt(current)
    if cause is None:
        raise ValueError("no initial failure")
    count = 0
    complete = False
    while True:
        improved = False
        exhausted = False
        for axis, values in current.items():
            for index in range(len(values)):
                if count >= budget:
                    exhausted = True
                    break
                candidate = {**current, axis: values[:index] + values[index + 1 :]}
                count += 1
                if attempt(candidate) == cause:
                    current = candidate
                    improved = True
                    break
            if improved or exhausted:
                break
        if not improved:
            complete = not exhausted
            break
    witness = out / "witness"
    witness.mkdir()
    if replay(current, witness) != cause:
        raise ValueError("failure did not recur in isolation")
    result = Reduction(current, cause, count, complete)
    (out / "reduction.json").write_text(json.dumps(asdict(result), indent=2))
    return result


def external(command: list[str]) -> Callable[[Axes, Path], Failure | None]:
    """Pass only an explicit command, without a shell. JSON is data."""
    if not command:
        raise ValueError("missing observer command")

    def replay(axes: Axes, work: Path) -> Failure | None:
        (work / "axes.json").write_text(json.dumps(axes))
        subprocess.run([*command, str(work.resolve())], check=True, timeout=600)
        data = json.loads((work / "failure.json").read_bytes())
        if data is None:
            return None
        if not isinstance(data, dict) or set(data) != {
            "phase",
            "rule",
            "owner",
            "expected",
            "observed",
        }:
            raise ValueError("invalid observation")
        if not all(
            isinstance(data[key], str) and data[key]
            for key in ("phase", "rule", "owner")
        ):
            raise ValueError("invalid identity")
        for key in ("expected", "observed"):
            if not isinstance(data[key], list) or not all(
                isinstance(v, str) for v in data[key]
            ):
                raise ValueError("invalid evidence")
            data[key] = tuple(data[key])
        if data["expected"] == data["observed"]:
            raise ValueError("expected a disagreement")
        return Failure(**data)

    return replay


def load_axes(path: Path) -> Axes:
    raw = json.loads(path.read_bytes())
    if not isinstance(raw, dict) or not all(
        isinstance(items, list) and all(isinstance(v, str) for v in items)
        for items in raw.values()
    ):
        raise ValueError("expected named arrays of strings")
    return {key: tuple(items) for key, items in raw.items()}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--budget", type=int, default=64)
    parser.add_argument("out", type=Path)
    parser.add_argument("axes", type=Path)
    parser.add_argument("observer", nargs=argparse.REMAINDER)
    args = parser.parse_args()
    reduce(
        load_axes(args.axes), external(args.observer), args.out.resolve(), args.budget
    )
