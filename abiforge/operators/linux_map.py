"""ABI edits with frozen-client observations for the Linux coverage map."""

from abiforge.model.opkit import EditOp, _set


def _edit_header(name, role, old, new, why, kind, *, alternatives=(), edit_classes=()):
    def edit(roles):
        header, _ = roles[role]
        return _set(roles, role, header=header.replace(old, new))

    return EditOp(
        name,
        ("map.gate", role),
        edit,
        why,
        expected=frozenset() if alternatives else frozenset({kind}),
        any_of=(frozenset((kind, *alternatives)),) if alternatives else (),
        touches=(role,),
        host_arch=frozenset({"x86_64"}),
        edit_classes=edit_classes,
    )


MAP_OPERATORS = (
    _edit_header(
        "pressure_payload_reordered",
        "map.pressure",
        "a, b",
        "b, a",
        "A frozen caller passes both words in the old order at register exhaustion.",
        "TYPE_FIELD_OFFSET_CHANGED",
        edit_classes=("struct/reorder",),
    ),
    _edit_header(
        "member_data_reordered",
        "map.data",
        "left, right",
        "right, left",
        "A frozen data-member pointer reads the sibling on provider-owned storage.",
        "TYPE_FIELD_OFFSET_CHANGED",
        edit_classes=("struct/reorder",),
    ),
    _edit_header(
        "member_virtual_slots_reordered",
        "map.method",
        "first(); virtual int second",
        "second(); virtual int first",
        "The frozen virtual member-function pointer invokes the other slot.",
        "TYPE_VTABLE_CHANGED",
        edit_classes=("class_virtual/vfunc_reordered",),
    ),
    _edit_header(
        "array_element_stride_grew",
        "map.array",
        "payload[1]",
        "payload[2]",
        "Frozen array deletion calls the destructor at old stride offsets.",
        "TYPE_SIZE_CHANGED",
        edit_classes=("struct/array_grow_shifts",),
    ),
    _edit_header(
        "exception_base_became_private",
        "map.exception",
        "public Category",
        "private Category",
        "The frozen base handler loses its match after provider and client cleanup.",
        "BASE_CLASS_ACCESS_NARROWED",
        # The public-to-private edge also changes the runtime exception RTTI.
        alternatives=("RTTI_INHERITANCE_CHANGED",),
        edit_classes=("inheritance/base_access_changed",),
    ),
)
