# SPDX-License-Identifier: Apache-2.0
"""Extension facts carrying the SYCL device-image reads of an ELF binary."""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

from ..errors import SnapshotError
from ..model.availability import FactStatus
from ..model.elf_facts import SyclSpecMemberDefault
from ..model.sycl_facts import SpirvEntryPoints
from .extension_fact_types import ExtensionFact, ReaderSemantics

__all__ = [
    "ELF_SYCL_DEVICE_EXPORTS",
    "ELF_SYCL_ENTRY_POINTS",
    "ELF_SYCL_FACTS",
    "ELF_SYCL_IMAGES",
    "ELF_SYCL_KERNEL_ARGUMENTS",
    "ELF_SYCL_KERNEL_EXECUTION_MODES",
    "ELF_SYCL_KERNEL_LINKAGE",
    "ELF_SYCL_KERNEL_REQUIREMENTS",
    "ELF_SYCL_KERNEL_SPEC_DEFAULT_MEMBERS",
    "ELF_SYCL_KERNEL_SPEC_DEFAULTS",
    "ELF_SYCL_KERNEL_SPEC_SIZES",
    "ELF_SYCL_SPEC_DEFAULT_MEMBERS",
    "STANDALONE_SPIRV",
    "apply_sycl_elf_facts",
    "merge_device_exports",
    "split_device_exports",
    "sync_sycl_elf_facts",
]


def _sycl_images_codec(value: Any) -> list[dict[str, str]]:
    if not isinstance(value, list) or not all(
        isinstance(row, dict)
        and all(
            isinstance(row.get(key), str) for key in ("section", "target", "format")
        )
        for row in value
    ):
        raise ValueError("invalid SYCL image inventory")
    return value


ELF_SYCL_IMAGES = ExtensionFact(
    name="abicheck.elf_sycl_images",
    section="binary",
    semantics=ReaderSemantics.OPTIONAL,
    absent_reads_as="embedded image coverage unknown",
    owner="ADR-062",
    encode=_sycl_images_codec,
    decode=_sycl_images_codec,
)


def _sycl_kernel_requirements_codec(value: Any) -> list[dict[str, Any]]:
    def ints(v: Any) -> bool:
        return v is None or (isinstance(v, list) and all(isinstance(i, int) for i in v))

    def sizes(v: Any) -> bool:
        return isinstance(v, dict) and all(
            isinstance(k, str) and (n is None or isinstance(n, int))
            for k, n in v.items()
        )

    def field_ok(key: str, v: Any) -> bool:
        if key == "kernels":
            return isinstance(v, list) and all(isinstance(k, str) for k in v)
        if key in ("device_globals", "spec_constants"):
            return sizes(v)
        if key == "spec_defaults":
            return isinstance(v, dict) and all(
                isinstance(k, str) and (d is None or isinstance(d, str))
                for k, d in v.items()
            )
        return ints(v)

    if not isinstance(value, list) or not all(
        isinstance(row, dict)
        and isinstance(row.get("kernels"), list)
        and all(field_ok(k, v) for k, v in row.items())
        for row in value
    ):
        raise ValueError("invalid SYCL kernel requirements")
    return value


ELF_SYCL_KERNEL_REQUIREMENTS = ExtensionFact(
    name="abicheck.elf_sycl_kernel_requirements",
    section="binary",
    semantics=ReaderSemantics.OPTIONAL,
    absent_reads_as="device-image kernel requirements not read",
    owner="ADR-062",
    encode=_sycl_kernel_requirements_codec,
    decode=_sycl_kernel_requirements_codec,
)


def _sycl_device_exports_codec(value: Any) -> list[list[str] | None]:
    if not isinstance(value, list) or not all(
        row is None or (isinstance(row, list) and all(isinstance(s, str) for s in row))
        for row in value
    ):
        raise ValueError("invalid SYCL device exports")
    return value


