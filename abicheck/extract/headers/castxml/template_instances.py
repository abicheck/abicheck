# SPDX-License-Identifier: Apache-2.0
"""Ask CastXML for facts emitted only after template instantiation.

Keep the supplementary translation unit separate. Only facts about the exact
specialization requested here can enter the snapshot, never its synthesized
members, implicit exports or incidental dependencies.
"""

from __future__ import annotations

import json
import logging
import re
import subprocess
import time
from collections import deque
from collections.abc import Callable, Sequence
from pathlib import Path
from xml.etree.ElementTree import Element, ParseError, SubElement

from ....model.specialization_spelling import (
    canonical_specialization_spelling as _identity,
)
from ....storage.castxml_xml import parse_castxml_xml
from .context import CastxmlParserContext
from .location import qualified_name
from .replay_facts import replay_facts
from .source_contracts import evaluated_literal
from .template_evidence import _public_owner, template_entries

log = logging.getLogger(__name__)
_BATCH_SIZE = 32
_MAX_ATTEMPTS = 32


def template_names(text: str) -> set[str]:
    """Collect balanced template-ids, including those inside parameter types."""
    found = set()
    starts = {
        m.end() - 1: m.start()
        for m in re.finditer(r"\b(?:[A-Za-z_]\w*::)*[A-Za-z_]\w*<", text, re.ASCII)
    }
    stack = []
    for i, char in enumerate(text):
        if char == "<":
            stack.append(starts.get(i))
        elif char == ">" and stack:
            start = stack.pop()
            if start is not None:
                found.add(text[start : i + 1])
    return found


def exported_uses(symbols: frozenset[str]) -> set[str]:
    from ....demangle import demangle_batch

    encoded = [s for s in symbols if s.startswith(("_Z", "__Z")) and "I" in s]
    if not encoded:
        return set()
    names = demangle_batch(encoded, accept_macho_prefix=True)
    return {subject for text in names.values() for subject in template_names(text)}


def _known(
    root: Element, uses: tuple[str, ...], headers: Sequence[Path]
) -> tuple[dict[str, str], set[str]]:
    ctx = CastxmlParserContext(root, set(), set())
    ctx.id_map = {e.attrib["id"]: e for e in root if "id" in e.attrib}
    paths = {str(header.resolve()) for header in headers}
    files = {f.get("id") for f in root.iterfind("File") if f.get("name") in paths}
    primary = {}
    names = set(uses)
    observed = set()
    for node in root:
        if (
            node.tag in {"ClassTemplate", "VarTemplate", "FunctionTemplate"}
            and node.get("id")
            and node.get("file") in files
            and _public_owner(ctx, node)
        ):
            primary[qualified_name(ctx, node)] = node.attrib["id"]
        if node.tag not in {"Struct", "Class", "Union", "Variable"}:
            continue
        if node.get("incomplete") and "<" in node.get("name", ""):
            names.add(qualified_name(ctx, node))
        elif node.get("canonical_name") and (
            node.get("aggregate") or node.get("language_linkage")
        ):
            observed.add(node.attrib["canonical_name"])
    return {
        name: primary[name.split("<", 1)[0]]
        for name in sorted(names - observed)
        if name.split("<", 1)[0] in primary
    }, observed


def _safe(name: str) -> bool:
    """Never splice arbitrary source, expressions or directives into a probe."""
    return (
        bool(
            re.fullmatch(
                r"[A-Za-z_]\w*(?:::[A-Za-z_]\w*)*<[\w: *,&<>-]*>", name, re.ASCII
            )
        )
        and "--" not in name
        and "->" not in name
    )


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
    candidates: dict[str, tuple[str, ...]] = {}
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
        params = node.findall("TemplateParameter")
        constraint = node.find("Constraint")
        if (
            valid
            and len(params) == 1
            and params[0].get("kind") == "non-type"
            and constraint is not None
        ):
            param = re.escape(params[0].get("name", ""))
            literal = re.fullmatch(
                rf"\(? *{param} *== *(-?[0-9]+) *\)?", constraint.get("expression", "")
            )
            if literal:
                candidates[node.attrib["id"]] = (f"{name}<{literal[1]}>",)
                continue
        candidates[node.attrib["id"]] = (
            _subjects(name, node.findall("TemplateParameter")) if valid else ()
        )
    return candidates


