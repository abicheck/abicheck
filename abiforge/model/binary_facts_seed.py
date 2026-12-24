"""Seeds whose baseline carries a binary fact no other seed does.

``c_facts`` (gate ``bf.gate``): two exported objects that share storage, and a
library beside it that the seed records as ``DT_NEEDED`` and finds through
``$ORIGIN``. ``c_btf`` (gate ``bt.gate``): a build whose only debug
information is BTF, the format kernel-adjacent libraries ship without DWARF.
``c_sycl_mod`` (gate ``sm.gate``): an embedded SPIR-V module with a kernel, its
resource modes and a decorated built-in import; like ``c_elf``'s images it is
written as data, so no SYCL toolchain is needed.
"""

from __future__ import annotations

import struct

RoleText = tuple[str, str]

FACTS_GATE = "bf.gate"
BTF_GATE = "bt.gate"
SPIRV_GATE = "sm.gate"

#: The provider's place beside the library, and one no loader searches.
NEEDED_SIBLING = "libbfdep.so.1: bf_dep"
NEEDED_LDFLAGS = "-Wl,--no-as-needed -l:libbfdep.so.1 -Wl,-rpath,$ORIGIN"
MISPLACED_SIBLING = "private/libbfdep.so.1: bf_dep"
MISPLACED_LDFLAGS = "-Wl,--no-as-needed -l:private/libbfdep.so.1 -Wl,-rpath,$ORIGIN"

FACTS_ROLES: dict[str, RoleText] = {
    FACTS_GATE: ("", ""),
    "build.siblings": (NEEDED_SIBLING, ""),
    "build.ldflags": (NEEDED_LDFLAGS, ""),
    "bf.use": (
        "int bf_use(void);",
        "int bf_dep(void);\nint bf_use(void) { return bf_dep(); }",
    ),
    "bf.alias": (
        "extern int bf_first;\nextern int bf_second;",
        'int bf_first = 1;\nextern int bf_second __attribute__((alias("bf_first")));',
    ),
}

BTF_ROLES: dict[str, RoleText] = {
    BTF_GATE: ("", ""),
    # GCC keeps the DWARF of an earlier -g; the linker drops it, not .BTF.
    "build.cflags": ("-gbtf", ""),
    "build.ldflags": ("-Wl,--strip-debug", ""),
    "bt.rec": (
        "struct bt_rec { int id; int extra; long total; };\n"
        "int bt_read(const struct bt_rec *r);",
        "int bt_read(const struct bt_rec *r) "
        "{ return r->id + r->extra + (int)r->total; }",
    ),
}


def _words(op: int, *args: int) -> list[int]:
    return [(len(args) + 1) << 16 | op, *args]


def _string(value: str) -> list[int]:
    data = value.encode("ascii") + b"\0"
    data += b"\0" * (-len(data) % 4)
    return list(struct.unpack(f"<{len(data) // 4}I", data))


SPIRV_KERNEL = "_ZTS9sm_kernel"
_CROSS_WORKGROUP, INPUT_STORAGE = 5, 1
_SLM_MODE, _BARRIER_MODE = 5618, 6417


def spirv_module(
    *,
    slm: int = 1024,
    barriers: int = 1,
    storage: int = _CROSS_WORKGROUP,
) -> str:
    """The seed's module as a C array in a ``spir64`` offload section.

    Encodings: the SPIR-V specification (OpEntryPoint 15, OpExecutionMode 16,
    OpDecorate 71 with BuiltIn 11 / GlobalInvocationId 28 and LinkageAttributes
    41 / Import 1) and SPV_INTEL's shared-local-memory and named-barrier modes.
    """
    integer, vector, pointer, variable, void, function_type, kernel, label = range(1, 9)
    words = [
        0x07230203,
        0x00010000,
        0,
        9,
        0,
        *_words(17, 4),  # OpCapability Addresses
        *_words(17, 5),  # Linkage
        *_words(17, 6),  # Kernel
        *_words(17, 11),  # Int64
        *_words(14, 2, 2),  # OpMemoryModel Physical64 OpenCL
        *_words(15, 6, kernel, *_string(SPIRV_KERNEL)),
        *_words(16, kernel, _SLM_MODE, slm),
        *_words(16, kernel, _BARRIER_MODE, barriers),
        *_words(71, variable, 41, *_string("__spirv_BuiltInGlobalInvocationId"), 1),
        *_words(71, variable, 11, 28),
        *_words(21, integer, 64, 0),
        *_words(23, vector, integer, 3),
        *_words(32, pointer, storage, vector),
        *_words(59, pointer, variable, storage),
        *_words(19, void),
        *_words(33, function_type, void),
        *_words(54, void, kernel, 0, function_type),
        *_words(248, label),
        *_words(253),
        *_words(56),
    ]
    body = ", ".join(f"0x{word:x}u" for word in words)
    return (
        "__attribute__((used, "
        'section("__CLANG_OFFLOAD_BUNDLE__sycl-spir64"), aligned(4))) '
        f"static const unsigned int sm_module[] = {{{body}}};"
    )


SPIRV_ROLES: dict[str, RoleText] = {
    SPIRV_GATE: ("", ""),
    "sm.image": ("", spirv_module()),
    "sm.host": ("int sm_host(void);", "int sm_host(void) { return 5; }"),
}

CONSTRUCTS: dict[str, str] = {
    "bf.use": "function",
    "bf.alias": "variable",
    "bt.rec": "struct",
    "sm.image": "device_image",
    "sm.host": "function",
}

CLIENTS: dict[str, dict[str, str]] = {
    "c_facts": {
        "alias": '#include "edit_seed.h"\n#include <stdio.h>\n'
        "int main(void) {\n  int before = bf_use();\n  bf_first = 9;\n"
        '  printf("%d %d\\n", before, bf_second);\n  return 0;\n}\n'
    },
    "c_btf": {
        "read": '#include "edit_seed.h"\n#include <stdio.h>\n'
        "int main(void) {\n  struct bt_rec r[4] = {{0}};\n  r[0].id = 1;\n"
        "  r[0].extra = 20;\n  r[0].total = 300;\n"
        '  printf("%d\\n", bt_read(r));\n  return 0;\n}\n'
    },
    "c_sycl_mod": {
        "host": '#include "edit_seed.h"\n#include <stdio.h>\n'
        'int main(void) { printf("%d\\n", sm_host()); return 0; }\n'
    },
}


def templates(guard: str, roles: dict[str, RoleText]) -> tuple[tuple[str, ...], ...]:
    placed = [
        f"@@{r}@@" for r in roles if not r.startswith("build.") and ".gate" not in r
    ]
    header = (
        f"#ifndef EDIT_SEED_{guard}_H",
        f"#define EDIT_SEED_{guard}_H",
        "#pragma GCC visibility push(default)",
        *placed,
        "#pragma GCC visibility pop",
        "#endif",
    )
    return header, ('#include "edit_seed.h"', *placed)