# Each image's ``SYCL/exported symbols``, one entry per kernel-requirements row
# (``None``: the image lists none). A fact of its own, not a row key, so a
# reader that predates it keeps the requirements readable (ADR-062 D19).
ELF_SYCL_DEVICE_EXPORTS = ExtensionFact(
    name="abicheck.elf_sycl_device_exports",
    section="binary",
    semantics=ReaderSemantics.OPTIONAL,
    absent_reads_as="device-image exports not read",
    owner="ADR-062",
    encode=_sycl_device_exports_codec,
    decode=_sycl_device_exports_codec,
)


def _kernel_arguments_codec(value: Any) -> list[dict[str, Any] | None]:
    def valid(row: Any) -> bool:
        if row is None:
            return True
        if not isinstance(row, dict) or not isinstance(row.get("target"), str):
            return False
        if "format" in row and not isinstance(row["format"], str):
            return False
        if any(
            key in row and type(row[key]) is not bool
            for key in ("registered", "positions_observed")
        ):
            return False
        arguments = row.get("arguments")
        return "arguments" in row and (
            arguments is None
            or (
                isinstance(arguments, dict)
                and all(
                    isinstance(name, str)
                    and (
                        shape is None
                        or (
                            isinstance(shape, list)
                            and all(isinstance(s, str) for s in shape)
                        )
                    )
                    for name, shape in arguments.items()
                )
            )
        )

    if not isinstance(value, list) or not all(valid(row) for row in value):
        raise ValueError("invalid SYCL kernel argument ABI")
    return value


ELF_SYCL_KERNEL_ARGUMENTS = ExtensionFact(
    name="abicheck.elf_sycl_kernel_arguments",
    section="binary",
    semantics=ReaderSemantics.OPTIONAL,
    absent_reads_as="device kernel argument ABI not read",
    owner="ADR-062",
    encode=_kernel_arguments_codec,
    decode=_kernel_arguments_codec,
)


def _kernel_execution_modes_codec(value: Any) -> list[dict[str, Any] | None]:
    def valid(row: Any) -> bool:
        return row is None or (
            isinstance(row, dict)
            and all(
                isinstance(name, str)
                and isinstance(modes, dict)
                and all(
                    key
                    in (
                        "subgroup_size",
                        "shared_local_memory_size",
                        "named_barrier_count",
                    )
                    and (size is None or (type(size) is int and 0 <= size < 2**32))
                    for key, size in modes.items()
                )
                for name, modes in row.items()
            )
        )

    if not isinstance(value, list) or not all(valid(row) for row in value):
        raise ValueError("invalid SYCL kernel execution modes")
    return value


ELF_SYCL_KERNEL_EXECUTION_MODES = ExtensionFact(
    name="abicheck.elf_sycl_kernel_execution_modes",
    section="binary",
    semantics=ReaderSemantics.OPTIONAL,
    absent_reads_as="SPIR-V execution modes not read",
    owner="ADR-062",
    encode=_kernel_execution_modes_codec,
    decode=_kernel_execution_modes_codec,
)


def _kernel_linkage_codec(value: Any) -> list[dict[str, Any] | None]:
    def names(items: Any) -> bool:
        return isinstance(items, list) and all(isinstance(item, str) for item in items)

    def valid(row: Any) -> bool:
        if row is None:
            return True
        if not isinstance(row, dict) or not isinstance(row.get("target"), str):
            return False
        if row.get("registered") is not None and type(row["registered"]) is not bool:
            return False
        if (
            "parameter_extensions_observed" in row
            and type(row["parameter_extensions_observed"]) is not bool
        ):
            return False
        if row.get("declared_imports") is not None and not names(
            row["declared_imports"]
        ):
            return False
        for field in ("export_signatures", "import_signatures"):
            if field in row and (
                not isinstance(signatures := row[field], dict)
                or not all(
                    isinstance(name, str) and isinstance(signature, str)
                    for name, signature in signatures.items()
                )
            ):
                return False
        kernels = row.get("kernels")
        return (
            names(row.get("exports"))
            and isinstance(kernels, dict)
            and all(
                isinstance(name, str)
                and isinstance(linkage, dict)
                and names(linkage.get("defined"))
                and names(linkage.get("required"))
                for name, linkage in kernels.items()
            )
        )

    if not isinstance(value, list) or not all(valid(row) for row in value):
        raise ValueError("invalid SYCL kernel linkage records")
    return value