def _observations(
    root: Element, requested: dict[str, str], *, details: bool = False
) -> list[Element]:
    ctx = CastxmlParserContext(root, set(), set())
    ctx.build_id_map()
    identities = {_identity(key): value for key, value in requested.items()}
    owners: set[str] = set()
    rows = []
    for node in root:
        if node.get("instantiation") != "implicit" or not _public_owner(ctx, node):
            continue
        name = node.get("canonical_name", "")
        identity = _identity(name)
        if identity not in identities:
            identity = _identity(qualified_name(ctx, node))
        if not name or identity not in identities:
            continue
        row = Element(
            "AbicheckTemplateInstance", name=name, template=identities[identity]
        )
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
        elif not (details and node.tag in {"Function", "Method"}):
            continue
        if details:
            row.set("contracts", replay_facts(ctx, node))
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


def function_hint(name: str, raw: str) -> str | None:
    """Carry a single compiler signature through the request and cache key."""
    try:
        row = json.loads(raw)["function"]
        ret, params = row["returns"], row["params"]
    except (TypeError, ValueError, KeyError):
        return None
    if not isinstance(ret, str) or not isinstance(params, str):
        return None
    return f"@call|{name}|{ret}|{params}"


def _selectors(uses: tuple[str, ...]) -> dict[str, str]:
    signatures: dict[str, set[str]] = {}
    for hint in uses:
        pieces = hint.split("|")
        if len(pieces) != 4 or pieces[0] != "@call":
            continue
        _, name, ret, params = pieces
        # Treat snapshot content as untrusted, including the type spellings.
        types = [ret, *(params.split(", ") if params else [])]
        if not _safe(name) or not all(
            re.fullmatch(r"[A-Za-z_][\w: *&]*", t, re.ASCII) for t in types
        ):
            continue
        signatures.setdefault(name, set()).add(f"{ret} (*)({params})")
    return {
        name: next(iter(opts)) for name, opts in signatures.items() if len(opts) == 1
    }


def _constant_calls(facts: list[Element]) -> list[tuple[Element, str, str]]:
    calls = []
    for fact in facts:
        subject = fact.get("name", "")
        if not _safe(subject):
            continue
        for key, row in json.loads(fact.get("contracts", "{}")).items():
            if (
                (row.get("constexpr") != "1" and row.get("consteval") != "1")
                or row.get("params") != ""
                or row.get("deleted") == "1"
            ):
                continue
            if key == "function":
                calls.append((fact, key, subject))
            elif (
                key.startswith("method ")
                and row.get("static") == "1"
                and row.get("access") == "public"
            ):
                member = key.split(" ")[1]
                if re.fullmatch(r"[A-Za-z_]\w*", member, re.ASCII):
                    calls.append((fact, key, subject + "::" + member))
    return calls


