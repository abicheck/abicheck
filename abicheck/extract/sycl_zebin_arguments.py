# SPDX-License-Identifier: Apache-2.0
"""Read explicit kernel arguments from Intel GPU AOT Zebin images."""

from __future__ import annotations

import re
import struct
from collections import defaultdict
from io import BytesIO
from typing import Any

import yaml
from elftools.common.exceptions import ELFError
from elftools.elf.elffile import ELFFile
from yaml.tokens import AliasToken

from ..model.yaml_strict import load_strict_yaml
from .sycl_image_payload import MAX_IMAGE_BYTES, read_elf_image_section

# Intel compute-runtime zebin_elf.h and hw_ip_version.h.
_ELF64_LE = b"\x7fELF\x02\x01"
_EM_INTELGT = 205
_SHT_ZEBIN_ZEINFO = 0xFF000011
_PRODUCT_CONFIG = 6
_MAX_SECTIONS = 8192
_MAX_NOTE = 1 << 16
_MAX_ZEINFO = 2 << 20
_MAX_ARGUMENT_SIZE = (1 << 16) - 1
_IMAGE_RESOURCE_TYPES = {
    "image_1d": "image1d_t",
    "image_1d_array": "image1d_array_t",
    "image_buffer": "image1d_buffer_t",
    "image_2d": "image2d_t",
    "image_2d_array": "image2d_array_t",
    "image_3d": "image3d_t",
}
_IMAGE_RESOURCE_ACCESS = {
    "readonly": "read_only",
    "writeonly": "write_only",
    "readwrite": "read_write",
}


def is_zebin_header(data: bytes) -> bool:
    return (
        len(data) >= 20
        and data.startswith(_ELF64_LE)
        and struct.unpack_from("<H", data, 18)[0] == _EM_INTELGT
    )


def read_zebin_arguments(
    data: bytes, *, include_layout: bool = True
) -> tuple[str, dict[str, list[str] | None] | None]:
    """Return the product IP version and per-kernel ABI shapes.

    An empty IP version or a None layout means the evidence is unavailable.
    """
    if len(data) > MAX_IMAGE_BYTES or not is_zebin_header(data):
        return "", None
    try:
        elf = ELFFile(BytesIO(data))
        if not 0 < elf.num_sections() <= _MAX_SECTIONS:
            return "", None
        notes = read_elf_image_section(
            elf, data, ".note.intelgt.compat", "SHT_NOTE", _MAX_NOTE
        )
        product = _product_ip_version(notes)
        if not product:
            return "", None
        if not include_layout:
            return product, None
        zeinfo = read_elf_image_section(
            elf, data, ".ze_info", _SHT_ZEBIN_ZEINFO, _MAX_ZEINFO
        )
    except (ELFError, IndexError, ValueError, struct.error):
        return "", None
    return product, _kernel_shapes(zeinfo)


def _product_ip_version(notes: bytes) -> str:
    config = None
    pos = 0
    while pos + 12 <= len(notes):
        name_size, desc_size, kind = struct.unpack_from("<3I", notes, pos)
        pos += 12
        desc = pos + ((name_size + 3) & ~3)
        end = desc + ((desc_size + 3) & ~3)
        if end > len(notes):
            return ""
        if kind == _PRODUCT_CONFIG and notes[pos : pos + name_size] == b"IntelGT\0":
            if config is not None or desc_size != 4:
                return ""
            (config,) = struct.unpack_from("<I", notes, desc)
        pos = end
    if pos != len(notes) or not config or config & 0x3FC0:
        return ""
    architecture, release, revision = config >> 22, (config >> 14) & 0xFF, config & 0x3F
    return f"{architecture}.{release}.{revision}" if architecture else ""