ELF_SYCL_KERNEL_LINKAGE = ExtensionFact(
    name="abicheck.elf_sycl_kernel_linkage",
    section="binary",
    semantics=ReaderSemantics.OPTIONAL,
    absent_reads_as="device kernel linkage not read",
    owner="ADR-062",
    encode=_kernel_linkage_codec,
    decode=_kernel_linkage_codec,
)


def _kernel_spec_records(
    value: Any, valid_value: Callable[[Any], bool], label: str
) -> list[dict[str, dict[str, Any]] | None]:
    def valid(row: Any) -> bool:
        return row is None or (
            isinstance(row, dict)
            and all(
                isinstance(kernel, str)
                and isinstance(records, dict)
                and all(
                    isinstance(name, str) and valid_value(data)
                    for name, data in records.items()
                )
                for kernel, records in row.items()
            )
        )

    if not isinstance(value, list) or not all(valid(row) for row in value):
        raise ValueError(f"invalid kernel-scoped SYCL specialization {label}")
    return value


def _kernel_spec_defaults_codec(value: Any) -> list[dict[str, dict[str, str]] | None]:
    return _kernel_spec_records(value, lambda data: isinstance(data, str), "defaults")


def _kernel_spec_sizes_codec(value: Any) -> list[dict[str, dict[str, int]] | None]:
    return _kernel_spec_records(
        value, lambda data: type(data) is int and data > 0, "sizes"
    )


def _valid_default_members(value: Any) -> bool:
    if not isinstance(value, list) or not value:
        return False
    end = 0
    for member in value:
        if not isinstance(member, dict) or member.keys() != {"offset", "value"}:
            return False
        offset, data = member["offset"], member["value"]
        if (
            type(offset) is not int
            or offset < end
            or not isinstance(data, str)
            or not data
            or len(data) % 2
            or not all(char in "0123456789abcdef" for char in data)
        ):
            return False
        end = offset + len(data) // 2
    return True


def _kernel_spec_default_members_codec(
    value: Any,
) -> list[dict[str, dict[str, list[SyclSpecMemberDefault]]] | None]:
    return _kernel_spec_records(value, _valid_default_members, "default members")


def _spec_default_members_codec(
    value: Any,
) -> list[dict[str, list[SyclSpecMemberDefault]] | None]:
    if not isinstance(value, list) or not all(
        row is None
        or (
            isinstance(row, dict)
            and all(
                isinstance(name, str) and _valid_default_members(members)
                for name, members in row.items()
            )
        )
        for row in value
    ):
        raise ValueError("invalid image-level SYCL specialization default members")
    return value


ELF_SYCL_SPEC_DEFAULT_MEMBERS = ExtensionFact(
    name="abicheck.elf_sycl_spec_default_members",
    section="binary",
    semantics=ReaderSemantics.OPTIONAL,
    absent_reads_as="image-level specialization member defaults not resolved",
    owner="ADR-062",
    encode=_spec_default_members_codec,
    decode=_spec_default_members_codec,
)


ELF_SYCL_KERNEL_SPEC_DEFAULT_MEMBERS = ExtensionFact(
    name="abicheck.elf_sycl_kernel_spec_default_members",
    section="binary",
    semantics=ReaderSemantics.OPTIONAL,
    absent_reads_as="kernel-scoped specialization member defaults not resolved",
    owner="ADR-062",
    encode=_kernel_spec_default_members_codec,
    decode=_kernel_spec_default_members_codec,
)


