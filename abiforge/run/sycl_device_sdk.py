# SPDX-License-Identifier: Apache-2.0
"""Build the device-interface states with DPC++ and read the facts back.

The readers are the compiler's own text outputs and LLVM tools, never the checker:

* ``-save-temps`` keeps the property file that ``sycl-post-link`` writes for each
  image;
* ``readelf`` finds the images in the built library, and ``llvm-spirv --to-text``
  prints a SPIR-V one.

:func:`differences` compares them with the model's :class:`Device`. The library
that ``model/sycl_device_image.py`` writes goes through ``llvm-spirv`` too.
"""

from __future__ import annotations

import re
import subprocess
from dataclasses import dataclass
from pathlib import Path

import zstandard

from abiforge.model.sycl_device_image import Device, property_sets, spirv
from abiforge.model.sycl_device_space import library
from abiforge.model.sycl_device_states import device

_ALPHABET = "ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789+/"
#: Facts that no old client reads: the optimization level, and the name of the
#: device that an ahead-of-time image was compiled for.
_BUILD_NOTES = {"SYCL/misc properties", "compile_target"}
_ZSTD = b"\x28\xb5\x2f\xfd"
Interface = dict[str, dict[str, object]]


def build(family: str, state: str, directory: Path, compiler: str) -> Path:
    """The state's library, with the compiler's property files next to it."""
    built = directory / "lib.so"
    if built.exists():
        return built
    directory.mkdir(parents=True, exist_ok=True)
    text = library(family, state)
    (directory / "api.h").write_text(text.header)
    (directory / "lib.cpp").write_text(text.source)
    command = [compiler, "-fsycl", "-fPIC", "-shared", "-save-temps=obj", *text.flags]
    done = subprocess.run(
        [*command, "lib.cpp", "-o", "lib.so"],
        cwd=directory,
        capture_output=True,
        text=True,
    )
    if done.returncode:
        raise RuntimeError(f"{family} {state}: {done.stderr[:2000]}")
    for path in directory.iterdir():
        if path.suffix in (".ii", ".bc", ".s", ".o", ".out"):
            path.unlink()
    return built


