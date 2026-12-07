"""Discover option spellings advertised by the selected compiler driver."""

import os
import re
import subprocess
from typing import TypedDict


class OptionInventory(TypedDict):
    compiler: str
    target: str
    options: dict[str, list[str]]


def integer_level_matches(value: str, levels: tuple[int, ...]) -> bool:
    """Match GCC's unsigned levels in decimal, hex and binary spellings."""
    notation = "d"
    if value.lower().startswith(("0b", "0x")):
        notation, value = value[1].lower(), value[2:]
    if not value:
        return False
    digits = value.lstrip("0") or "0"
    return any(format(level, notation) == digits for level in levels)


def option_inventory(compiler: str, *, include_c: bool = False) -> OptionInventory:
    def help_text(*args: str) -> str:
        return subprocess.check_output(
            [compiler, *args], text=True, env={**os.environ, "LC_ALL": "C"}
        )

    version = help_text("--version").splitlines()[0]
    groups: dict[str, tuple[str, ...]]
    if "clang" in version.lower():
        groups = {"driver": ("--help-hidden",)}
    else:
        groups = {"driver": ("--help",)}
        for group in (
            "c++",
            "common",
            "target",
            "warnings",
            "optimizers",
            "params",
            "undocumented",
        ):
            groups[group] = ("-Q", "--help=" + group)
        if include_c:
            groups["c"] = (
                "-Q",
                "--help=c",
                "-x",
                "c",
                "-c",
                os.devnull,
                "-o",
                os.devnull,
            )
    entries: dict[str, list[str]] = {}
    for group, args in groups.items():
        for line in help_text(*args).splitlines():
            match = re.match(r"^\s+(-[^\s]+)", line)
            if match:
                entries.setdefault(match[1], []).append(group)
    if not entries:
        raise ValueError(f"{compiler} returned no option spellings")
    return {
        "compiler": version,
        "target": help_text("-dumpmachine").strip(),
        "options": entries,
    }


def optimizer_toggles(compiler: str, std: str) -> dict[str, list[str]]:
    """Change one boolean option away from its GCC-reported baseline."""
    lines = subprocess.check_output(
        [
            compiler,
            "-std=" + std,
            "-fPIC",
            "-x",
            "c++",
            "-c",
            os.devnull,
            "-o",
            os.devnull,
            "-Q",
            "--help=optimizers",
        ],
        text=True,
        env={**os.environ, "LC_ALL": "C"},
    ).splitlines()
    trials: dict[str, list[str]] = {}
    for line in lines:
        match = re.fullmatch(r"\s*(-f[\w-]+)\s+\[(enabled|disabled)\]\s*", line)
        if match:
            spelling, state = match.groups()
            if state == "disabled":
                flag = spelling
            elif spelling.startswith("-fno-"):
                flag = "-f" + spelling[5:]
            else:
                flag = "-fno-" + spelling[2:]
            trials.setdefault(flag, []).append(spelling)
    if not trials:
        raise ValueError("no boolean optimizer states in GCC help")
    return trials