def _kernel_shapes(zeinfo: bytes) -> dict[str, list[str] | None] | None:
    if not zeinfo:
        return None
    try:
        text = zeinfo.rstrip(b"\0").decode("utf-8")
        if any(isinstance(token, AliasToken) for token in yaml.scan(text)):
            return None
        contents = load_strict_yaml(text, error=ValueError)
    except (ValueError, yaml.YAMLError, RecursionError):
        return None
    if not isinstance(contents, dict):
        return None
    version, kernels = contents.get("version"), contents.get("kernels")
    if not isinstance(version, str) or not re.fullmatch(r"1\.[0-9]+", version):
        return None
    if not isinstance(kernels, list):
        return None
    shapes: dict[str, list[str] | None] = {}
    for kernel in kernels:
        if not isinstance(kernel, dict) or not isinstance(
            name := kernel.get("name"), str
        ):
            return None
        if not name or name in shapes:
            return None
        shapes[name] = _argument_shape(kernel.get("payload_arguments"))
    return shapes


def _argument_shape(payload: Any) -> list[str] | None:
    if not isinstance(payload, list):
        return None
    explicit: dict[int, list[dict[str, Any]]] = defaultdict(list)
    for entry in payload:
        if not isinstance(entry, dict) or not isinstance(
            kind := entry.get("arg_type"), str
        ):
            return None
        index = entry.get("arg_index", -1)
        if type(index) is not int or index < -1:
            return None
        if index == -1 and kind not in {"arg_bypointer", "arg_byvalue"}:
            continue  # Intel's implicit payload fields have no explicit argument index.
        if (
            index < 0
            or not _unsigned(entry.get("offset"))
            or not _size(entry.get("size"))
        ):
            return None
        explicit[index].append(entry)
    if sorted(explicit) != list(range(len(explicit))):
        return None
    shapes = [_explicit_arg(entries) for _, entries in sorted(explicit.items())]
    if any(shape is None for shape in shapes):
        return None
    return [shape for shape in shapes if shape is not None]


def _explicit_arg(entries: list[dict[str, Any]]) -> str | None:
    first = entries[0]
    if len(entries) == 1 and first["arg_type"] == "arg_bypointer":
        address_space = first.get("addrspace")
        if first.get("addrmode") == "stateless" and address_space in (
            "global",
            "constant",
        ):
            return f"pointer<{address_space}>:{first['size']}B"
        return _bindless_resource(first)
    size = 0
    for index, entry in enumerate(entries):
        # Zebin omits the optional is_ptr tag for ordinary by-value payloads.
        if entry["arg_type"] != "arg_byvalue" or (
            "is_ptr" in entry and entry["is_ptr"] is not False
        ):
            return None
        source = entry.get("source_offset", 0 if index == 0 else None)
        if not _unsigned(source):
            return None
        # The runtime derives the input width from the highest source byte.
        # Cross-thread destination offsets are internal to the compiled kernel.
        size = max(size, source + entry["size"])
    return f"byval:{size}B" if size <= _MAX_ARGUMENT_SIZE else None


def _bindless_resource(entry: dict[str, Any]) -> str | None:
    # A binding index locates the resource inside the image. The caller's
    # argument shape is the bindless handle and the resource it represents.
    if entry.get("addrmode") != "bindless" or entry["size"] != 8:
        return None
    if entry.get("addrspace") == "image":
        kind, access = entry.get("image_type"), entry.get("access_type")
        if isinstance(kind, str) and isinstance(access, str):
            name = _IMAGE_RESOURCE_TYPES.get(kind)
            qualifier = _IMAGE_RESOURCE_ACCESS.get(access)
            if name is not None and qualifier is not None:
                return f"{name}[{qualifier}]:8B"
    if (
        entry.get("addrspace") == "sampler"
        and entry.get("sampler_type") == "texture"
        and _unsigned(entry.get("sampler_index"))
    ):
        return "sampler_t:8B"
    return None


def _unsigned(value: Any) -> bool:
    return type(value) is int and 0 <= value <= _MAX_ARGUMENT_SIZE


def _size(value: Any) -> bool:
    return _unsigned(value) and bool(value)