def _bytes(text: str) -> bytes:
    """The property file's base64: six bits for each letter, lowest first."""
    bits = sum(_ALPHABET.index(letter) << (6 * i) for i, letter in enumerate(text))
    return bits.to_bytes((6 * len(text) + 7) // 8, "little")[: 6 * len(text) // 8]


def read_properties(path: Path) -> dict[str, dict[str, bytes | int]]:
    sets: dict[str, dict[str, bytes | int]] = {}
    current: dict[str, bytes | int] = {}
    for line in path.read_text(encoding="utf-8").splitlines():
        if line.startswith("["):
            current = sets.setdefault(line[1:-1], {})
            continue
        name, _, value = line.rpartition("=")
        kind, _, content = value.partition("|")
        if name not in _BUILD_NOTES:
            current[name] = int(content) if kind == "1" else _bytes(content)
    return {name: rows for name, rows in sets.items() if name not in _BUILD_NOTES}


def _tools(compiler: str) -> Path:
    listed = subprocess.run(
        [compiler, "--print-prog-name=llvm-spirv"],
        capture_output=True,
        text=True,
        check=True,
    ).stdout.strip()
    return Path(listed).parent


def _module_text(module: Path, compiler: str) -> str:
    text = module.with_suffix(".txt")
    subprocess.run(
        [_tools(compiler) / "llvm-spirv", "--to-text", module, "-o", text],
        check=True,
        capture_output=True,
    )
    return text.read_text()


@dataclass(frozen=True)
class Image:
    target: str
    data: bytes
    compressed: bool


def images(built: Path) -> list[Image]:
    """The library's device images, by the ELF sections that hold them."""
    listing = subprocess.run(
        ["readelf", "-SW", built], capture_output=True, text=True, check=True
    ).stdout
    library_bytes = built.read_bytes()
    found = []
    for match in re.finditer(
        r"__CLANG_OFFLOAD_BUNDLE__sycl-(\S+)\s+\w+\s+\w+\s+(\w+)\s+(\w+)", listing
    ):
        start, size = int(match[2], 16), int(match[3], 16)
        data = library_bytes[start : start + size]
        compressed = data.startswith(_ZSTD)
        if compressed:
            data = zstandard.ZstdDecompressor().decompressobj().decompress(data)
        found.append(Image(match[1], data, compressed))
    return found


def _together(parts: list[object]) -> object:
    """An array of one element or a struct of one member has that part's layout."""
    return parts[0] if len(parts) == 1 else tuple(parts)


def _interface(text: str) -> Interface:
    """The entry points, exports and required sizes of one SPIR-V text."""
    types: dict[str, object] = {}
    entries, exports = {}, {}
    by_value: set[str] = set()
    sizes: dict[str, int] = {}
    functions: dict[str, tuple[object, list[tuple[str, object]]]] = {}
    variables: dict[str, object] = {}
    constants: dict[str, int] = {}
    current = ""
    for line in text.splitlines():
        match line.split()[1:]:
            case ["EntryPoint", "6", function, name, *_]:
                entries[function] = name.strip('"')
            case ["Decorate", target, "LinkageAttributes", name, "Export"]:
                exports[target] = name.strip('"')
            case ["Decorate", target, "FuncParamAttr", "2"]:
                by_value.add(target)
            case ["ExecutionMode", function, "35", size]:
                sizes[function] = int(size)
            case ["Constant", _, name, value, *_]:
                constants[name] = int(value)
            case ["TypeInt", name, width, _]:
                types[name] = f"i{width}"
            case ["TypeFloat", name, width]:
                types[name] = f"f{width}"
            case ["TypeVoid", name]:
                types[name] = "void"
            case ["TypeVector", name, element, count]:
                types[name] = (types[element],) * int(count)
            case ["TypeArray", name, element, count]:
                types[name] = _together([types[element]] * constants[count])
            case ["TypeStruct", name, *members]:
                types[name] = _together([types.get(m, "?") for m in members])
            case ["TypePointer", name, storage, target]:
                types[name] = {"5": "global", "4": "local", "8": "ptr"}.get(
                    storage, ("private", types.get(target))
                )
                if storage == "5":
                    variables[f"to {name}"] = types.get(target)
            case ["Variable", kind, name, "5", *_]:
                variables[name] = variables[f"to {kind}"]
            case ["Function", result, name, *_]:
                current = name
                functions[current] = types[result], []
            case ["FunctionParameter", kind, name]:
                functions[current][1].append((name, types[kind]))
    records = {("i32", "i32"): "record", "i64": "offset"}
    kernels: dict[str, object] = {}
    for function, name in entries.items():
        shapes = [
            records.get(shape[1], shape[1])
            if parameter in by_value and isinstance(shape, tuple)
            else shape
            for parameter, shape in functions[function][1]
        ]
        kernels[name] = shapes, sizes.get(function, 0)
    return {
        "kernels": kernels,
        "functions": {
            name: (functions[key][0], [shape for _, shape in functions[key][1]])
            for key, name in exports.items()
            if key in functions
        },
        "globals": {
            name: variables[key] for key, name in exports.items() if key in variables
        },
    }


def differences(family: str, state: str, built: Path, compiler: str) -> list[str]:
    """Where the model's facts and DPC++'s library disagree."""
    stated: Device = device(family, state)
    problems = []
    written = property_sets(stated)
    files = sorted(built.parent.glob("*.prop"))
    if len(files) != len(stated.targets):
        problems.append(f"{len(files)} images for {stated.targets}")
    for path in files:
        read = read_properties(path)
        for name in sorted(read.keys() | written.keys()):
            if read.get(name) != written.get(name):
                problems.append(
                    f"{path.name} {name}: {read.get(name)} is not {written.get(name)}"
                )
    found = images(built)
    if {(image.target, image.compressed) for image in found} != {
        (target, stated.compressed) for target in stated.targets
    }:
        problems.append(f"images {[(i.target, i.compressed) for i in found]}")
    modules = [image for image in found if image.target == "spir64"]
    if not modules:
        return problems
    shown = []
    for name, data in ("built", modules[0].data), ("stated", spirv(stated)):
        module = built.parent / f"{name}.spv"
        module.write_bytes(data)
        shown.append(_interface(_module_text(module, compiler)))
    real, own = shown
    problems += [
        f"SPIR-V {part}: {real[part]} is not {own[part]}"
        for part in real
        if real[part] != own[part]
    ]
    return problems
