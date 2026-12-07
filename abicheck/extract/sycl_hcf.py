# SPDX-License-Identifier: Apache-2.0
"""AdaptiveCpp's device code container (HCF) embedded in a host binary.

A library built by AdaptiveCpp's single-pass compiler (``acpp
--acpp-targets=generic``) carries its device code as an HCF blob in read-only
data: a text tree of ``{.name`` / ``}.name`` nodes with ``key=value`` lines,
followed by the binary appendix it points into. Its ``.images`` node lists
each device image (``format``, ``variant``) with the ``SYCL_EXTERNAL``
functions the image exports and imports; its ``.kernels`` node names the
kernels, which AdaptiveCpp names after the kernel's lambda (never after a
kernel-name type), so no consumer can name one.

The facts land where the DPC++ reader puts its own: one image per HCF image
(target ``acpp-<variant>``) and one kernel-requirements row per image, with
its kernels and its exports. Nothing here loads the library.
"""

from __future__ import annotations

from typing import Any

from elftools.elf.elffile import ELFFile

__all__ = ["parse_hcf", "read_hcf"]

_GENERATOR = b"generator=hipSYCL SSCP"
_START = b"object-id="


def parse_hcf(text: str) -> dict[str, Any]:
    """The HCF text tree as nested dicts (``key=value`` lines as strings)."""
    root: dict[str, Any] = {}
    stack = [root]
    for line in text.splitlines():
        if line.startswith("{."):
            node: dict[str, Any] = {}
            stack[-1][line[2:]] = node
            stack.append(node)
        elif line.startswith("}."):
            if len(stack) == 1:
                break
            stack.pop()
        elif "=" in line:
            key, _, value = line.partition("=")
            stack[-1][key] = value
    return root


def _closed(text: str) -> bool:
    """Every ``{.name`` node closed by its own ``}.name``, innermost first: a
    blob cut short or closed out of order is not complete."""
    open_nodes: list[str] = []
    for line in text.splitlines():
        if line.startswith("{."):
            open_nodes.append(line[2:])
        elif line.startswith("}."):
            if not open_nodes or open_nodes.pop() != line[2:]:
                return False
    return not open_nodes


def _blobs(data: bytes) -> list[str]:
    out = []
    at = data.find(_GENERATOR)
    while at >= 0:
        start = data.rfind(_START, 0, at)
        end = data.find(b"\0", at)
        if start >= 0:
            # No terminating NUL: the blob runs to the section's end and is
            # kept, so a cut-short blob reads as incomplete, not as absent.
            stop = end if end > at else len(data)
            out.append(data[start:stop].decode("utf-8", "replace"))
        at = data.find(_GENERATOR, at + 1)
    return out


def read_hcf(
    elf: ELFFile,
) -> tuple[list[dict[str, str]], list[dict[str, Any]]]:
    """The HCF images and their kernel rows, empty for a non-AdaptiveCpp binary."""
    images: list[dict[str, str]] = []
    rows: list[dict[str, Any]] = []
    for section in elf.iter_sections():
        if section["sh_type"] != "SHT_PROGBITS" or not section["sh_flags"] & 0x2:
            continue
        data = section.data()
        if _GENERATOR not in data:
            continue
        for text in _blobs(data):
            tree = parse_hcf(text)
            nodes, kernel_node = tree.get("images", {}), tree.get("kernels", {})
            if (
                not _closed(text)
                or not isinstance(nodes, dict)
                or not isinstance(kernel_node, dict)
            ):
                # Malformed or cut short: one image of unknown coverage and a
                # row without an export list, so no export is decided.
                images.append({"section": "hcf", "target": "", "format": "unknown"})
                rows.append({"kernels": []})
                continue
            kernels = sorted(kernel_node)
            for name, image in nodes.items():
                if not isinstance(image, dict):
                    # A malformed image node: unknown coverage, exports undecided.
                    images.append({"section": "hcf", "target": "", "format": "unknown"})
                    rows.append({"kernels": kernels})
                    continue
                variant = image.get("variant", name.rsplit(".", 1)[-1])
                images.append(
                    {
                        "section": "hcf",
                        "target": f"acpp-{variant}",
                        "format": image.get("format", "unknown"),
                    }
                )
                row: dict[str, Any] = {"kernels": kernels}
                exports = image.get("exported-symbols", {})
                if isinstance(exports, dict):
                    # Absent (undecided) when the node is malformed.
                    row["exported_symbols"] = sorted(exports)
                rows.append(row)
    return images, rows
