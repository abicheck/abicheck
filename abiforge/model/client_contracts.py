"""Header edits with a frozen source client that only the old contract accepts."""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class ClientContract:
    name: str
    language: str
    old: str
    new: str
    client: str
    kinds: tuple[str, ...]


def c(name: str, old: str, new: str, client: str, *kinds: str) -> ClientContract:
    return ClientContract(name, "c", old, new, client, kinds)


def cpp(name: str, old: str, new: str, client: str, *kinds: str) -> ClientContract:
    return ClientContract(name, "c++", old, new, client, kinds)


CASES = (
    c(
        "wire_prefix_inserted",
        "typedef struct Api { int tag, data; } Api;",
        "typedef struct Api { int len, tag, data; } Api;",
        '_Static_assert(offsetof(Api, tag) == 0, "wire prefix");',
        "TYPE_FIELD_OFFSET_CHANGED",
    ),
    c(
        "packet_trailer_removed",
        "typedef struct Api { int code, crc; } Api;",
        "typedef struct Api { int code; } Api;",
        "int checksum(Api p) { return p.crc; }",
        "TYPE_FIELD_REMOVED",
    ),
    c(
        "embedded_payload_grows",
        "struct Payload { int data; }; typedef struct Api { struct Payload payload; int end; } Api;",
        "struct Payload { int data, flags; }; typedef struct Api { struct Payload payload; int end; } Api;",
        '_Static_assert(offsetof(Api, end) == sizeof(int), "nested extent");',
        "TYPE_SIZE_CHANGED",
    ),
    c(
        "array_field_shortened",
        "typedef struct Api { char key[16]; } Api;",
        "typedef struct Api { char key[8]; } Api;",
        '_Static_assert(sizeof(((Api*)0)->key) >= 16, "key capacity");',
        "TYPE_SIZE_CHANGED",
    ),
    c(
        "designated_field_renamed",
        "typedef struct Api { int serial; } Api;",
        "typedef struct Api { int sequence; } Api;",
        "Api first = {.serial = 1};",
        "FIELD_RENAMED",
    ),
    c(
        "bit_field_narrowed",
        "typedef struct Api { unsigned flags:8; } Api;",
        "typedef struct Api { unsigned flags:4; } Api;",
        "Api all = {.flags = 255};",
        "FIELD_BITFIELD_CHANGED",
    ),
    c(
        "union_alternative_removed",
        "typedef union Api { int code; float ratio; } Api;",
        "typedef union Api { int code; } Api;",
        "Api half = {.ratio = 0.5f};",
        "UNION_FIELD_REMOVED",
    ),
    c(
        "union_pointer_retyped",
        "typedef union Api { int *values; long raw; } Api;",
        "typedef union Api { double *values; long raw; } Api;",
        "int *elements(Api x) { return x.values; }",
        "UNION_FIELD_TYPE_CHANGED",
        "TYPE_FIELD_TYPE_CHANGED",
    ),
    c(
        "handle_pointee_readonly",
        "typedef int *Api;",
        "typedef const int *Api;",
        "void reset(Api handle) { *handle = 0; }",
        "TYPEDEF_BASE_CHANGED",
    ),
    c(
        "persisted_enum_tag_reassigned",
        "typedef enum Api { READY=1, DONE=2 } Api;",
        "typedef enum Api { READY=7, DONE=2 } Api;",
        '_Static_assert(READY == 1, "persisted tag");',
        "ENUM_MEMBER_VALUE_CHANGED",
    ),
    c(
        "switch_label_withdrawn",
        "typedef enum Api { START, STOP } Api;",
        "typedef enum Api { START } Api;",
        "int stopped(Api value) { return value == STOP; }",
        "ENUM_MEMBER_REMOVED",
    ),
    c(
        "slot_indirection_increased",
        "typedef struct Api { int *slot; } Api;",
        "typedef struct Api { int **slot; } Api;",
        "int *slot(Api x) { return x.slot; }",
        "TYPE_FIELD_TYPE_CHANGED",
    ),
    c(
        "callback_argument_added",
        "typedef struct Api { void (*emit)(int); } Api;",
        "typedef struct Api { void (*emit)(int, int); } Api;",
        "void notify(Api x) { x.emit(1); }",
        "TYPE_FIELD_TYPE_CHANGED",
    ),
    c(
        "public_field_readonly",
        "typedef struct Api { int flags; } Api;",
        "typedef struct Api { const int flags; } Api;",
        "void clear(Api *x) { x->flags = 0; }",
        "FIELD_BECAME_CONST",
    ),
    cpp(
        "extension_base_sealed",
        "struct Api {};",
        "struct Api final {};",
        "struct Plugin : Api {};",
        "TYPE_BECAME_FINAL",
    ),
    cpp(
        "class_becomes_abstract",
        "struct Api { virtual int run() { return 0; } };",
        "struct Api { virtual int run() = 0; };",
        "Api instance;",
        "TYPE_BECAME_ABSTRACT",
        "FUNC_VIRTUAL_BECAME_PURE",
    ),
    cpp(
        "field_access_narrowed",
        "struct Api { int state; };",
        "struct Api { private: int state; };",
        "int read(Api x) { return x.state; }",
        "FIELD_ACCESS_CHANGED",
    ),
    cpp(
        "method_access_narrowed",
        "struct Api { void reset(); };",
        "struct Api { private: void reset(); };",
        "void clear(Api &x) { x.reset(); }",
        "METHOD_ACCESS_CHANGED",
    ),
    cpp(
        "upcast_becomes_private",
        "struct Parent {}; struct Api : public Parent {};",
        "struct Parent {}; struct Api : private Parent {};",
        "Parent *up(Api *x) { return x; }",
        "BASE_CLASS_ACCESS_NARROWED",
        "TYPE_BASE_CHANGED",
    ),
    cpp(
        "base_subobject_withdrawn",
        "struct Parent {}; struct Api : Parent {};",
        "struct Parent {}; struct Api {};",
        "Parent &base(Api &x) { return x; }",
        "TYPE_BASE_CHANGED",
    ),
    cpp(
        "implicit_constructor_explicit",
        "struct Api { Api(int); };",
        "struct Api { explicit Api(int); };",
        "Api make() { return 1; }",
        "CTOR_EXPLICIT_ADDED",
    ),
    cpp(
        "default_argument_withdrawn",
        "struct Api { void put(int n=1); };",
        "struct Api { void put(int n); };",
        "void send(Api &x) { x.put(); }",
        "PARAM_DEFAULT_VALUE_REMOVED",
    ),
    cpp(
        "method_loses_const",
        "struct Api { int read() const; };",
        "struct Api { int read(); };",
        "int read(const Api &x) { return x.read(); }",
        "FUNC_CV_CHANGED",
        "FUNC_REMOVED",
        "REMOVED_CONST_OVERLOAD",
    ),
    cpp(
        "mutable_cache_frozen",
        "struct Api { mutable int cache; };",
        "struct Api { int cache; };",
        "void fill(const Api &x) { x.cache = 1; }",
        "FIELD_LOST_MUTABLE",
    ),
    cpp(
        "scoped_conversion_withdrawn",
        "enum Api : int { ready=0 };",
        "enum class Api : int { ready=0 };",
        "int number(Api x) { return x; }",
        "ENUM_BECAME_SCOPED",
    ),
    cpp(
        "enum_storage_widened",
        "enum class Api : unsigned char { ready };",
        "enum class Api : unsigned long { ready };",
        'static_assert(sizeof(Api) == 1, "wire size");',
        "ENUM_UNDERLYING_SIZE_CHANGED",
    ),
    cpp(
        "override_point_withdrawn",
        "struct Api { virtual void run(); };",
        "struct Api { void run(); };",
        "struct Child : Api { void run() override; };",
        "FUNC_VIRTUAL_REMOVED",
        "TYPE_VTABLE_CHANGED",
    ),
    cpp(
        "method_result_readonly",
        "struct Api { int *data(); };",
        "struct Api { const int *data(); };",
        "void zero(Api &x) { *x.data() = 0; }",
        "FUNC_RETURN_POINTEE_QUALIFIER_ADDED",
        "FUNC_RETURN_CHANGED",
    ),
)
