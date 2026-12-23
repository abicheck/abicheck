# SPDX-License-Identifier: Apache-2.0
"""Ask CastXML for facts emitted only after template instantiation.

Keep the supplementary translation unit separate. Only facts about the exact
specialization requested here can enter the snapshot, never its synthesized
members, implicit exports or incidental dependencies.
"""

from __future__ import annotations

import logging
import re
import subprocess
import time
from collections.abc import Callable, Sequence
from pathlib import Path
from xml.etree.ElementTree import Element, ParseError, SubElement

from ....storage.castxml_xml import parse_castxml_xml
from .context import CastxmlParserContext
from .location import qualified_name
from .template_evidence import template_entries

log = logging.getLogger(__name__)
_MAX_INSTANCES = 32
_MAX_ATTEMPTS = 7


def _candidates(root: Element, headers: Sequence[Path]) -> dict[str, str]:
    """Select public namespace templates with a concrete type argument list."""
    paths = {str(h.resolve()) for h in headers}
    files = {f.get("id") for f in root.iterfind("File") if f.get("name") in paths}
    if not files:
        return {}
    if not any(
        n.tag in {"ClassTemplate", "VarTemplate"} and n.get("file") in files
        for n in root
    ):
        return {}
    ctx = CastxmlParserContext(root, set(), set())
    ctx.id_map = {e.attrib["id"]: e for e in root if "id" in e.attrib}
    candidates = {}
    for node in root:
        if (
            node.tag not in {"ClassTemplate", "VarTemplate"}
            or node.get("file") not in files
        ):
            continue
        parent = ctx.id_map.get(node.get("context", ""))
        if parent is None or parent.tag != "Namespace" or not node.get("id"):
            continue
        if node.tag == "ClassTemplate" and node.get("defined") != "1":
            continue
        params = node.findall("TemplateParameter")
        if (
            not params
            or len(params) > 8
            or any(p.get("kind") != "type" for p in params)
        ):
            continue
        name = qualified_name(ctx, node)
        if not all(
            re.fullmatch(r"[A-Za-z_]\w*", part, re.ASCII) for part in name.split("::")
        ):
            continue
        subject = name + "<" + ", ".join(["int"] * len(params)) + ">"
        candidates[subject] = node.attrib["id"]
        if len(candidates) >= _MAX_INSTANCES:
            break
    return candidates


def _observations(root: Element, requested: dict[str, str]) -> list[Element]:
    ctx = CastxmlParserContext(root, set(), set())
    ctx.build_id_map()
    owners: set[str] = set()
    rows = []
    for node in root:
        if node.get("instantiation") != "implicit":
            continue
        name = node.get("canonical_name", "")
        if name not in requested:
            continue
        row = Element("AbicheckTemplateInstance", name=name, template=requested[name])
        if node.tag in {"Struct", "Class", "Union"} and not node.get("incomplete"):
            owners.add(node.attrib["id"])
            value = node.get("aggregate")
            if value not in {"0", "1", "true", "false"}:
                continue
            row.set(
                "aggregate", "aggregate" if value in {"1", "true"} else "non-aggregate"
            )
        elif node.tag == "Variable" and node.get("language_linkage"):
            row.set(
                "storage",
                "thread_local" if node.get("thread_local") == "1" else "ordinary",
            )
        else:
            continue
        rows.append(row)
    for key, defaults, header in template_entries(ctx, owners):
        if defaults is None:
            continue
        row = Element("AbicheckNestedTemplate", key=key, header=header)
        for value in defaults:
            param = SubElement(row, "Parameter")
            if value is not None:
                param.set("default", value)
        rows.append(row)
    return rows


def probe_instances(
    root: Element,
    headers: Sequence[Path],
    cmd: list[str],
    run: Callable[..., subprocess.CompletedProcess[str]],
) -> list[Element]:
    """Split rejected batches within a fixed budget. Never infer facts on failure."""
    if root.get("template_definitions") != "1":
        return []
    candidates = _candidates(root, headers)
    if not candidates:
        return []
    aggregate = Path(cmd[-1])
    probe = aggregate.with_name("instances.hpp")
    source = aggregate.read_bytes()
    deadline = time.monotonic() + 15
    pending = [list(candidates)]
    rows = []
    for attempt in range(_MAX_ATTEMPTS):
        remaining = deadline - time.monotonic()
        if not pending or remaining <= 0:
            break
        batch = pending.pop(0)
        output = probe.with_suffix(f".{attempt}.xml")
        declarations = "".join(
            f'static_assert(sizeof(::{name}) > 0, "");\n' for name in batch
        )
        try:
            probe.write_bytes(source + b"\n" + declarations.encode("ascii"))
            result = run([*cmd[:-2], str(output), str(probe)], timeout=remaining)
            if result.returncode:
                if len(batch) > 1:
                    mid = len(batch) // 2
                    pending.extend((batch[:mid], batch[mid:]))
                continue
            rows.extend(
                _observations(
                    parse_castxml_xml(output),
                    {name: candidates[name] for name in batch},
                )
            )
        except (OSError, subprocess.TimeoutExpired, ParseError) as exc:
            log.debug("CastXML template probe unavailable: %s", exc)
            break
    return rows