ELF_SYCL_KERNEL_SPEC_DEFAULTS = ExtensionFact(
    name="abicheck.elf_sycl_kernel_spec_defaults",
    section="binary",
    semantics=ReaderSemantics.OPTIONAL,
    absent_reads_as="kernel-scoped specialization defaults not resolved",
    owner="ADR-062",
    encode=_kernel_spec_defaults_codec,
    decode=_kernel_spec_defaults_codec,
)


ELF_SYCL_KERNEL_SPEC_SIZES = ExtensionFact(
    name="abicheck.elf_sycl_kernel_spec_sizes",
    section="binary",
    semantics=ReaderSemantics.OPTIONAL,
    absent_reads_as="kernel-scoped specialization sizes not resolved",
    owner="ADR-062",
    encode=_kernel_spec_sizes_codec,
    decode=_kernel_spec_sizes_codec,
)


def _split_image_field(
    rows: list[dict[str, Any]], field: str
) -> tuple[list[dict[str, Any]], list[Any] | None]:
    values = [row.get(field) for row in rows]
    bare = [{k: v for k, v in row.items() if k != field} for row in rows]
    return bare, (values if any(v is not None for v in values) else None)


def split_device_exports(
    rows: list[dict[str, Any]],
) -> tuple[list[dict[str, Any]], list[list[str] | None] | None]:
    """The rows without their exports, and the exports per row (``None`` when
    no image lists any)."""
    return _split_image_field(rows, "exported_symbols")


def _merge_image_field(
    rows: list[dict[str, Any]], values: list[Any] | None, field: str, label: str
) -> list[dict[str, Any]]:
    if values is None:
        return rows
    if len(values) != len(rows):
        raise SnapshotError(f"SYCL {label} do not match the device images")
    return [
        row if value is None else {**row, field: value}
        for row, value in zip(rows, values)
    ]


def merge_device_exports(
    rows: list[dict[str, Any]], exports: list[list[str] | None] | None
) -> list[dict[str, Any]]:
    """Put each image's exports back on its row; a count that disagrees with
    the rows is unreadable, not a guess."""
    return _merge_image_field(rows, exports, "exported_symbols", "device exports")


def sync_sycl_elf_facts(
    elf: Any,
    write: Callable[[ExtensionFact[Any], Any], None],
    drop: Callable[[ExtensionFact[Any]], None],
) -> None:
    """Write image inventories and optional per-image kernel evidence."""
    rows = elf.sycl_kernel_requirements
    image_facts = [(fact, getattr(elf, attr)) for attr, fact, _ in _IMAGE_FACTS]
    for field, descriptor, _ in _KERNEL_IMAGE_FACTS:
        rows, values = (
            _split_image_field(rows, field) if rows is not None else (None, None)
        )
        image_facts.append((descriptor, values))
    for fact, value in (
        *image_facts,
        (ELF_SYCL_KERNEL_REQUIREMENTS, rows),
    ):
        if value is None:
            drop(fact)
        else:
            write(fact, value)


def apply_sycl_elf_facts(elf: Any, read: Callable[[ExtensionFact[Any]], Any]) -> None:
    """Restore kernel requirements with each image's optional facts on its row."""
    for attr, descriptor, description in _IMAGE_FACTS:
        evidence = read(descriptor)
        if evidence.status is FactStatus.PRESENT:
            setattr(elf, attr, evidence.value)
        elif evidence.status is not FactStatus.NOT_COLLECTED:
            raise SnapshotError(f"snapshot's {description} is unreadable")
    kernels = read(ELF_SYCL_KERNEL_REQUIREMENTS)
    if kernels.status not in (FactStatus.PRESENT, FactStatus.NOT_COLLECTED):
        raise SnapshotError("snapshot's SYCL kernel requirements are unreadable")
    rows = kernels.value if kernels.status is FactStatus.PRESENT else None
    for field, descriptor, description in _KERNEL_IMAGE_FACTS:
        fact = read(descriptor)
        if fact.status not in (FactStatus.PRESENT, FactStatus.NOT_COLLECTED):
            raise SnapshotError("snapshot's SYCL kernel requirements are unreadable")
        if rows is not None and fact.status is FactStatus.PRESENT:
            rows = _merge_image_field(rows, fact.value, field, description)
    if rows is not None:
        elf.sycl_kernel_requirements = rows


