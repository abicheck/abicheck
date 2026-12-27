# SPDX-License-Identifier: Apache-2.0
"""Count the SYCL types in the exported interfaces of shipped libraries.

``python -m abiforge.run.sycl_surface_census NAME=PATH ... [--write]``

*PATH* is a shared library or a directory of them. The result orders the
families of ``model.sycl_space`` by use and says which part of the published
parameters the space covers. Each library has the same weight, so one library
with thousands of generated overloads does not decide the order.

A parameter counts when its function is exported by the library, takes a SYCL
type somewhere, and the parameter itself is a SYCL type, a pointer or a vector
of events. Everything else is ordinary C++, which the C++ seeds cover.
Header-only libraries export nothing and are outside this measure.
"""

from __future__ import annotations

import argparse
import json
import re
import subprocess
import sys
from collections import Counter
from pathlib import Path

from abiforge.model.sycl_space import FAMILIES

RECEIPT = Path(__file__).resolve().parents[1] / "receipts/sycl_surface/census.json"

#: The unqualified SYCL names of each family, matched on the outermost type.
_NAMES = {
    "runtime": "queue device context event handler platform kernel kernel_id "
    "property_list exception_list async_handler stream kernel_handler "
    "interop_handle",
    "buffer": "buffer",
    "span": "span",
    "element": "half bfloat16 half_impl",
    "accessor": "accessor",
    "host_accessor": "host_accessor",
    "local_accessor": "local_accessor",
    "index": "range id nd_range item nd_item h_item group sub_group",
    "vector": "vec marray",
    "multi_ptr": "multi_ptr",
    "bundle": "kernel_bundle device_image",
    "allocator": "usm_allocator",
    "atomic_ref": "atomic_ref",
    "image": "unsampled_image sampled_image image_sampler sampler "
    "unsampled_image_accessor sampled_image_accessor "
    "host_unsampled_image_accessor host_sampled_image_accessor",
    "device_data": "specialization_id device_global",
    "enumeration": "alloc backend aspect memory_order memory_scope mode target "
    "bundle_state device_type addressing_mode event_command_status "
    "partition_property partition_affinity_domain local_mem_type fp_config "
    "peer_access",
    "completion": "device_event",
    "selector": "filter_selector",
    "error": "exception errc",
    "property": "in_order enable_profiling use_host_ptr use_mutex no_init",
    "reduction_operator": "minimum maximum",
    "bindless": "image_descriptor image_mem_handle image_mem sampled_image_handle "
    "unsampled_image_handle bindless_image_sampler external_mem external_semaphore",
    "graph": "command_graph node node_type dynamic_parameter dynamic_command_group",
    "annotated": "annotated_ptr annotated_ref",
    "work_group_memory": "work_group_memory dynamic_work_group_memory",
    "matrix": "joint_matrix use layout",
}
#: The family of a standard wrapper over a SYCL type: ``(wrapper, SYCL name)``,
#: or the wrapper alone for any other SYCL name.
_WRAPPED = {
    ("vector", "event"): "dependencies",
    "vector": "container",
    ("function", "device"): "selector",
    "function": "command_group",
    **{
        (name, "event"): "completion"
        for name in ("optional", "future", "pair", "tuple", "array")
    },
    **{
        (name, "queue"): "ownership"
        for name in ("optional", "shared_ptr", "unique_ptr", "reference_wrapper")
    },
}
_WRAPPER = re.compile(r"(?:const )?std::(?:__\w+::)?(\w+)<")
_FAMILY = {name: family for family, names in _NAMES.items() for name in names.split()}
_SYCL = re.compile(r"(?<![\w:])sycl::(?:_V1::)?((?:\w+::)*)(\w+)")
#: Functions that the SYCL and C++ runtimes instantiate everywhere, by own name.
_RUNTIME = re.compile(
    r"(?:sycl|std|__gnu_cxx)::|(?:typeinfo|vtable|guard|non-virtual)\b"
)


def split(text: str) -> list[str]:
    """*text* at the commas outside every bracket."""
    parts, depth, start = [], 0, 0
    for index, char in enumerate(text):
        if char in "<([{":
            depth += 1
        elif char in ">)]}":
            depth -= 1
        elif char == "," and depth == 0:
            parts.append(text[start:index].strip())
            start = index + 1
    parts.append(text[start:].strip())
    return [part for part in parts if part and part != "void"]


