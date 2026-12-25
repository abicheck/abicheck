# SPDX-License-Identifier: Apache-2.0
"""Splice the preprocessed run's evidence into a CastXML document.

The spliced payload is part of the cached document, so a cache hit carries the
calling-convention and hidden-declaration scans the parse made.
"""

from __future__ import annotations

import subprocess
from collections.abc import Callable, Sequence
from pathlib import Path
from xml.etree.ElementTree import Element, tostring

from ..preprocessor_branches import hidden_declarations_for_headers
from .calling_convention import calling_conventions_in
from .hidden_declarations import attach_hidden_declarations
from .preprocessed_text import attach_preprocessed_text, resolve_preprocessed_text
from .typedef_attributes import attach_marks

__all__ = ["record_calling_convention_macros"]


def record_calling_convention_macros(
    root: Element,
    cmd: list[str],
    out_xml: Path,
    work_dir: Path,
    run: Callable[..., subprocess.CompletedProcess[str]],
    headers: Sequence[Path] = (),
) -> None:
    present: dict[str, set[int]] = {}
    defined: set[str] = set()
    typedef_marks: dict[str, str] = {}
    table = resolve_preprocessed_text(
        cmd,
        root,
        work_dir,
        run,
        lambda t: bool(calling_conventions_in(t)),
        present,
        defined,
        headers[0] if len(headers) == 1 else None,
        typedef_marks,
    )
    if table is None:
        return
    extra = Element("_")
    attach_preprocessed_text(extra, table)
    attach_preprocessed_text(root, table)
    attach_marks(extra, typedef_marks)
    attach_marks(root, typedef_marks)
    hidden = hidden_declarations_for_headers(headers, present, defined)
    if hidden is not None:
        attach_hidden_declarations(extra, hidden)
        attach_hidden_declarations(root, hidden)
    data = out_xml.read_bytes()
    close_at = data.rfind(b"</")
    if close_at == -1:
        return
    payload = b"".join(tostring(el) for el in extra)
    out_xml.write_bytes(data[:close_at] + payload + data[close_at:])
