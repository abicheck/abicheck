# SPDX-License-Identifier: Apache-2.0
"""Read a bounded subset of installed pkg-config consumer contracts.

This reader never calls pkg-config, follows Requires into a host installation
or forwards package-supplied path arguments. Only closed layout switches
can reach the header compiler. Missing evidence differs from empty Cflags.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from pathlib import Path

from abicheck._compiler_options import split_command_line

_LIMIT = 64 * 1024
_MAX_FILES = 128
_LIB = re.compile(r"lib([A-Za-z0-9_+.\-]+)\.so(?:\.\d+)*")
_LAYOUT = re.compile(
    r"-f(?:no-)?short-(?:wchar|enums)|-fpack-struct(?:=(?:1|2|4|8|16))?|-fno-pack-struct"
)
_DEFINE = re.compile(
    r"-D(?:_GLIBCXX_USE_CXX11_ABI=[01]|_FILE_OFFSET_BITS=(?:32|64)|_TIME_BITS=64|_GLIBCXX_DEBUG(?:=1)?)"
)
_VAR = re.compile(r"\$\{([A-Za-z0-9_.-]+)\}")


@dataclass(frozen=True)
class ConsumerLayout:
    libraries: frozenset[str]
    options: tuple[str, ...]
    source: str


def _expand(value: str, variables: dict[str, str]) -> str:
    # Do not resolve directories. They are used only to recognize an
    # ignored -I/-L argument. Bound work even for recursive substitutions.
    for _ in range(64):
        match = _VAR.search(value)
        if not match:
            return value
        replacement = variables.get(match[1])
        if replacement is None:
            raise ValueError("unresolved pkg-config variable")
        value = value[: match.start()] + replacement + value[match.end() :]
        if len(value) > _LIMIT:
            break
    raise ValueError("excessive pkg-config expansion")


def _tokens(text: str, variables: dict[str, str]) -> list[str]:
    return split_command_line(_expand(text, variables), cl_style=False)


def _options(tokens: list[str]) -> tuple[str, ...]:
    result = []
    it = iter(tokens)
    for token in it:
        if token in {"-I", "-isystem"}:
            if not (operand := next(it, None)) or operand.startswith("-"):
                raise ValueError("invalid pkg-config include operand")
        elif _LAYOUT.fullmatch(token) or _DEFINE.fullmatch(token):
            result.append(token)
        elif token.startswith("-I") or token in {"-pthread", "-fPIC", "-fpic"}:
            continue
        else:
            # In particular never reinterpret a plugin/driver argument,
            # response file or an unrecognized macro as layout evidence.
            raise ValueError("unsupported pkg-config Cflags")
    if len(result) > 32:
        raise ValueError("too many pkg-config layout switches")
    return tuple(result)


def parse_contract(data: str, source: str, names: set[str]) -> ConsumerLayout | None:
    variables = {"pcfiledir": "/pkgconfig"}
    fields: dict[str, str] = {}
    for line in data.replace("\\\r\n", "").replace("\\\n", "").splitlines():
        # A trailing pkg-config comment is not part of a variable or Cflags.
        line = re.split(r"(?<!\\)#", line, maxsplit=1)[0]
        if not line.strip():
            continue
        if match := re.fullmatch(r"\s*([\w.-]+)\s*([=:])\s*(.*)", line):
            key, sep, value = match.groups()
            table = variables if sep == "=" else fields
            if key in table:
                raise ValueError("duplicate pkg-config field")
            table[key] = value
        else:
            raise ValueError("invalid pkg-config line")
    libs = _tokens(fields.get("Libs", ""), variables)
    # Additional -l entries can describe dependencies. Never attribute
    # another component's Cflags to a library merely linked transitively.
    primary = next((token[2:] for token in libs if token.startswith("-l")), None)
    if primary is None or primary not in names:
        return None
    if not all(fields.get(k, "").strip() for k in ("Name", "Version", "Description")):
        raise ValueError("missing pkg-config identity")
    if not all(t.startswith(("-L", "-l")) or t == "-pthread" for t in libs):
        raise ValueError("unsupported pkg-config link specification")
    if any(
        fields.get(k, "").strip()
        for k in ("Requires", "Requires.private", "Cflags.private")
    ):
        raise ValueError("indirect pkg-config requirements")
    return ConsumerLayout(
        frozenset({primary}),
        _options(_tokens(fields.get("Cflags", ""), variables)),
        source,
    )


def _directories(root: Path) -> list[Path]:
    # The extractor has already checked archive containment. Do not walk
    # arbitrary subtrees or follow directory links in the extracted tree.
    result = []
    for prefix in (root, root / "usr", root / "usr/local"):
        if (
            prefix.is_symlink()
            or prefix.parent == root / "usr"
            and prefix.parent.is_symlink()
        ):
            continue
        for lib in ("lib", "lib64", "share"):
            base = prefix / lib
            if base.is_symlink() or not base.is_dir():
                continue
            result.append(base / "pkgconfig")
            if lib == "lib":
                result.extend(
                    p / "pkgconfig"
                    for p in base.iterdir()
                    if "-linux-" in p.name and not p.is_symlink() and p.is_dir()
                )
    return result


def installed_layout(root: Path, binaries: tuple[Path, ...]) -> ConsumerLayout | None:
    """Resolve a uniform public header context for all compared ELF members."""
    names = set()
    for binary in binaries:
        match = _LIB.fullmatch(binary.name)
        if not match:
            return None
        names.add(match[1])
    if not names or len(names) != len(binaries):
        return None
    matches = []
    count = 0
    for directory in _directories(root):
        if directory.is_symlink() or not directory.is_dir():
            continue
        for path in directory.glob("*.pc"):
            count += 1
            if count > _MAX_FILES:
                raise ValueError("too many pkg-config files")
            if path.is_symlink() or not path.is_file():
                raise ValueError("non-regular pkg-config file")
            with path.open("rb") as stream:
                content = stream.read(_LIMIT + 1)
            if len(content) > _LIMIT or b"\0" in content:
                raise ValueError("invalid pkg-config file size or contents")
            match_pc = parse_contract(content.decode(), path.name, names)
            if match_pc is not None:
                matches.append(match_pc)
    if not matches:
        return None
    if (
        any(sum(name in m.libraries for m in matches) != 1 for name in names)
        or len({m.options for m in matches}) != 1
    ):
        raise ValueError(
            "incomplete or ambiguous pkg-config layout for release members"
        )
    return ConsumerLayout(
        frozenset(names),
        matches[0].options,
        ", ".join(sorted(m.source for m in matches)),
    )