def own_name(declarator: str) -> str:
    """*declarator* from its last space outside every bracket."""
    if "operator" in declarator:
        declarator = declarator[: declarator.index("operator")].rstrip() + "()"
    depth, start = 0, 0
    for index, char in enumerate(declarator):
        depth += (char in "<([{") - (char in ">)]}")
        if char == " " and depth == 0:
            start = index + 1
    return declarator[start:]


def parameters(signature: str) -> tuple[str, list[str]] | None:
    """``(name, parameters)`` of a demangled function, the name without the
    result type that a template instance has."""
    end = signature.rfind(")")
    depth = 0
    for index in range(end, -1, -1):
        depth += (signature[index] == ")") - (signature[index] == "(")
        if depth == 0:
            return own_name(signature[:index]), split(signature[index + 1 : end])
    return None


def family(parameter: str) -> str | None:
    """The space's family of a parameter, ``other`` for an uncovered SYCL type
    and ``None`` for a parameter without one.

    A library's own template over a SYCL type (``dataset<buffer<T>>``) counts as
    the inner type: the space has it in the ``template_argument`` position.
    """
    if match := _SYCL.search(parameter):
        if wrapper := _WRAPPER.match(parameter):
            name = wrapper[1]
            wrapped = _WRAPPED.get((name, match[2])) or _WRAPPED.get(name)
            if wrapped:
                return wrapped
        return _FAMILY.get(match[2], "other")
    return "usm" if parameter.endswith("*") else None


def libraries(path: Path) -> list[Path]:
    if path.is_file():
        return [path]
    # A directory holds a library and the links to it: count it once.
    found = sorted(path.rglob("*.so*"))
    return [p for p in found if p.is_file() and not p.is_symlink()]


def count(path: Path) -> tuple[int, Counter[str], Counter[str]]:
    """``(functions, parameters by family, uncovered parameter types)``."""
    functions = 0
    families: Counter[str] = Counter()
    other: Counter[str] = Counter()
    for library in libraries(path):
        listing = subprocess.run(
            ["nm", "-D", "--defined-only", "-C", str(library)],
            capture_output=True,
            text=True,
            check=False,
        )
        if listing.returncode:
            raise RuntimeError(f"nm {library}: {listing.stderr.strip()}")
        for line in listing.stdout.splitlines():
            fields = line.split(" ", 2)
            if len(fields) < 3 or fields[1] not in ("T", "W"):
                continue
            if not _SYCL.search(fields[2]):
                continue
            parsed = parameters(fields[2])
            if parsed is None or _RUNTIME.match(parsed[0]):
                continue
            found = [(p, family(p)) for p in parsed[1]]
            if not any(_SYCL.search(p) for p in parsed[1]):
                continue
            functions += 1
            families.update(name for _, name in found if name)
            other.update(p[:120] for p, name in found if name == "other")
    return functions, families, other


def summarize(
    counted: dict[str, tuple[int, Counter[str], Counter[str]]],
) -> dict[str, object]:
    shares = {name: 0.0 for name in [*FAMILIES, "other"]}
    used = {name: row for name, row in counted.items() if row[1].total()}
    for _, families, _ in used.values():
        for name, number in families.items():
            shares[name] += number / families.total() / len(used)
    ordered = sorted(shares.items(), key=lambda item: (-item[1], item[0]))
    return {
        "libraries": {
            name: {"functions": row[0], "parameters": dict(row[1].most_common())}
            for name, row in counted.items()
        },
        "share": {name: round(share, 5) for name, share in ordered},
        "uncovered": {
            name: dict(row[2].most_common(8)) for name, row in used.items() if row[2]
        },
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=(__doc__ or "").splitlines()[0])
    parser.add_argument("library", nargs="+", metavar="NAME=PATH")
    parser.add_argument("--write", action="store_true", help=f"replace {RECEIPT.name}")
    args = parser.parse_args(argv)
    counted = {}
    for entry in args.library:
        name, separator, path = entry.partition("=")
        if not separator or not Path(path).exists():
            parser.error(f"{entry!r} is not NAME=PATH of an existing path")
        counted[name] = count(Path(path))
    text = json.dumps(summarize(counted), indent=1) + "\n"
    if args.write:
        RECEIPT.parent.mkdir(parents=True, exist_ok=True)
        RECEIPT.write_text(text)
    print(text, end="")
    return 0


if __name__ == "__main__":
    sys.exit(main())
