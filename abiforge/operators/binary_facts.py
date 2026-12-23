"""Edit operators for the seeds of ``abiforge.model.binary_facts_seed``.

Ground truth: symbol addresses and the dynamic loader's search for the
``c_facts`` seed, C record layout for ``c_btf``, and for ``c_sycl_mod`` the
SPIR-V specification plus what a device must provide before it runs a kernel.
"""

from __future__ import annotations

from typing import Any

from abiforge.model.binary_facts_seed import (
    BTF_GATE,
    BTF_ROLES,
    FACTS_GATE,
    INPUT_STORAGE,
    MISPLACED_LDFLAGS,
    MISPLACED_SIBLING,
    SPIRV_GATE,
    spirv_module,
)
from abiforge.model.config import Config
from abiforge.model.opkit import EditOp, Roles, _set
from abiforge.model.seeds import RoleText

from .dependencies import needs_follow_deps

__all__ = ["BINARY_FACT_OPERATORS"]


def _elf(config: Config) -> str | None:
    return None if config.objfmt == "elf" else "read from an ELF symbol table"


def _btf(config: Config) -> str | None:
    if config.producer.family != "gcc":
        return "only GCC writes BTF for a userspace target"
    if config.evidence == "dwarf":
        return None
    return "BTF is the seed's debug information; needs the dwarf evidence level"


def _misplace(roles: Roles) -> dict[str, RoleText]:
    return {
        **_set(roles, "build.siblings", MISPLACED_SIBLING, ""),
        **_set(roles, "build.ldflags", MISPLACED_LDFLAGS, ""),
    }


def _record(old: str, new: str, *, body: str | None = None) -> Any:
    header, source = BTF_ROLES["bt.rec"]
    if old not in header:
        raise ValueError(f"{old!r} is not in the c_btf record")

    def edit(roles: Roles) -> dict[str, RoleText]:
        return _set(roles, "bt.rec", header.replace(old, new, 1), body or source)

    return edit


def _btf_op(name: str, edit: Any, kinds: str, why: str, edit_class: str) -> EditOp:
    return EditOp(
        name,
        ("bt.rec", BTF_GATE),
        edit,
        why,
        expected=frozenset(kinds.split()),
        verdict_min="BREAKING",
        touches=("bt.rec",),
        precondition=_btf,
        probe_flags=("-gbtf",),
        edit_classes=(f"struct/{edit_class}",),
    )


def _image_op(name: str, kind: str, why: str, image: str, **kw: Any) -> EditOp:
    return EditOp(
        name,
        ("sm.image", SPIRV_GATE),
        lambda roles: _set(roles, "sm.image", "", image),
        why,
        expected=frozenset({kind}),
        touches=("sm.image",),
        precondition=_elf,
        **kw,
    )


BINARY_FACT_OPERATORS: tuple[EditOp, ...] = (
    EditOp(
        "object_alias_split",
        ("bf.alias", FACTS_GATE),
        lambda roles: _set(
            roles,
            "bf.alias",
            "extern int bf_first;\nextern int bf_second;",
            "int bf_first = 1;\nint bf_second = 1;",
        ),
        "a store through bf_first is no longer seen through bf_second",
        expected=frozenset({"EXPORTED_OBJECT_ALIAS_CHANGED"}),
        verdict_min="BREAKING",
        edit_classes=("variable/shared_storage_change",),
        touches=("bf.alias",),
        precondition=_elf,
    ),
    EditOp(
        "needed_library_misplaced",
        ("build.siblings", "build.ldflags", FACTS_GATE),
        _misplace,
        "the library still needs libbfdep.so.1, now installed where neither "
        "its RUNPATH nor the loader's defaults look: it loads only in a process whose environment supplies the path",
        expected=frozenset({"RUNTIME_NEEDED_UNRESOLVED"}),
        verdict_min="COMPATIBLE_WITH_RISK",
        touches=("build.siblings", "build.ldflags"),
        precondition=needs_follow_deps,
    ),
    _btf_op(
        "btf_record_grew",
        _record("long total; }", "long total; long tail; }"),
        "STRUCT_SIZE_CHANGED",
        "sizeof grows from 16 to 24: an array the client strides over is misread",
        "insert_tail_shifts",
    ),
    _btf_op(
        "btf_field_moved",
        _record("int id; int extra; long total;", "int extra; int id; long total;"),
        "STRUCT_FIELD_OFFSET_CHANGED",
        "id and extra swap offsets at an unchanged size",
        "reorder",
    ),
    _btf_op(
        "btf_field_removed",
        _record(
            "int extra; ",
            "",
            body="int bt_read(const struct bt_rec *r) "
            "{ return r->id + (int)r->total; }",
        ),
        "STRUCT_FIELD_REMOVED",
        "extra is gone; total keeps its offset only by padding",
        "remove_middle_absorbed",
    ),
    _btf_op(
        "btf_field_retyped",
        _record("int extra;", "float extra;"),
        "STRUCT_FIELD_TYPE_CHANGED",
        "the same four bytes are read as a float",
        "retype_same_layout",
    ),
    _image_op(
        "spirv_kernel_needs_more_local_memory",
        "SYCL_KERNEL_DEVICE_RESOURCES_INCREASED",
        "the kernel asks for 64 KiB of shared local memory instead of 1 KiB: a "
        "device with less refuses it",
        spirv_module(slm=65536),
        verdict_min="COMPATIBLE_WITH_RISK",
    ),
    _image_op(
        "spirv_builtin_became_input",
        "SYCL_SPIRV_BUILTIN_STORAGE_CLASS_CHANGED",
        "both images decorate the import BuiltIn GlobalInvocationId, so the "
        "driver supplies the same value from either storage class",
        spirv_module(storage=INPUT_STORAGE),
        verdict_min="COMPATIBLE",
        verdict_max="COMPATIBLE",
    ),
)