def probe_instances(
    root: Element,
    headers: Sequence[Path],
    cmd: list[str],
    run: Callable[..., subprocess.CompletedProcess[str]],
    template_uses: tuple[str, ...] = (),
) -> list[Element]:
    """Exhaust concrete requests before starting the bounded speculative pass."""
    if root.get("template_definitions") != "1":
        return []
    candidates = _candidates(root, headers)
    known, observed = _known(root, template_uses, headers)
    if not candidates and not known:
        return []
    aggregate = Path(cmd[-1])
    probe = aggregate.with_name("instances.hpp")
    source = aggregate.read_bytes()
    rows: list[Element] = []

    functions = {n.get("id") for n in root.iterfind("FunctionTemplate")}
    variables = {n.get("id") for n in root.iterfind("VarTemplate")}

    selectors = _selectors(template_uses)

    def constants(facts: list[Element], output: Path) -> None:
        # Evaluate only constant expressions. A failed expression must not
        # discard either the layout or any independently evaluable sibling.
        calls = _constant_calls(facts)
        for start in range(0, len(calls), _BATCH_SIZE):
            pending_calls = [calls[start : start + _BATCH_SIZE]]
            while pending_calls:
                group = pending_calls.pop()
                code = "".join(
                    f"constexpr auto abicheck_constant_{i} = ::{call}();\n"
                    for i, (_, _, call) in enumerate(group)
                )
                try:
                    probe.write_bytes(source + b"\n" + code.encode("ascii"))
                    output.unlink(missing_ok=True)
                    result = run([*cmd[:-2], str(output), str(probe)], timeout=120)
                    if result.returncode:
                        if len(group) > 1:
                            mid = len(group) // 2
                            pending_calls.extend((group[:mid], group[mid:]))
                        continue
                    values = {
                        v.get("name"): evaluated_literal(v)
                        for v in parse_castxml_xml(output).iterfind("Variable")
                        if v.get("file")
                        and v.get("name", "").startswith("abicheck_constant_")
                    }
                except (OSError, subprocess.TimeoutExpired, ParseError) as exc:
                    log.debug("CastXML constant result unavailable: %s", exc)
                    continue
                for i, (fact, key, _) in enumerate(group):
                    value = values.get(f"abicheck_constant_{i}")
                    if value is not None:
                        table = json.loads(fact.attrib["contracts"])
                        table[key]["result"] = json.dumps(value)
                        fact.set(
                            "contracts",
                            json.dumps(table, sort_keys=True, separators=(",", ":")),
                        )

    def collect(
        requested: dict[str, str], timeout: float, *, details: bool = False
    ) -> bool:
        output = probe.with_suffix(".xml")
        declarations = "".join(
            (
                f"namespace {{ auto& abicheck_replay_{i} = ::{name}; }}\n"
                if details and key in variables
                else f'static_assert(sizeof(&::{name}) > 0, "");\n'
                if details and key in functions
                else f'static_assert(sizeof(::{name}) > 0, "");\n'
            )
            for i, (name, key) in enumerate(requested.items())
        )
        probe.write_bytes(source + b"\n" + declarations.encode("ascii"))
        output.unlink(missing_ok=True)
        result = run([*cmd[:-2], str(output), str(probe)], timeout=timeout)
        if result.returncode and details and len(requested) == 1:
            name, key = next(iter(requested.items()))
            if key in functions and name in selectors:
                code = f'static_assert(sizeof(static_cast<{selectors[name]}>(&::{name})) > 0, "");\n'
                probe.write_bytes(source + b"\n" + code.encode("ascii"))
                output.unlink(missing_ok=True)
                result = run([*cmd[:-2], str(output), str(probe)], timeout=timeout)
        if result.returncode:
            return False
        facts = _observations(parse_castxml_xml(output), requested, details=details)
        if details:
            constants(facts, output)
        rows.extend(facts)
        observed.update(row.attrib["name"] for row in facts if "name" in row.attrib)
        return True

    # Every observed argument list has its own identity. A successful sibling
    # must never consume its slot, even if both refer to the same primary.
    eligible_names = [name for name in known if _safe(name)]
    batches = deque(
        eligible_names[i : i + _BATCH_SIZE]
        for i in range(0, len(eligible_names), _BATCH_SIZE)
    )
    while batches:
        names = batches.popleft()
        try:
            if collect({name: known[name] for name in names}, 120, details=True):
                continue
        except (OSError, subprocess.TimeoutExpired, ParseError) as exc:
            log.debug("CastXML observed specialization unavailable: %s", exc)
        if len(names) > 1:
            mid = len(names) // 2
            batches.extend((names[:mid], names[mid:]))

    covered = {name.split("<", 1)[0] for name in observed}
    ctx = CastxmlParserContext(root, set(), set())
    ctx.id_map = {e.attrib["id"]: e for e in root if "id" in e.attrib}
    missing = {
        key for key in candidates if qualified_name(ctx, ctx.id_map[key]) not in covered
    }
    deadline = time.monotonic() + 15
    eligible = [
        key for key, options in candidates.items() if options and key in missing
    ]
    pending = deque(
        (eligible[i : i + _BATCH_SIZE], 0) for i in range(0, len(eligible), _BATCH_SIZE)
    )
    for _ in range(_MAX_ATTEMPTS):
        remaining = deadline - time.monotonic()
        if not pending or remaining <= 0:
            break
        batch, index = pending.popleft()
        requested = {candidates[key][index]: key for key in batch}
        try:
            if not collect(requested, remaining) and len(batch) > 1:
                mid = len(batch) // 2
                pending.extend(((batch[:mid], index), (batch[mid:], index)))
                continue
            missing.difference_update(
                key for name, key in requested.items() if name in observed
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
    unresolved = {_identity(name) for name in known} - {
        _identity(name) for name in observed
    }
    count = len(unresolved) + len(missing - set(known.values()))
    if count:
        rows.append(Element("AbicheckTemplateProbeGap", count=str(count)))
    return rows
