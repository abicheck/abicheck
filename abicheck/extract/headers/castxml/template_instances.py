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
from collections import deque
from collections.abc import Callable, Sequence
from pathlib import Path
from xml.etree.ElementTree import Element, ParseError, SubElement

from ....storage.castxml_xml import parse_castxml_xml
from .context import CastxmlParserContext
from .location import qualified_name
from .template_evidence import template_entries

log = logging.getLogger(__name__)
_BATCH_SIZE = 32
_MAX_ATTEMPTS = 32


def _subjects(name: str, params: list[Element]) -> tuple[str, ...]:
    """Generate only validated identifiers and fixed compiler literals."""
    if not params or len(params) > 8:
        return ()
    subjects = []
    for typ, number in (("int", "2"), ("char", "1"), ("double", "0"), ("long", "4")):
        args = []
        for param in params:
            kind = param.get("kind")
            if kind == "type":
                args.append(typ)
            elif kind == "non-type":
                if param.get("type_spelling") == "bool":
                    args.append("false" if number == "0" else "true")
                else:
                    args.append(number)
            elif kind == "template" and re.fullmatch(
                r"[A-Za-z_]\w*", param.get("default", ""), re.ASCII
            ):
                args.append(param.attrib["default"])
            else:
                return ()
        subjects.append(name + "<" + ", ".join(args) + ">")
    return tuple(dict.fromkeys(subjects))


def _candidates(root: Element, headers: Sequence[Path]) -> dict[str, tuple[str, ...]]:
    """Keep even unsupported templates so missing evidence is visible."""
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
        name = qualified_name(ctx, node)
        valid = all(
            re.fullmatch(r"[A-Za-z_]\w*", part, re.ASCII) for part in name.split("::")
        )
        candidates[node.attrib["id"]] = (
            _subjects(name, node.findall("TemplateParameter")) if valid else ()
        )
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
    eligible = [key for key, options in candidates.items() if options]
    pending = deque(
        (eligible[i : i + _BATCH_SIZE], 0) for i in range(0, len(eligible), _BATCH_SIZE)
    )
    missing = set(candidates)
    rows = []
    for attempt in range(_MAX_ATTEMPTS):
        remaining = deadline - time.monotonic()
        if not pending or remaining <= 0:
            break
        batch, index = pending.popleft()
        requested = {candidates[key][index]: key for key in batch}
        output = probe.with_suffix(f".{attempt}.xml")
        declarations = "".join(
            f'static_assert(sizeof(::{name}) > 0, "");\n' for name in requested
        )
        try:
            probe.write_bytes(source + b"\n" + declarations.encode("ascii"))
            result = run([*cmd[:-2], str(output), str(probe)], timeout=remaining)
            if result.returncode and len(batch) > 1:
                mid = len(batch) // 2
                pending.extend(((batch[:mid], index), (batch[mid:], index)))
                continue
            if not result.returncode:
                facts = _observations(parse_castxml_xml(output), requested)
                rows.extend(facts)
                missing.difference_update(
                    row.attrib["template"] for row in facts if "template" in row.attrib
                )
            retry = [
                key
                for key in batch
                if key in missing and index + 1 < len(candidates[key])
            ]
            if retry:
                pending.append((retry, index + 1))
        except (OSError, subprocess.TimeoutExpired, ParseError) as exc:
            log.debug("CastXML template probe unavailable: %s", exc)
            break
    if missing:
        rows.append(Element("AbicheckTemplateProbeGap", count=str(len(missing))))
    return rows