def _entry_points_codec(value: Any) -> dict[str, list[str] | None]:
    if not isinstance(value, dict) or value.keys() - {"kernels"}:
        raise ValueError("invalid SYCL entry-point evidence")
    names = value.get("kernels")
    if names is not None and (
        not isinstance(names, list) or not all(isinstance(name, str) for name in names)
    ):
        raise ValueError("invalid SYCL entry-point names")
    return value


ELF_SYCL_ENTRY_POINTS = ExtensionFact(
    name="abicheck.elf_sycl_entry_points",
    section="binary",
    semantics=ReaderSemantics.OPTIONAL,
    absent_reads_as="indexed SPIR-V entry points not read",
    owner="ADR-062",
    encode=_entry_points_codec,
    decode=_entry_points_codec,
)


def _standalone_spirv_decode(value: Any) -> SpirvEntryPoints:
    if not isinstance(value, dict) or value.get("target") not in ("spir", "spir64"):
        raise ValueError("invalid standalone SPIR-V target")
    kernels = _entry_points_codec({"kernels": value.get("kernels")})["kernels"]
    if kernels is None or any(not name for name in kernels):
        raise ValueError("missing or invalid standalone SPIR-V kernel names")
    target = value["target"]
    arguments = _kernel_arguments_codec(
        [{"target": target, "arguments": value.get("arguments")}]
    )[0]
    assert arguments is not None
    shapes = arguments["arguments"]
    if shapes is not None and set(shapes) - set(kernels):
        raise ValueError("standalone SPIR-V arguments name an unknown kernel")
    exports = _standalone_signatures(value, "function_exports")
    global_imports = _standalone_signatures(value, "global_imports")
    global_exports = _standalone_signatures(value, "global_exports")
    builtins = _import_builtins(value, "global_import_builtins")
    modes = _kernel_execution_modes_codec([value.get("execution_modes")])[0]
    if modes is not None and set(modes) - set(kernels):
        raise ValueError("standalone SPIR-V execution modes name an unknown kernel")
    return SpirvEntryPoints(
        target,
        tuple(sorted(set(kernels))),
        shapes,
        exports,
        modes,
        global_imports=global_imports,
        global_exports=global_exports,
        global_import_builtins=builtins,
    )


def _import_builtins(
    document: dict[str, Any], field: str
) -> dict[str, int | None] | None:
    """Read BuiltIn decorations; an absent field means they were not read."""
    builtins = document.get(field)
    if builtins is not None and (
        not isinstance(builtins, dict)
        or not all(
            isinstance(name, str)
            and bool(name)
            and (
                value is None
                or (isinstance(value, int) and not isinstance(value, bool))
            )
            for name, value in builtins.items()
        )
    ):
        raise ValueError(f"invalid SPIR-V {field}")
    return builtins


def _standalone_signatures(
    document: dict[str, Any], field: str
) -> dict[str, str | None] | None:
    signatures = document.get(field)
    if signatures is not None and (
        not isinstance(signatures, dict)
        or not all(
            isinstance(name, str)
            and bool(name)
            and (signature is None or isinstance(signature, str))
            for name, signature in signatures.items()
        )
    ):
        raise ValueError(f"invalid standalone SPIR-V {field}")
    return signatures


def _image_global_linkage_codec(value: Any) -> list[dict[str, Any]]:
    if not isinstance(value, list):
        raise ValueError("invalid embedded SPIR-V global linkage")
    for row in value:
        if (
            not isinstance(row, dict)
            or row.get("target") not in ("spir", "spir64")
            or not isinstance(row.get("kernels"), list)
            or not all(isinstance(name, str) and name for name in row["kernels"])
            or len(row["kernels"]) != len(set(row["kernels"]))
            or not {"imports", "exports"} <= row.keys()
        ):
            raise ValueError("invalid embedded SPIR-V global linkage row")
        _standalone_signatures(row, "imports")
        _standalone_signatures(row, "exports")
        _import_builtins(row, "import_builtins")
    return value


ELF_SYCL_GLOBAL_LINKAGE = ExtensionFact(
    name="abicheck.elf_sycl_global_linkage",
    section="binary",
    semantics=ReaderSemantics.OPTIONAL,
    absent_reads_as="embedded SPIR-V global linkage not read",
    owner="ADR-062",
    encode=_image_global_linkage_codec,
    decode=_image_global_linkage_codec,
)


STANDALONE_SPIRV = ExtensionFact(
    name="abicheck.standalone_spirv",
    section="binary",
    semantics=ReaderSemantics.DOCUMENT_MUST_UNDERSTAND,
    absent_reads_as="no standalone SPIR-V entry-point evidence",
    owner="ADR-062",
    encode=lambda value: {
        "target": value.target,
        "kernels": list(value.kernels),
        "arguments": value.arguments,
        "function_exports": value.function_exports,
        "execution_modes": value.execution_modes,
        "global_imports": value.global_imports,
        "global_exports": value.global_exports,
        **(
            {"global_import_builtins": value.global_import_builtins}
            if value.global_import_builtins is not None
            else {}
        ),
    },
    decode=_standalone_spirv_decode,
)


ELF_SYCL_FACTS = (
    ELF_SYCL_DEVICE_EXPORTS,
    ELF_SYCL_ENTRY_POINTS,
    ELF_SYCL_GLOBAL_LINKAGE,
    ELF_SYCL_IMAGES,
    ELF_SYCL_KERNEL_ARGUMENTS,
    ELF_SYCL_KERNEL_EXECUTION_MODES,
    ELF_SYCL_KERNEL_LINKAGE,
    ELF_SYCL_KERNEL_REQUIREMENTS,
    ELF_SYCL_KERNEL_SPEC_DEFAULT_MEMBERS,
    ELF_SYCL_KERNEL_SPEC_DEFAULTS,
    ELF_SYCL_KERNEL_SPEC_SIZES,
    ELF_SYCL_SPEC_DEFAULT_MEMBERS,
)


_IMAGE_FACTS = (
    ("sycl_images", ELF_SYCL_IMAGES, "embedded SYCL image inventory"),
    ("sycl_entry_points", ELF_SYCL_ENTRY_POINTS, "SYCL entry-point inventory"),
    ("sycl_global_linkage", ELF_SYCL_GLOBAL_LINKAGE, "embedded SPIR-V global linkage"),
)

_KERNEL_IMAGE_FACTS = (
    ("exported_symbols", ELF_SYCL_DEVICE_EXPORTS, "device exports"),
    ("kernel_arguments", ELF_SYCL_KERNEL_ARGUMENTS, "kernel argument records"),
    (
        "kernel_execution_modes",
        ELF_SYCL_KERNEL_EXECUTION_MODES,
        "kernel execution modes",
    ),
    ("kernel_linkage", ELF_SYCL_KERNEL_LINKAGE, "kernel linkage records"),
    (
        "kernel_spec_defaults",
        ELF_SYCL_KERNEL_SPEC_DEFAULTS,
        "kernel specialization defaults",
    ),
    ("kernel_spec_sizes", ELF_SYCL_KERNEL_SPEC_SIZES, "kernel specialization sizes"),
    (
        "kernel_spec_default_members",
        ELF_SYCL_KERNEL_SPEC_DEFAULT_MEMBERS,
        "kernel specialization member defaults",
    ),
    (
        "spec_default_members",
        ELF_SYCL_SPEC_DEFAULT_MEMBERS,
        "image specialization member defaults",
    ),
)
