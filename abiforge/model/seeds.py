"""Seed translation units for the semantic edit corpus.

A seed is a header + source pair built from *roles*. A role is one declaration
(its header text) and, when the declaration has an out-of-line definition, the
matching source text. Templates place role texts with ``@@role@@`` lines, so an
operator edits one role and the seed re-renders both files. A role whose text
is empty is simply absent from the rendered file.

Both seeds use the same ``core`` roles so that an operator written against them
applies to C and C++ alike; the C++ seed adds class, template and enum-class
roles that only C++ operators require. Nothing here is a ground truth: the
expected ChangeKinds live with the operators in ``abiforge.operators``.
"""

from __future__ import annotations

import re
from collections.abc import Mapping
from dataclasses import dataclass

from abiforge.model.api_basis import FAMILIES as API_FAMILIES
from abiforge.model.api_names_seed import (
    HEADER as NM_HEADER,
    ROLES as NM_ROLES,
    SOURCE as NM_SOURCE,
)
from abiforge.model.binary_facts_seed import (
    BTF_GATE,
    BTF_ROLES,
    FACTS_GATE,
    FACTS_ROLES,
    SPIRV_GATE,
    SPIRV_ROLES,
    templates as _fact_templates,
)
from abiforge.model.callback_seed import (
    GATE as CB_GATE,
    HEADER as CB_HEADER,
    ROLES as CB_ROLES,
    SOURCE as CB_SOURCE,
)
from abiforge.model.common_seeds import COMMON_SEEDS
from abiforge.model.linux_map_seed import ROLES as MAP_ROLES
from abiforge.model.probes import PROBE_ROLES
from abiforge.model.template_seed import (
    EXTRA_FILES as TMPL_EXTRA_FILES,
    HEADER as TMPL_HEADER,
    ROLES as TMPL_ROLES,
    SOURCE as TMPL_SOURCE,
)

# (header_text, source_text). "" means "no such line in this file".
RoleText = tuple[str, str]

# Build roles carry how the library is built, not what it declares: their
# header slot holds the value and no template places them. ``Seed.build_args``
# reads them; an operator edits one like any other role (a link-level edit:
# a version script, a SONAME, an extra NEEDED library, a hardening flag).
BUILD_ROLES: tuple[str, ...] = (
    "build.cflags",  # extra compile flags, space-separated
    "build.ldflags",  # extra link flags, space-separated
    "build.vscript",  # GNU ld version-script text ("" = none)
    "build.soname",  # DT_SONAME ("" = none); absent role = the harness default
    "build.siblings",  # files installed beside the library (``parse_siblings``)
)


@dataclass(frozen=True)
class BuildArgs:
    cflags: tuple[str, ...] = ()
    ldflags: tuple[str, ...] = ()
    vscript: str = ""
    # None: the seed has no ``build.soname`` role, the harness picks its default.
    soname: str | None = None
    # Files installed next to the library (``build.siblings``): each a
    # (path relative to the library's directory, exported functions) shared
    # object, or a directory when the path ends in "/" (a plugin search dir).
    siblings: tuple[tuple[str, tuple[str, ...]], ...] = ()


@dataclass(frozen=True)
class Seed:
    name: str
    lang: str  # "c" or "c++"
    header_template: tuple[str, ...]
    source_template: tuple[str, ...]
    roles: Mapping[str, RoleText]
    # A seed whose baseline differs on purpose (a build that already carries a
    # feature an edit then removes) takes only the operators written for it:
    # an operator applies only when its roles include ``gate_role``.
    gate_role: str | None = None
    # Further files of the library's source tree, as (path relative to the
    # tree, template): a header the public header includes but the dump is
    # not given (a private header), or another translation unit (``.c`` /
    # ``.cpp``) compiled into the same library. A header takes each role's
    # header text, a translation unit its source text.
    extra_files: tuple[tuple[str, tuple[str, ...]], ...] = ()
    # An extra header whose text is blank is one this release does not have.
    # The dump is given the library directory as a literal include root
    # (``abicheck dump -H edit_seed.h -I DIR``), so the headers the umbrella
    # reaches under it are public. Otherwise the directory is compile context
    # only (``--gcc-options -IDIR``), and a header beside the -H file is not.
    include_root: bool = False
    # Every extra header is given to the dump beside the main one, as ``-H DIR``
    # gives an installed tree.
    installs_headers: bool = False

    @property
    def extra_headers(self) -> tuple[str, ...]:
        """The extra files a public header tree installs beside the main one."""
        return tuple(p for p, _ in self.extra_files if self.installs_headers)

    @property
    def extra_sources(self) -> tuple[str, ...]:
        """The extra files that are translation units, in order."""
        return tuple(p for p, _ in self.extra_files if p.endswith((".c", ".cpp")))

    @property
    def header_name(self) -> str:
        return "edit_seed.h"

    @property
    def source_name(self) -> str:
        return "edit_seed.c" if self.lang == "c" else "edit_seed.cpp"

    def build_args(self, overrides: Mapping[str, RoleText] | None = None) -> BuildArgs:
        """The build roles (with *overrides* applied) as compile/link inputs."""
        current: dict[str, RoleText] = dict(self.roles)
        if overrides:
            current.update(overrides)

        def text(role: str) -> str | None:
            return current[role][0] if role in current else None

        return BuildArgs(
            cflags=tuple((text("build.cflags") or "").split()),
            ldflags=tuple((text("build.ldflags") or "").split()),
            vscript=text("build.vscript") or "",
            soname=text("build.soname"),
            siblings=parse_siblings(text("build.siblings") or ""),
        )

    def render(
        self, overrides: Mapping[str, RoleText] | None = None
    ) -> tuple[str, str]:
        """Return (header_text, source_text) with *overrides* applied on top."""
        current: dict[str, RoleText] = dict(self.roles)
        if overrides:
            current.update(overrides)
        return (
            _render(
                self.header_template, current, side=0, guard=self.name, kind="header"
            ),
            _render(
                self.source_template, current, side=1, guard=self.name, kind="source"
            ),
        )

    def render_extra(
        self, overrides: Mapping[str, RoleText] | None = None
    ) -> dict[str, str]:
        """Each extra file's text (path -> text) with *overrides* applied."""
        current: dict[str, RoleText] = dict(self.roles)
        if overrides:
            current.update(overrides)
        return {
            path: _render(
                template,
                current,
                side=1 if path in self.extra_sources else 0,
                guard=self.name,
                kind=path,
            )
            for path, template in self.extra_files
        }


def parse_siblings(text: str) -> tuple[tuple[str, tuple[str, ...]], ...]:
    """``build.siblings`` text, one ``path: fn fn ...`` per line, as tuples."""
    out = []
    for line in text.splitlines():
        if line.strip():
            path, _, names = line.partition(":")
            out.append((path.strip(), tuple(names.split())))
    return tuple(out)


def _render(
    template: tuple[str, ...],
    roles: Mapping[str, RoleText],
    *,
    side: int,
    guard: str,
    kind: str,
) -> str:
    out: list[str] = []
    for line in template:
        if line.startswith("@@") and line.endswith("@@"):
            role = line[2:-2]
            if role not in roles:
                raise KeyError(
                    f"seed {guard}: {kind} template names unknown role {role!r}"
                )
            text = roles[role][side]
            if text:
                out.append(text)
        else:
            out.append(line)
    return "\n".join(out) + "\n"


# Roles shared by both seeds. Each is one declaration, its definition if any.
_CORE_ROLES: dict[str, RoleText] = {
    "struct.point": ("struct point { int x; int y; };", ""),
    "struct.rec": ("struct rec { int id; double weight; char tag[8]; };", ""),
    "enum.color": ("enum color { RED, GREEN, BLUE };", ""),
    "typedef.handle": ("typedef int handle_t;", ""),
    "func.add": (
        "int add_ints(int a, int b);",
        "int add_ints(int a, int b) { return a + b; }",
    ),
    # Bodies are asymmetric in their inputs so a layout or value change is
    # visible to the execution oracle: (x, y) and (y, x) scale differently.
    "func.scale": (
        "double scale(struct point p, double f);",
        "double scale(struct point p, double f) { return (p.x * 3 + p.y) * f; }",
    ),
    "func.count": (
        "int get_count(void);",
        "int get_count(void) { return g_counter; }",
    ),
    "func.make": (
        "struct rec make_rec(int id);",
        "struct rec make_rec(int id) { struct rec r = {0}; r.id = id; return r; }",
    ),
    # Maps by enumerator *name*, so a renumbering is visible at run time; it
    # names only RED and GREEN so every enum edit still compiles.
    "func.color": (
        "int color_code(enum color c);",
        "int color_code(enum color c) { return c == RED ? 100 : c == GREEN ? 200 : 300 + (int)c; }",
    ),
    # Writes every byte of the caller's record, so a size change shows as
    # bytes written past (or short of) the consumer's sizeof.
    "func.fill": (
        "void fill_rec(struct rec *r, int id);",
        "void fill_rec(struct rec *r, int id) { memset(r, 0x11, sizeof *r); r->id = id; r->weight = 2.5; }",
    ),
    # Declarations moved here sit outside the default-visibility block.
    "hidden.slot": ("", ""),
    "func.handle": (
        "handle_t handle_of(int x);",
        "handle_t handle_of(int x) { return x; }",
    ),
    "var.counter": ("extern int g_counter;", "int g_counter = 0;"),
}

_CORE_HEADER: tuple[str, ...] = (
    "@@struct.point@@",
    "@@struct.rec@@",
    "@@enum.color@@",
    "@@typedef.handle@@",
    "@@func.add@@",
    "@@func.scale@@",
    "@@func.count@@",
    "@@func.make@@",
    "@@func.color@@",
    "@@func.handle@@",
    "@@func.fill@@",
    "@@var.counter@@",
)

_CORE_SOURCE: tuple[str, ...] = (
    '#include "edit_seed.h"',
    "#include <string.h>",
    "@@var.counter@@",
    "@@func.add@@",
    "@@func.scale@@",
    "@@func.count@@",
    "@@func.make@@",
    "@@func.color@@",
    "@@func.handle@@",
    "@@func.fill@@",
)

# Every public declaration keeps default visibility under -fvisibility=hidden,
# the way a library's export macro would; ``hidden.slot`` is outside it.
_VIS_OPEN = "#pragma GCC visibility push(default)"
_VIS_CLOSE = "#pragma GCC visibility pop"

C_SEED = Seed(
    name="c_core",
    lang="c",
    header_template=(
        "#ifndef EDIT_SEED_H",
        "#define EDIT_SEED_H",
        _VIS_OPEN,
        *_CORE_HEADER,
        _VIS_CLOSE,
        "@@hidden.slot@@",
        "#endif",
    ),
    source_template=_CORE_SOURCE,
    roles=_CORE_ROLES,
)

_CXX_ROLES: dict[str, RoleText] = {
    **_CORE_ROLES,
    "base.decl": ("class Base { public: int base_field; };", ""),
    "shape.open": ("class Shape {", ""),
    "shape.area": (
        "  virtual int area() const;",
        "int Shape::area() const { return w; }",
    ),
    "shape.kind": (
        "  virtual int kind() const;",
        "int Shape::kind() const { return 1; }",
    ),
    "shape.w": ("  int w;", ""),
    "buf.decl": ("template <typename T, int N = 4> struct Buf { T data[N]; };", ""),
    "enum.mode": ("enum class mode { fast, slow };", ""),
    "func.twice": ("int twice(int x);", "int twice(int x) { return 2 * x; }"),
    # Calls through the vtable of whatever object the consumer passes. Takes a
    # non-const reference so the body still compiles when area() loses const.
    "func.shape_area": (
        "int shape_area(Shape& s);",
        "int shape_area(Shape& s) { return s.area() * 10; }",
    ),
    "struct.tagged": ("struct Empty {};\nstruct Tagged { Empty e; int v; };", ""),
    "func.tagged": (
        "int tagged_v(const Tagged& t);",
        "int tagged_v(const Tagged& t) { return t.v; }",
    ),
    "tmpl.clamp": (
        "template <typename T> T clampv(T v) { return v < 0 ? T(0) : v; }",
        "",
    ),
    # A constrained template, so an edit can relax or rewrite a constraint
    # (tmpl.clamp starts unconstrained: an edit there can only tighten).
    # Guarded, so a pre-C++20 build of the seed still compiles.
    "tmpl.req": (
        "#ifdef __cpp_concepts\n"
        "template <typename T> requires (sizeof(T) >= 4) T reqv(T v) { return v; }\n"
        "#endif",
        "",
    ),
    "func.mode": (
        "int mode_code(mode m);",
        "int mode_code(mode m) { return m == mode::fast ? 7 : 9; }",
    ),
}

_CXX_HEADER: tuple[str, ...] = (
    "#ifndef EDIT_SEED_HPP",
    "#define EDIT_SEED_HPP",
    "#pragma GCC visibility push(default)",
    "@@struct.point@@",
    "@@struct.rec@@",
    "@@enum.color@@",
    "@@typedef.handle@@",
    "@@base.decl@@",
    "@@shape.open@@",
    "public:",
    "@@shape.area@@",
    "@@shape.kind@@",
    "@@shape.w@@",
    "};",
    "@@buf.decl@@",
    "@@enum.mode@@",
    "@@struct.tagged@@",
    "@@tmpl.clamp@@",
    "@@tmpl.req@@",
    "@@func.add@@",
    "@@func.scale@@",
    "@@func.count@@",
    "@@func.make@@",
    "@@func.color@@",
    "@@func.handle@@",
    "@@func.twice@@",
    "@@func.fill@@",
    "@@func.shape_area@@",
    "@@func.tagged@@",
    "@@func.mode@@",
    "@@var.counter@@",
    "#pragma GCC visibility pop",
    "@@hidden.slot@@",
    "#endif",
)

_CXX_SOURCE: tuple[str, ...] = (
    '#include "edit_seed.h"',
    "#include <string.h>",
    "@@var.counter@@",
    "@@shape.area@@",
    "@@shape.kind@@",
    "@@func.add@@",
    "@@func.scale@@",
    "@@func.count@@",
    "@@func.make@@",
    "@@func.color@@",
    "@@func.handle@@",
    "@@func.twice@@",
    "@@func.fill@@",
    "@@func.shape_area@@",
    "@@func.tagged@@",
    "@@func.mode@@",
)

CXX_SEED = Seed(
    name="cxx_classes",
    lang="c++",
    header_template=_CXX_HEADER,
    source_template=_CXX_SOURCE,
    roles=_CXX_ROLES,
)

# A libstdc++ surface: std::string in signatures carries the dual-ABI
# (``_GLIBCXX_USE_CXX11_ABI``) tag in its mangled names.
_STDLIB_ROLES: dict[str, RoleText] = {
    "func.greet": (
        "std::string greet(const std::string& who);",
        'std::string greet(const std::string& who) { return "hi " + who; }',
    ),
    "func.name_len": (
        "int name_len(const std::string& s);",
        "int name_len(const std::string& s) { return (int)s.size(); }",
    ),
    "func.add": _CORE_ROLES["func.add"],
}

STDLIB_SEED = Seed(
    name="cxx_stdlib",
    lang="c++",
    header_template=(
        "#ifndef EDIT_SEED_STDLIB_HPP",
        "#define EDIT_SEED_STDLIB_HPP",
        "#include <string>",
        "#pragma GCC visibility push(default)",
        "@@func.greet@@",
        "@@func.name_len@@",
        "@@func.add@@",
        "#pragma GCC visibility pop",
        "#endif",
    ),
    source_template=(
        '#include "edit_seed.h"',
        "@@func.greet@@",
        "@@func.name_len@@",
        "@@func.add@@",
    ),
    roles=_STDLIB_ROLES,
)


# A C library seen as an ELF object: symbol versions, SONAME, NEEDED,
# hardening, TLS, binding and visibility, exported data, header constants,
# unions, bitfields, flexible arrays, deprecation and parameter qualifiers.
# Its role names start with ``elf.`` so the core operators never apply to it.
def _spirv_image(section: str, addressing: int) -> str:
    """A minimal SPIR-V module (header + OpMemoryModel <addressing> OpenCL) in
    *section*: the shape a DPC++ offload bundle embeds per device target.
    Addressing 1 is Physical32 (``spir``), 2 is Physical64 (``spir64``)."""
    words = (0x07230203, 0x00010000, 0, 8, 0, (3 << 16) | 14, addressing, 2)
    var = "img_" + re.sub(r"\W", "_", section)
    body = ", ".join(f"0x{w:x}u" for w in words)
    return (
        f'__attribute__((used, section("{section}"), aligned(4))) '
        f"static const unsigned int {var}[] = {{{body}}};"
    )


SYCL_BUNDLE = "__CLANG_OFFLOAD_BUNDLE__sycl-"
SYCL_KERNEL = "_ZTSZ4scalPfEUlvE_"


SYCL_KERNELS = (SYCL_KERNEL, "_ZTS9sy_reduce")
SYCL_GLOBALS = {"_Z6sy_glb": 4}
SYCL_SPEC_CONSTANTS = {"_ZL5sy_sc": 4, "_ZL5sy_sd": 4}
SYCL_EXPORTS = ("_Z7sy_helpf", "_Z7sy_scalf")


def sycl_property_sets(
    aspects: tuple[int, ...] = (),
    wg: tuple[int, ...] | None = None,
    kernels: tuple[str, ...] = SYCL_KERNELS,
    globals_: dict[str, int] | None = None,
    spec: dict[str, int] | None = None,
    defaults: dict[str, int] | None = None,
    exports: tuple[str, ...] = SYCL_EXPORTS,
    *,
    wg_dims: int | None = None,
    legacy_wg: tuple[int, ...] | None = None,
) -> str:
    """DPC++ device-image property sets (``sycl/detail/pi.h`` layout) for one
    image: ``SYCL/kernel param opt`` (the kernels), ``SYCL/device
    requirements`` (aspects as u32s, an optional
    ``reqd_work_group_size_uint64_t`` and ``work_group_num_dim``), ``SYCL/device globals`` (``{u32 size,
    u32 image scope}``) and ``SYCL/specialization constants`` (one ``{id,
    offset, size}`` per 4-byte element, under a ``uid<hash>___`` prefix).
    ``SYCL/specialization constants default values`` holds one ``all`` blob:
    each constant's default (*defaults*, else 0, little-endian at its size)
    in element-id order. ``SYCL/exported symbols`` names the image's
    ``SYCL_EXTERNAL`` functions (*exports*), each a uint32 property. Each byte-array value starts with its size in bits. Pointer fields become
    relative relocations in the library, as the offload wrapper's are."""
    globals_ = SYCL_GLOBALS if globals_ is None else globals_
    spec = SYCL_SPEC_CONSTANTS if spec is None else spec

    def array(name: str, ctype: str, values: tuple[int, ...]) -> str:
        width = 4 if ctype == "unsigned int" else 8
        bits = 8 * width * len(values)
        body = ", ".join(f"{v}u" for v in values)
        return (
            f"static const struct {{ unsigned long long bits; {ctype} v[{max(len(values), 1)}]; }} "
            f"{name} = {{ {bits}ull, {{ {body or '0'} }} }};"
        )

    lines = [
        "struct sy_prop { const char *name; const void *value; unsigned type; "
        "unsigned long long size; };",
        "struct sy_set { const char *name; const struct sy_prop *begin; "
        "const struct sy_prop *end; };",
        "static const unsigned char sy_opt[9] = { 8, 0, 0, 0, 0, 0, 0, 0, 0 };",
        array("sy_aspects", "unsigned int", aspects),
    ]
    reqs = [f'{{ "aspects", &sy_aspects, 2, {8 + 4 * len(aspects)} }}']
    if wg is not None:
        lines.append(array("sy_wg", "unsigned long long", wg))
        reqs.append(
            f'{{ "reqd_work_group_size_uint64_t", &sy_wg, 2, {8 + 8 * len(wg)} }}'
        )
    if wg_dims is not None:
        reqs.append(f'{{ "work_group_num_dim", 0, 1, {wg_dims} }}')
    if legacy_wg is not None:
        lines.append(array("sy_wg_legacy", "unsigned int", legacy_wg))
        # Put the legacy encoding last to check the runtime's fixed precedence.
        reqs.append(
            f'{{ "reqd_work_group_size", &sy_wg_legacy, 2, {8 + 4 * len(legacy_wg)} }}'
        )
    glb, sc = [], []
    for i, (name, size) in enumerate(globals_.items()):
        lines.append(array(f"sy_g{i}", "unsigned int", (size, 0)))
        glb.append(f'{{ "{name}", &sy_g{i}, 2, 16 }}')
    next_id = 0
    for i, (name, size) in enumerate(spec.items()):
        elems = []
        for k in range(size // 4):
            elems += [next_id, 4 * k, 4]
            next_id += 1
        lines.append(array(f"sy_s{i}", "unsigned int", tuple(elems)))
        sc.append(
            f'{{ "uid0123456789abcdef___{name}", &sy_s{i}, 2, {8 + 4 * len(elems)} }}'
        )
    blob = b"".join(
        (defaults or {}).get(name, 0).to_bytes(size, "little")
        for name, size in spec.items()
    )
    if spec:
        body = ", ".join(str(b) for b in blob)
        lines.append(
            f"static const struct {{ unsigned long long bits; unsigned char v[{len(blob)}]; }} "
            f"sy_defaults = {{ {8 * len(blob)}ull, {{ {body} }} }};"
        )
    sets = [
        (
            "SYCL/kernel param opt",
            "sy_kernels",
            [f'{{ "{k}", sy_opt, 2, 9 }}' for k in kernels],
        ),
        ("SYCL/device requirements", "sy_reqs", reqs),
        (
            "SYCL/exported symbols",
            "sy_exports",
            [f'{{ "{e}", 0, 1, 0 }}' for e in exports],
        ),
        ("SYCL/device globals", "sy_globals", glb),
        ("SYCL/specialization constants", "sy_spec", sc),
        (
            "SYCL/specialization constants default values",
            "sy_spec_defaults",
            [f'{{ "all", &sy_defaults, 2, {8 + len(blob)} }}'] if spec else [],
        ),
    ]
    entries = []
    for set_name, var, props in sets:
        if props:
            lines.append(
                f"static const struct sy_prop {var}[] = {{ {', '.join(props)} }};"
            )
            entries.append(f'    {{ "{set_name}", {var}, {var} + {len(props)} }},')
    lines += [
        "__attribute__((used)) static const struct sy_set sy_sets[] = {",
        *entries,
        "};",
    ]
    # The offload wrapper emits these tables at pi.h's natural layout,
    # whatever the user's flags: a cell's -fpack-struct must not repack them.
    return "\n".join(["#pragma pack(push, 8)", *lines, "#pragma pack(pop)"])


_ELF_ROLES: dict[str, RoleText] = {
    "build.cflags": ("-fstack-protector-strong", ""),
    "build.ldflags": ("-Wl,--no-as-needed -lm -lgcc_s -Wl,--as-needed -Wl,-z,now", ""),
    "build.vscript": ("LIBEDIT_1.0 { global: *; };", ""),
    "build.soname": ("libedit.so", ""),
    "elf.const": ("static const int EDIT_LIMIT = 16;", ""),
    "elf.union": ("union num { int i; float f; };", ""),
    "elf.flags": ("struct flags { int a; int b; int c; };", ""),
    "elf.buf": ("struct buf { int n; int d[1]; };", ""),
    "elf.ctx": ("struct ctx { char a; int b; };", ""),
    "elf.level": ("enum level { LOW, MID, LEVEL_LAST };", ""),
    "elf.count_t": ("typedef int count_t;", ""),
    "elf.legacy": (
        "struct __attribute__((deprecated)) legacy { int x; };\n"
        "enum __attribute__((deprecated)) old_mode { OLD_A, OLD_B };\n"
        "extern int g_old __attribute__((deprecated));\n"
        "__attribute__((deprecated)) int old_api(struct legacy *l, int x);",
        "int g_old = 4;\nint old_api(struct legacy *l, int x) { return (l ? l->x : 0) + x - 1; }",
    ),
    "elf.vget": ("int vget(int x);", "int vget(int x) { return x * 2; }"),
    "elf.wget": ("int wget(int x);", "int wget(int x) { return x * 3 + 1; }"),
    "elf.weak": (
        "int soft(int x);",
        "__attribute__((weak)) int soft(int x) { return x + 5; }",
    ),
    "elf.vsum": (
        "int vsum(int n);",
        "int vsum(int n) { char b[32]; memset(b, n, sizeof b); return b[1] + n; }",
    ),
    "elf.vfmt": ("int vfmt(int n, ...);", "int vfmt(int n, ...) { return n * 4; }"),
    "elf.pread": ("int pread_int(int *p);", "int pread_int(int *p) { return *p + 1; }"),
    "elf.pref": (
        "int *pref(void);",
        "static int s_ref = 7;\nint *pref(void) { return &s_ref; }",
    ),
    "elf.num_i": ("int num_i(union num u);", "int num_i(union num u) { return u.i; }"),
    "elf.flags_b": (
        "int flags_b(struct flags *f);",
        "int flags_b(struct flags *f) { return f->b + f->c; }",
    ),
    "elf.buf_n": (
        "int buf_n(struct buf *b);",
        "int buf_n(struct buf *b) { return b->n; }",
    ),
    "elf.ctx_a": (
        "int ctx_a(struct ctx *c);",
        "int ctx_a(struct ctx *c) { return c->a; }",
    ),
    "elf.level_code": (
        "int level_code(enum level l);",
        "int level_code(enum level l) { return l == LOW ? 1 : l == MID ? 2 : 3; }",
    ),
    "elf.counted": (
        "count_t counted(count_t c);",
        "count_t counted(count_t c) { return c + 1; }",
    ),
    "elf.tls": (
        "extern __thread int t_slot;\nint tls_get(void);",
        "__thread int t_slot = 9;\nint tls_get(void) { return t_slot; }",
    ),
    "elf.obj": ("extern int g_obj;", "int g_obj = 11;"),
    "elf.tab": ("extern const int g_tab[4];", "const int g_tab[4] = {1, 2, 3, 4};"),
    "elf.k": ("extern const int g_k;", "const int g_k = 3;"),
    "elf.al": (
        "extern int g_al __attribute__((aligned(16)));",
        "int g_al __attribute__((aligned(16))) = 5;",
    ),
    "elf.banner": ("extern const char banner[];", 'const char banner[] = "edit";'),
    "elf.cref": (
        "const int *cref(void);",
        "static int s_cref = 8;\nconst int *cref(void) { return &s_cref; }",
    ),
    "elf.cpp": (
        "const int **cpp(void);",
        "static const int s_cpp = 9;\nstatic const int *s_cppp = &s_cpp;\n"
        "const int **cpp(void) { return &s_cppp; }",
    ),
    "elf.ms": ("int msf(int a, int b);", "int msf(int a, int b) { return a * b + 1; }"),
    "elf.attr": (
        "int put(char *p);\nchar *dupc(char *s) __attribute__((returns_nonnull));",
        "int put(char *p) { return p ? *p : 0; }\n"
        "static char s_dupc[2];\nchar *dupc(char *s) { return s ? s : s_dupc; }",
    ),
    # Declared, not defined: the declaration names no export until one is added.
    "elf.late": ("int late_f(int x);\nextern int g_late;", ""),
    "elf.va": (
        "int vlog(const char *fmt, void *ap);\nint vlog2(const char *fmt, va_list ap);",
        "int vlog(const char *fmt, void *ap) { return fmt[0] + (ap != 0); }\n"
        "int vlog2(const char *fmt, va_list ap) { return fmt[0] + va_arg(ap, int); }",
    ),
    "elf.ser": (
        "enum widget_tag_id { WIDGET_A = 1, WIDGET_B = 2 };\n"
        "int widget_tag(enum widget_tag_id t);",
        "int widget_tag(enum widget_tag_id t) { return t == WIDGET_A ? 10 : 20; }",
    ),
    "elf.ren": (
        "int r_init(void);\nint r_run(int n);",
        # r_run has a loop body so it stays above the fingerprint size floor
        # (8 bytes) on every toolchain: a rename of it is then a fact from
        # symbols alone. The renamed twin in symbols_prefixed_batch has the
        # same body.
        "int r_init(void) { return 1; }\n"
        "int r_run(int n) { int s = 0; int i; for (i = 0; i < n; i++) "
        "s += i * n + (s ^ i); return s; }",
    ),
    # A reserved-name exported table (glibc's `_IO_2_1_stdin_` shape).
    "elf.itab": ("extern int _lib_table[4];", "int _lib_table[4] = {1, 2, 3, 4};"),
    "elf.cread": (
        "int cread(const int *p);",
        "int cread(const int *p) { return *p + 2; }",
    ),
    # Embedded SYCL device images, one per target, as DPC++ packages them
    # (source only: an image is a section, not a declaration).
    "elf.sycl": (
        "",
        _spirv_image(SYCL_BUNDLE + "spir", 1)
        + "\n"
        + _spirv_image(SYCL_BUNDLE + "spir64", 2),
    ),
    # The DPC++ property sets describing one image's kernel and its launch
    # requirements (source only: host data the runtime reads, no declaration).
    "elf.sycl_props": ("", sycl_property_sets()),
    # Declarations an operator adds land here.
    "elf.extra": ("", ""),
}

ELF_SEED = Seed(
    name="c_elf",
    lang="c",
    header_template=(
        "#ifndef EDIT_SEED_ELF_H",
        "#define EDIT_SEED_ELF_H",
        "#include <stdarg.h>",
        _VIS_OPEN,
        "@@elf.const@@",
        "@@elf.union@@",
        "@@elf.flags@@",
        "@@elf.buf@@",
        "@@elf.ctx@@",
        "@@elf.level@@",
        "@@elf.count_t@@",
        "@@elf.legacy@@",
        "@@elf.vget@@",
        "@@elf.wget@@",
        "@@elf.weak@@",
        "@@elf.vsum@@",
        "@@elf.vfmt@@",
        "@@elf.pread@@",
        "@@elf.pref@@",
        "@@elf.num_i@@",
        "@@elf.flags_b@@",
        "@@elf.buf_n@@",
        "@@elf.ctx_a@@",
        "@@elf.level_code@@",
        "@@elf.counted@@",
        "@@elf.tls@@",
        "@@elf.obj@@",
        "@@elf.tab@@",
        "@@elf.k@@",
        "@@elf.al@@",
        "@@elf.banner@@",
        "@@elf.cref@@",
        "@@elf.cpp@@",
        "@@elf.cread@@",
        "@@elf.ms@@",
        "@@elf.attr@@",
        "@@elf.late@@",
        "@@elf.va@@",
        "@@elf.ser@@",
        "@@elf.ren@@",
        "@@elf.itab@@",
        "@@elf.extra@@",
        _VIS_CLOSE,
        "#endif",
    ),
    source_template=(
        '#include "edit_seed.h"',
        "#include <string.h>",
        "@@elf.legacy@@",
        "@@elf.vget@@",
        "@@elf.wget@@",
        "@@elf.weak@@",
        "@@elf.vsum@@",
        "@@elf.vfmt@@",
        "@@elf.pread@@",
        "@@elf.pref@@",
        "@@elf.num_i@@",
        "@@elf.flags_b@@",
        "@@elf.buf_n@@",
        "@@elf.ctx_a@@",
        "@@elf.level_code@@",
        "@@elf.counted@@",
        "@@elf.tls@@",
        "@@elf.obj@@",
        "@@elf.tab@@",
        "@@elf.k@@",
        "@@elf.al@@",
        "@@elf.banner@@",
        "@@elf.cref@@",
        "@@elf.cpp@@",
        "@@elf.cread@@",
        "@@elf.ms@@",
        "@@elf.attr@@",
        "@@elf.late@@",
        "@@elf.va@@",
        "@@elf.ser@@",
        "@@elf.ren@@",
        "@@elf.itab@@",
        "@@elf.sycl@@",
        "@@elf.sycl_props@@",
        "@@elf.extra@@",
    ),
    roles=_ELF_ROLES,
)

# A second C library seen as an ELF object, whose *baseline* already carries
# what a c_elf edit adds: an executable stack, packed relative relocations,
# DT_RPATH, a text relocation, initial-exec TLS, an IFUNC, a symbol-less
# version node, fortified and newer-glibc imports, no SONAME, and eager
# binding without RELRO (so bind-now can go while RELRO stays). An edit removes
# one. Only operators that name ``alt.gate`` apply (``Seed.gate_role``), so
# c_elf's link edits, which rewrite the flags from c_elf's own baseline, do
# not land here. Role names start with ``alt.``.
_ALT_LDFLAGS = (
    "-Wl,--no-as-needed -lm -lgcc_s -Wl,--as-needed -Wl,-z,now -Wl,-z,norelro "
    "-Wl,-z,execstack "
    "-Wl,-z,pack-relative-relocs -Wl,-z,notext -Wl,-rpath,/opt/edit/lib "
    "-Wl,--disable-new-dtags"
)
_ALT_ROLES: dict[str, RoleText] = {
    "build.cflags": ("-fstack-protector-strong -ftls-model=initial-exec", ""),
    "build.ldflags": (_ALT_LDFLAGS, ""),
    # LIBEDIT_1.1 binds no symbol: no consumer can ever require it.
    "build.vscript": (
        "LIBEDIT_1.0 { global: *; };\nLIBEDIT_1.1 { local: edit_no_such_*; } LIBEDIT_1.0;",
        "",
    ),
    "build.soname": ("", ""),
    "alt.gate": ("", ""),
    "alt.obj": ("extern int g_alt;", "int g_alt = 1;"),
    "alt.textrel": (
        "",
        # An absolute address in .text: a relocation against the code segment.
        "#ifdef __x86_64__\n"
        '__asm__(".text\\n.p2align 3\\nedit_textref: .quad g_alt\\n.previous");\n'
        # x86 only: elsewhere an absolute word in .text may not link at all.
        "#elif defined(__i386__)\n"
        '__asm__(".text\\n.p2align 2\\nedit_textref: .long g_alt\\n.previous");\n'
        "#endif",
    ),
    "alt.tls": (
        "extern __thread int t_ie;\nint tie_get(void);",
        "__thread int t_ie = 4;\nint tie_get(void) { return t_ie; }",
    ),
    "alt.ifunc": (
        "int fast(int x);",
        "static int fast_impl(int x) { return x + 7; }\n"
        "static void *fast_resolve(void) { return (void *)fast_impl; }\n"
        'int fast(int x) __attribute__((ifunc("fast_resolve")));',
    ),
    "alt.env": (
        "int envq(int x);",
        "#include <stdlib.h>\n"
        'int envq(int x) { return x + (getenv("EDIT_CORPUS_NONE") != 0); }',
    ),
    "alt.rnd": (
        "int rnd(int x);",
        "#include <sys/random.h>\n"
        "int rnd(int x) { return x + (int)getrandom((void *)0, 0, 0); }",
    ),
    "alt.chk": (
        "int chk_copy(char *dst, const char *src, int n);",
        "#include <stddef.h>\n"
        "void *__memcpy_chk(void *d, const void *s, size_t n, size_t dn);\n"
        "int chk_copy(char *dst, const char *src, int n) "
        "{ __memcpy_chk(dst, src, (size_t)n, 64); return n; }",
    ),
    "alt.ver": (
        "int api_v1_open(int x);\nint api_v1_read(int x);\nint api_v1_close(int x);",
        "int api_v1_open(int x) { return x + 1; }\n"
        "int api_v1_read(int x) { return x + 2; }\n"
        "int api_v1_close(int x) { return x + 3; }",
    ),
    "alt.pair": (
        "struct pair2 { long a; long b; };\nstruct pair2 mkpair(long a);",
        "struct pair2 mkpair(long a) { struct pair2 p = { a, a + 1 }; return p; }",
    ),
    "alt.ld": (
        "long double ld_half(long double x);",
        "long double ld_half(long double x) { return x / 2; }",
    ),
    "alt.int": (
        "typedef int edit_int;\nedit_int iscale(edit_int v);\nedit_int ishift(edit_int v);\n"
        "edit_int imix(edit_int a, edit_int b);",
        "edit_int iscale(edit_int v) { return v * 3; }\n"
        "edit_int ishift(edit_int v) { return v << 1; }\n"
        "edit_int imix(edit_int a, edit_int b) { return a ^ b; }",
    ),
    "alt.time": (
        "#include <time.h>\ntime_t when_next(time_t t);",
        "time_t when_next(time_t t) { return t + 1; }",
    ),
    "alt.inl": (
        "static __inline__ int hscale(int v, int f) { return v * f; }\nint huse(int v);",
        "int huse(int v) { return hscale(v, 2); }",
    ),
    "alt.helper": (
        "int edit_internal_helper(int x);",
        "int edit_internal_helper(int x) { return x - 1; }",
    ),
}

ALT_SEED = Seed(
    name="c_elf_alt",
    lang="c",
    header_template=(
        "#ifndef EDIT_SEED_ALT_H",
        "#define EDIT_SEED_ALT_H",
        _VIS_OPEN,
        "@@alt.obj@@",
        "@@alt.tls@@",
        "@@alt.ifunc@@",
        "@@alt.env@@",
        "@@alt.rnd@@",
        "@@alt.chk@@",
        "@@alt.ver@@",
        "@@alt.pair@@",
        "@@alt.ld@@",
        "@@alt.int@@",
        "@@alt.time@@",
        "@@alt.inl@@",
        "@@alt.helper@@",
        _VIS_CLOSE,
        "#endif",
    ),
    source_template=(
        '#include "edit_seed.h"',
        "@@alt.obj@@",
        "@@alt.textrel@@",
        "@@alt.tls@@",
        "@@alt.ifunc@@",
        "@@alt.env@@",
        "@@alt.rnd@@",
        "@@alt.chk@@",
        "@@alt.ver@@",
        "@@alt.pair@@",
        "@@alt.ld@@",
        "@@alt.int@@",
        "@@alt.time@@",
        "@@alt.inl@@",
        "@@alt.helper@@",
    ),
    roles=_ALT_ROLES,
    gate_role="alt.gate",
)

# C++ class and linkage shapes: constructors, final, access, static and
# ref-qualified members, overrides, pure virtuals, inline namespaces, ABI
# tags, virtual and multiple inheritance, overloads, scoped enums, hidden
# friends. Role names start with ``x.``.
_XCXX_ROLES: dict[str, RoleText] = {
    "x.widget": (
        "class Widget {\npublic:\n  Widget();\n  explicit Widget(int v);\n"
        "  virtual ~Widget();\n  virtual int get() const;\n  int v;\n};",
        "Widget::Widget() : v(1) {}\nWidget::Widget(int x) : v(x) {}\n"
        "Widget::~Widget() {}\nint Widget::get() const { return v * 10; }",
    ),
    "x.gadget": (
        "struct Gadget { Gadget(long g); long g; };",
        "Gadget::Gadget(long x) : g(x) {}",
    ),
    "x.sealed": (
        # Polymorphic, so `final` lets callers devirtualize `v()`.
        "class Sealed final { public: int s; int get() const; "
        "virtual int v() const; };",
        "int Sealed::get() const { return s + 1; }\n"
        "int Sealed::v() const { return s + 2; }",
    ),
    "x.calc": (
        "class Calc {\npublic:\n  int m(int a);\n  int n(int a);\n  int r();\n"
        "  int g();\n  int g() const;\n  int safe() noexcept;\n  int field;\n"
        "  int cache;\n};",
        "int Calc::m(int a) { return a + 1; }\nint Calc::n(int a) { return a + 2; }\n"
        "int Calc::r() { return 3; }\nint Calc::g() { return 4; }\n"
        "int Calc::g() const { return 5; }\nint Calc::safe() noexcept { return 6; }",
    ),
    "x.poly": (
        "struct Base { virtual int m(); virtual ~Base(); };\n"
        "struct Derived : Base { int m(); };",
        "int Base::m() { return 1; }\nBase::~Base() {}\nint Derived::m() { return 2; }",
    ),
    "x.ns": (
        "namespace lib {\ninline namespace v1 {\nint f1(int a);\nint f2(int a);\n}\n}",
        "namespace lib {\ninline namespace v1 {\nint f1(int a) { return a + 1; }\n"
        "int f2(int a) { return a + 2; }\n}\n}",
    ),
    "x.tagged": ("int tagf(int a);", "int tagf(int a) { return a * 7; }"),
    "x.vbase": (
        "struct VB { int b; virtual ~VB(); };\nstruct VD : VB { int d; virtual ~VD(); };",
        "VB::~VB() {}\nVD::~VD() {}",
    ),
    "x.multi": (
        "struct B1 { int a; virtual ~B1(); virtual int f1(); };\n"
        "struct B2 { int b; virtual ~B2(); virtual int f2(); };\n"
        "struct MI : B1, B2 { virtual ~MI(); int f2(); };",
        "B1::~B1() {}\nint B1::f1() { return 1; }\nB2::~B2() {}\n"
        "int B2::f2() { return 2; }\nMI::~MI() {}\nint MI::f2() { return 22; }",
    ),
    "x.plain": (
        "struct Plain { int a; int get(); };",
        "int Plain::get() { return a + 1; }",
    ),
    "x.config": (
        "struct RecordConfig { unsigned inherited; unsigned local; };\n"
        "unsigned config_local_offset();",
        "#include <cstdint>\nunsigned config_local_offset() { RecordConfig v{}; "
        "return reinterpret_cast<std::uintptr_t>(&v.local) - "
        "reinterpret_cast<std::uintptr_t>(&v); }",
    ),
    "x.over": ("int pick(int a);", "int pick(int a) { return a; }"),
    "x.callbackfield": (
        "namespace slot { template<class Signature> struct CallbackSlot { Signature* call; }; }\n"
        "namespace callbacks { struct Notice {};\n"
        "struct CallbackRecord { slot::CallbackSlot<void()> handler; }; }\n"
        "bool callback_present(const callbacks::CallbackRecord&);",
        "bool callback_present(const callbacks::CallbackRecord& r) { return r.handler.call != nullptr; }",
    ),
    "x.tone": (
        "enum tone { T_LO, T_HI };\nint tone_code(tone t);",
        "int tone_code(tone t) { return t == T_LO ? 1 : 2; }",
    ),
    "x.shade": (
        "enum class shade { dark, light };\nint shade_code(shade s);",
        "int shade_code(shade s) { return s == shade::dark ? 1 : 2; }",
    ),
    "x.cmp": (
        "struct Cmp { int a; };\nstruct Eq { int a; "
        "friend bool operator==(Eq x, Eq y) { return x.a == y.a; } };",
        "",
    ),
    # Member qualifiers and a static data member: layout-neutral edits.
    "x.quals": (
        "struct Quals {\n  mutable int hits;\n  const int k;\n  volatile int reg;\n"
        "  static int count;\n  int get() const;\n};",
        "int Quals::count = 0;\nint Quals::get() const { return k + hits; }",
    ),
    "x.shape": (
        "struct Shape { virtual int area() = 0; virtual ~Shape(); };",
        "Shape::~Shape() {}",
    ),
    "x.ovr": (
        "struct OBase { virtual int h(); virtual ~OBase(); };\n"
        "struct ODer : OBase { int h() override; };",
        "int OBase::h() { return 1; }\nOBase::~OBase() {}\nint ODer::h() { return 2; }",
    ),
    # Default member initializers, default arguments, deprecation, a
    # private static member, restrict and extern "C" linkage.
    "x.defs": (
        "struct Cfg {\n  int depth = 4;\n  int mode = 1;\n"
        "  [[deprecated]] int legacy;\nprivate:\n  static int total;\npublic:\n"
        "  int sum() const;\n};\n"
        "int tune(int a, int b = 3);\nint shrink(int a, int b = 5);\n"
        "int fill(int* __restrict__ p, int n);\n"
        'extern "C" int cfun(int a);',
        "int Cfg::total = 0;\nint Cfg::sum() const { return depth + mode + total; }\n"
        "int tune(int a, int b) { return a + b; }\n"
        "int shrink(int a, int b) { return a - b; }\n"
        "int fill(int* __restrict__ p, int n) { return p ? n : 0; }\n"
        'extern "C" int cfun(int a) { return a * 3; }',
    ),
    # A virtual gaining noexcept, a second converting constructor, a VTT
    # that grows, a field that fits the tail padding, a source-only export.
    "x.vnx": (
        "struct VN { virtual int f(); virtual ~VN(); };",
        "int VN::f() { return 1; }\nVN::~VN() {}",
    ),
    "x.ctor2": ("struct CO { CO(int a); int v; };", "CO::CO(int a) : v(a) {}"),
    "x.vtt": (
        "struct VA { int a; virtual ~VA(); };\n"
        "struct VB2 : virtual VA { int b; virtual ~VB2(); };",
        "VA::~VA() {}\nVB2::~VB2() {}",
    ),
    "x.tailpad": (
        "struct FC { int a; char b; };\nint fc_use(FC* p);",
        "int fc_use(FC* p) { return p->a; }",
    ),
    # Layout probes for the padding-absorbed field edits: the hole between
    # ``a`` and ``b`` (inserted into), and a member that sits in that hole.
    "x.inspad": (
        "struct IP { char a; int b; };\nint ip_use(IP* p);",
        "int ip_use(IP* p) { return p->b; }",
    ),
    "x.rmpad": (
        "struct RP { char a; char x; int b; };\nint rp_use(RP* p);",
        "int rp_use(RP* p) { return p->b; }",
    ),
    "x.helper": ("int enp_a(int a);", "int enp_a(int a) { return a; }"),
    # A dynamic exception specification (before C++17) and an inline function.
    "x.throws": (
        "#if __cplusplus >= 201703L\n#define EDIT_THROWS(...)\n#else\n"
        "#define EDIT_THROWS(...) throw(__VA_ARGS__)\n#endif\n"
        "int thrower(int a) EDIT_THROWS(int);",
        "int thrower(int a) EDIT_THROWS(int) { if (a < 0) throw 1; return a; }",
    ),
    "x.inl": ("inline int inl_add(int a, int b) { return a + b; }", ""),
    "x.extra": ("", ""),
}

# Record- and base-layout probes, one per ``abiforge.model.edit_model`` class the
# layout operators (``abiforge.operators.layout``) generate. Members are
# char/short/int/unsigned only, so the layout is the same at -m32 and LP64.
_LAYOUT_ROLES: dict[str, RoleText] = {
    "lay.ihead": (
        "struct LIH { int a; int b; };\nint lih_use(LIH* p);",
        "int lih_use(LIH* p) { return p->b; }",
    ),
    "lay.imid": (
        "struct LIM { int a; int b; };\nint lim_use(LIM* p);",
        "int lim_use(LIM* p) { return p->b; }",
    ),
    "lay.rhead": (
        "struct LRH { int z; int a; int b; };\nint lrh_use(LRH* p);",
        "int lrh_use(LRH* p) { return p->b; }",
    ),
    "lay.rmid": (
        "struct LRM { int a; int z; int b; };\nint lrm_use(LRM* p);",
        "int lrm_use(LRM* p) { return p->b; }",
    ),
    "lay.rtail": (
        "struct LRT { int a; char b; char c; };\nint lrt_use(LRT* p);",
        "int lrt_use(LRT* p) { return p->a; }",
    ),
    "lay.tsame": (
        "struct LTS { int a; int b; };\nint lts_use(LTS* p);",
        "int lts_use(LTS* p) { return p->a; }",
    ),
    "lay.tshrink": (
        "struct LTK { int a; char c; };\nint ltk_use(LTK* p);",
        "int ltk_use(LTK* p) { return p->c; }",
    ),
    "lay.talign": (
        "struct LTA { char a; char b[4]; };\nint lta_use(LTA* p);",
        "int lta_use(LTA* p) { return p->a; }",
    ),
    "lay.ashrink": (
        "struct LAS { char a[8]; int b; };\nint las_use(LAS* p);",
        "int las_use(LAS* p) { return p->b; }",
    ),
    "lay.agrow": (
        "struct LAG { char a[1]; int b; };\nint lag_use(LAG* p);",
        "int lag_use(LAG* p) { return p->b; }",
    ),
    "lay.ralign": (
        "struct LRA { int a; };\nint lra_use(LRA* p);",
        "int lra_use(LRA* p) { return p->a; }",
    ),
    "lay.radd": ("", ""),
    "lay.bwabs": (
        "struct LBW { unsigned a : 3; unsigned b : 4; };\nint lbw_use(LBW* p);",
        "int lbw_use(LBW* p) { return (int)p->a; }",
    ),
    "lay.bwshift": (
        "struct LBS { unsigned a : 16; unsigned b : 16; int c; };\nint lbs_use(LBS* p);",
        "int lbs_use(LBS* p) { return p->c; }",
    ),
    "lay.bftof": (
        "struct LBF { unsigned a : 8; unsigned b : 8; int c; };\nint lbf_use(LBF* p);",
        "int lbf_use(LBF* p) { return p->c; }",
    ),
    "layb.remove": (
        "struct LB0 { int k; };\nstruct LD0 : LB0 { int d; };\nint ld0_use(LD0* p);",
        "int ld0_use(LD0* p) { return p->d; }",
    ),
    "layb.add": (
        "struct LB1 { int k; };\nstruct LD1 { int d; };\nint ld1_use(LD1* p);",
        "int ld1_use(LD1* p) { return p->d; }",
    ),
    "layb.nonvirt": (
        "struct LB2 { int k; };\nstruct LD2 : virtual LB2 { int d; };\nint ld2_use(LD2* p);\nint ld2_make();",
        "int ld2_use(LD2* p) { return p->d; }\n"
        "// Constructing LD2 makes the compiler emit its full DWARF definition (a\n"
        "// class with a virtual base and no key function is otherwise declaration-only).\n"
        "int ld2_make() { LD2 v; v.d = 1; return v.d; }",
    ),
    "layb.access": (
        "struct LB3 { int k; };\nstruct LD3 : public LB3 { int d; };\nint ld3_use(LD3* p);",
        "int ld3_use(LD3* p) { return p->d; }",
    ),
    "lay.tcopy": (
        "struct LTC { int a; };\nint ltc_get(LTC v);\nint ltc_ptr(const LTC* p);\nint ltc_ref(const LTC& v);",
        "int ltc_get(LTC v) { return v.a; }\nint ltc_ptr(const LTC* p) { return p->a; }\nint ltc_ref(const LTC& v) { return v.a; }",
    ),
    "lay.stdlay": (
        "struct LSL { int a; int b; };\nint lsl_use(LSL* p);",
        "int lsl_use(LSL* p) { return p->a; }",
    ),
}
_XCXX_ROLES.update(_LAYOUT_ROLES)
_LAYOUT_SLOTS: tuple[str, ...] = tuple(f"@@{r}@@" for r in _LAYOUT_ROLES)

# Baselines for operators that each target one ChangeKind no other operator
# reaches (``abiforge.operators.kinds``): one self-contained declaration group
# per role, named ``K*``/``k*`` so they collide with nothing else here.
_KIND_ROLES: dict[str, RoleText] = {
    "k.vtt": (
        "struct KVRoot { virtual int phase(); int value; };\n"
        "struct KVLeft : virtual KVRoot { int phase(); };\n"
        "struct KVRight : virtual KVRoot { int phase(); };\n"
        "struct KVDiamond : KVLeft, KVRight { int phase(); };\n"
        "KVDiamond* kv_make();",
        "int KVRoot::phase() { return 1; }\n"
        "int KVLeft::phase() { return 2; }\n"
        "int KVRight::phase() { return 3; }\n"
        "int KVDiamond::phase() { return 4; }\n"
        "KVDiamond* kv_make() { return new KVDiamond(); }",
    ),
    "k.vbo": (
        "struct KVA { int a; };\nstruct KVB { int b; };\n"
        "struct KVD : virtual KVA, virtual KVB { int d; };\nint kvd_use(KVD* p);\n"
        "int kvd_make();",
        "int kvd_use(KVD* p) { return p->a + p->b + p->d; }\n"
        "int kvd_make() { KVD v; v.a = 1; v.b = 2; v.d = 3; return kvd_use(&v); }",
    ),
    "k.svg": (
        "struct KSA { virtual int f(); };\nstruct KSB { int x; };\n"
        "struct KSD : KSA, KSB { int d; };\nKSD* ksd_make();",
        "int KSA::f() { return 1; }\nKSD* ksd_make() { return new KSD(); }",
    ),
    # Not POD for layout (a user-provided constructor): a derived class may
    # reuse KTP's tail padding, so its data size (dsize) is ABI.
    "k.tpr": (
        "struct KTP { KTP(); int i; char c; };\nint ktp_get(KTP* p);",
        "KTP::KTP() : i(1), c(2) {}\nint ktp_get(KTP* p) { return p->i + p->c; }",
    ),
    "k.rsv": (
        "struct KRS { int a; int reserved1; };\nint krs_get(KRS* p);",
        "int krs_get(KRS* p) { return p->a; }",
    ),
    "k.tvs": (
        "typedef char* kfoo_version_1_2_3;\nint kfoo_len(const char* s);",
        "int kfoo_len(const char* s) { return s[0]; }",
    ),
    "k.hnd": (
        "struct KHC;\ntypedef KHC* khandle;\nkhandle kh_new();",
        "struct KHC { int v; };\nkhandle kh_new() { return new KHC(); }",
    ),
    "k.opq": (
        "struct KOC;\nKOC* koc_new();\nint koc_get(KOC* p);",
        "struct KOC { int v; };\nKOC* koc_new() { return new KOC(); }\n"
        "int koc_get(KOC* p) { return p->v; }",
    ),
    # C names, so the ISA suffix ends the symbol (no mangled parameter list).
    "k.isa": (
        'extern "C" {\nint ksum_avx2(int a);\nint kdot_avx2(int a);\n'
        "int kscl_avx2(int a);\nint ksum_sse2(int a);\nint kdot_sse2(int a);\n"
        "int kscl_sse2(int a);\n}",
        'extern "C" {\nint ksum_avx2(int a) { return a + 1; }\n'
        "int kdot_avx2(int a) { return a + 2; }\nint kscl_avx2(int a) { return a + 3; }\n"
        "int ksum_sse2(int a) { return a + 4; }\nint kdot_sse2(int a) { return a + 5; }\n"
        "int kscl_sse2(int a) { return a + 6; }\n}",
    ),
    "k.inst": (
        # The header promises both instantiations (explicit instantiation
        # declarations), so each is part of the public contract. A template's
        # visibility pragma does not reach an instantiation gcc emits where
        # the template is defined, so -fvisibility=hidden would hide it
        # (clang keeps it); the attribute is the export macro (as xa.tmpl).
        'template <class T> __attribute__((visibility("default"))) T ktwice(T v);\n'
        "extern template int ktwice<int>(int);\n"
        "extern template double ktwice<double>(double);",
        "template <class T> T ktwice(T v) { return v + v; }\n"
        "template int ktwice<int>(int);\ntemplate double ktwice<double>(double);",
    ),
    "k.ovl": (
        "int kput(int a);\nint kput(double a);",
        "int kput(int a) { return a; }\nint kput(double a) { return (int)a + 1; }",
    ),
    "k.inv": (
        "namespace kv { inline namespace v1 { int kv_f(int a); } }",
        "namespace kv { inline namespace v1 { int kv_f(int a) { return a; } } }",
    ),
    "k.exp": (
        "namespace kx { namespace experimental { int kx_f(int a); int kx_g(int a); } }",
        "namespace kx { namespace experimental {\n"
        "int kx_f(int a) { return a; }\nint kx_g(int a) { return a + 1; }\n} }",
    ),
    "k.tag": (
        'struct ktag_a {};\ntemplate <class T> __attribute__((visibility("default"))) int kfam();',
        "template <class T> int kfam() { return (int)sizeof(T); }\n"
        "template int kfam<ktag_a>();",
    ),
    "k.cpo": (
        "namespace kc { int kc_swap(int a); }",
        "namespace kc { int kc_swap(int a) { return -a; } }",
    ),
    "k.ret": (
        "template <class T> struct KBx { T v; };\nKBx<int> kbx_get();",
        "KBx<int> kbx_get() { return KBx<int>{1}; }",
    ),
    "k.tpp": (
        'template <class T> struct KPb { T v; };\nextern "C" int kpb_take(KPb<int> b);',
        'extern "C" int kpb_take(KPb<int> b) { return (int)b.v; }',
    ),
    "k.slk": (
        "struct KSK { int a; };\nint ksk_get(KSK* p);",
        "int ksk_get(KSK* p) { return p->a; }",
    ),
    "k.mtp": (
        "template <class T> struct KMb { T v; };\nint kmb_use(KMb<int>* p);",
        "int kmb_use(KMb<int>* p) { return p->v; }",
    ),
    "k.aeq": (
        "struct KAE { long a; };\nint kae_get(KAE* p);",
        "int kae_get(KAE* p) { return (int)p->a; }",
    ),
    "k.del": (
        "int kdl_keep(int a);\nint kdl_gone(int a);",
        "int kdl_keep(int a) { return a; }\nint kdl_gone(int a) { return a + 1; }",
    ),
    # A public class reaching a detail:: type through a pimpl pointer from an
    # inline member function.
    "k.ibr": (
        "namespace kib { namespace detail { struct Impl { int count; }; }\n"
        "class KW { detail::Impl* p; public: KW(); int n() const { return p->count; } }; }",
        "kib::KW::KW() : p(new detail::Impl{3}) {}",
    ),
    # A polymorphic class whose own symbols (typeinfo, vtable) are exported
    # with it; no free function names it, so narrowing the class's visibility
    # cannot hide a function through GCC's type-visibility constraint.
    "k.tvz": (
        "struct KTV { virtual ~KTV(); virtual int kget(); int v; };",
        "KTV::~KTV() {}\nint KTV::kget() { return v; }",
    ),
    # An unchanged record API whose new side is dumped with less evidence.
    "k.evd": (
        "struct KEV { int a; char c; };\nint kev_get(KEV* p);",
        "int kev_get(KEV* p) { return p->a + p->c; }",
    ),
    # An inline function returning a lambda: callers can hold the result
    # only in ``auto``. kurt_use calls it, so the library emits (weak)
    # symbols for kmake and the closure's call operator. A deduced return
    # type is C++14: under C++11 the group is empty (the operator needs the
    # ``deduced_return`` feature, so no C++11 cell runs it).
    "k.urt": (
        "#if __cplusplus >= 201402L\n"
        "inline auto kmake() { return [](int x) { return x + 7; }; }\n"
        "int kurt_use(int a);\n#endif",
        "#if __cplusplus >= 201402L\nint kurt_use(int a) { return kmake()(a); }\n#endif",
    ),
    # A namespace-scope using-declaration re-exporting a std function: consumer
    # source may spell krx::abs.
    "k.rex": (
        "#include <cstdlib>\nnamespace krx { using std::abs; int krx_f(int a); }",
        "namespace krx { int krx_f(int a) { return std::abs(a); } }",
    ),
    # An exported instantiation that relies on a defaulted trailing template
    # parameter: kdta<int> names kdta<int, int> (U = int by default). The
    # attribute is the export macro, as for k.inst.
    "k.dta": (
        "template <class T, class U = int> "
        '__attribute__((visibility("default"))) U kdta(T v);\n'
        "extern template int kdta<int>(int);",
        "template <class T, class U> U kdta(T v) { return (U)v; }\n"
        "template int kdta<int>(int);",
    ),
    # Empty baselines: the operator adds the declaration.
    "k.pnv": ("", ""),
    "k.stl": ("", ""),
    "k.anon": ("", ""),
}
_XCXX_ROLES.update(_KIND_ROLES)
_LAYOUT_SLOTS += tuple(f"@@{r}@@" for r in _KIND_ROLES)
# Edit-class probes (``abiforge.model.probes``).
_XCXX_ROLES.update(PROBE_ROLES)
_LAYOUT_SLOTS += tuple(f"@@{r}@@" for r in PROBE_ROLES)

XCXX_SEED = Seed(
    name="cxx_more",
    lang="c++",
    header_template=(
        "#ifndef EDIT_SEED_MORE_HPP",
        "#define EDIT_SEED_MORE_HPP",
        _VIS_OPEN,
        "@@x.widget@@",
        "@@x.gadget@@",
        "@@x.sealed@@",
        "@@x.calc@@",
        "@@x.poly@@",
        "@@x.ns@@",
        "@@x.tagged@@",
        "@@x.vbase@@",
        "@@x.multi@@",
        "@@x.plain@@",
        "@@x.config@@",
        "@@x.over@@",
        "@@x.callbackfield@@",
        "@@x.tone@@",
        "@@x.shade@@",
        "@@x.cmp@@",
        "@@x.quals@@",
        "@@x.shape@@",
        "@@x.ovr@@",
        "@@x.defs@@",
        "@@x.vnx@@",
        "@@x.ctor2@@",
        "@@x.vtt@@",
        "@@x.tailpad@@",
        "@@x.inspad@@",
        "@@x.rmpad@@",
        "@@x.helper@@",
        "@@x.throws@@",
        "@@x.inl@@",
        "@@x.extra@@",
        *_LAYOUT_SLOTS,
        _VIS_CLOSE,
        "#endif",
    ),
    source_template=(
        '#include "edit_seed.h"',
        "@@x.widget@@",
        "@@x.gadget@@",
        "@@x.sealed@@",
        "@@x.calc@@",
        "@@x.poly@@",
        "@@x.ns@@",
        "@@x.tagged@@",
        "@@x.vbase@@",
        "@@x.multi@@",
        "@@x.plain@@",
        "@@x.config@@",
        "@@x.over@@",
        "@@x.callbackfield@@",
        "@@x.tone@@",
        "@@x.shade@@",
        "@@x.quals@@",
        "@@x.shape@@",
        "@@x.ovr@@",
        "@@x.defs@@",
        "@@x.vnx@@",
        "@@x.ctor2@@",
        "@@x.vtt@@",
        "@@x.tailpad@@",
        "@@x.inspad@@",
        "@@x.rmpad@@",
        "@@x.helper@@",
        "@@x.throws@@",
        "@@x.inl@@",
        "@@x.extra@@",
        *_LAYOUT_SLOTS,
    ),
    roles=_XCXX_ROLES,
)

# A second C++ library whose baseline carries what a cxx_more edit could
# add: a GNU-unique static, replaced global allocation functions, std::string
# signatures, a by-value trivially copyable struct, an internal type a public
# one embeds, a header-only inline. Gated like c_elf_alt (``xa.gate``).
_NOEXCEPT = "noexcept"
_DEFAULT_VIS = '__attribute__((visibility("default")))'
_XA_ROLES: dict[str, RoleText] = {
    "build.cflags": ("", ""),
    "xa.gate": ("", ""),
    "xa.uniq": (
        "inline int &uniq_counter() { static int n = 0; return n; }\nint uniq_bump();",
        "int uniq_bump() { return ++uniq_counter(); }",
    ),
    "xa.alloc": (
        "",
        # Default visibility, so -fvisibility=hidden still exports them.
        f"{_DEFAULT_VIS} void *operator new(std::size_t n) "
        "{ void *p = std::malloc(n ? n : 1); if (!p) throw std::bad_alloc(); return p; }\n"
        f"{_DEFAULT_VIS} void operator delete(void *p) {_NOEXCEPT} {{ std::free(p); }}\n"
        f"{_DEFAULT_VIS} void operator delete(void *p, std::size_t) {_NOEXCEPT} "
        "{ std::free(p); }",
    ),
    "xa.str": (
        "int s_len(const std::string &s);\nint s_first(const std::string &s);\n"
        "std::string s_up(const std::string &s);\nstd::string s_cat(const std::string &a, "
        "const std::string &b);\nbool s_empty(const std::string &s);\n"
        "std::string s_make(int n);",
        "int s_len(const std::string &s) { return (int)s.size(); }\n"
        "int s_first(const std::string &s) { return s.empty() ? 0 : s[0]; }\n"
        "std::string s_up(const std::string &s) { std::string r = s; "
        "for (char &c : r) if (c >= 'a' && c <= 'z') c = (char)(c - 32); return r; }\n"
        "std::string s_cat(const std::string &a, const std::string &b) { return a + b; }\n"
        "bool s_empty(const std::string &s) { return s.empty(); }\n"
        "std::string s_make(int n) { return std::string((std::size_t)n, 'x'); }",
    ),
    "xa.tv": (
        "struct Tv { int a; };\nint tv_get(Tv t);\n"
        "struct TvBig { long words[3]; };\n"
        "Tv tv_result(); TvBig tv_late(int, double, Tv);\n"
        "int tv_pointer(Tv*); int tv_reference(Tv&);",
        "int tv_get(Tv t) { return t.a + 1; }\n"
        "Tv tv_result() { Tv t = {17}; return t; }\n"
        "TvBig tv_late(int i, double d, Tv t) { TvBig b = {{i,(long)d,t.a}}; return b; }\n"
        "int tv_pointer(Tv* t) { return t->a; } int tv_reference(Tv& t) { return t.a; }",
    ),
    "xa.leak": (
        "namespace lib {\nnamespace detail { struct Impl { int a; }; }\n"
        "struct Holder { detail::Impl impl; int x; };\nint holder_get(const Holder *h);\n}",
        "namespace lib { int holder_get(const Holder *h) { return h->impl.a + h->x; } }",
    ),
    # Never called by the library, so never emitted: header-only.
    "xa.inl": (
        "namespace demo { inline int clampi(int v, int lo, int hi) "
        "{ return v < lo ? lo : v > hi ? hi : v; } }",
        "",
    ),
    # Two explicit instantiations of an internal template, declared
    # ``extern template`` in the header and reached through a public inline.
    "xa.tmpl": (
        'namespace lib {\nnamespace __detail {\ntemplate <class T> __attribute__((visibility("default"))) T walk(T *a, T *b);\n'
        "extern template int walk<int>(int *, int *);\n"
        "extern template float walk<float>(float *, float *);\n}\n"
        "template <class T> inline T sum_range(T *a, T *b) { return __detail::walk<T>(a, b); }\n}",
        "namespace lib { namespace __detail {\n"
        "template <class T> T walk(T *a, T *b) { T s = T(); for (; a != b; ++a) s += *a; return s; }\n"
        "template int walk<int>(int *, int *);\ntemplate float walk<float>(float *, float *);\n} }",
    ),
    "xa.ch": (
        "int count_chars(const char *s);",
        "int count_chars(const char *s) { int n = 0; while (s[n]) ++n; return n; }",
    ),
}

XA_SEED = Seed(
    name="cxx_alt",
    lang="c++",
    header_template=(
        "#ifndef EDIT_SEED_XA_HPP",
        "#define EDIT_SEED_XA_HPP",
        "#include <string>",
        _VIS_OPEN,
        "@@xa.uniq@@",
        "@@xa.str@@",
        "@@xa.tv@@",
        "@@xa.leak@@",
        "@@xa.inl@@",
        "@@xa.tmpl@@",
        "@@xa.ch@@",
        _VIS_CLOSE,
        "#endif",
    ),
    source_template=(
        '#include "edit_seed.h"',
        "#include <cstdlib>",
        "#include <new>",
        "@@xa.uniq@@",
        "@@xa.alloc@@",
        "@@xa.str@@",
        "@@xa.tv@@",
        "@@xa.leak@@",
        "@@xa.tmpl@@",
        "@@xa.ch@@",
    ),
    roles=_XA_ROLES,
    gate_role="xa.gate",
)

# A C++ library for the L4/L5 source evidence variant (``Config.sources``):
# its baseline carries what only source replay and the source graph see -- a
# public macro, a default argument, a header-only inline and template, a
# public entry with an unused internal helper, a virtual hierarchy dispatched
# through a public function. C++98-clean, so every standard builds it. Gated
# (``src.gate``): only ``abiforge.operators.source_evidence`` edits it.
_SRC_ROLES: dict[str, RoleText] = {
    "src.gate": ("", ""),
    "src.macro": ("#define SRC_LIMIT 4", ""),
    "src.dflt": (
        "int src_take(int a, int b = 4);",
        "int src_take(int a, int b) { return a + b; }",
    ),
    "src.inl": ("inline int src_twice(int v) { return v * 2; }", ""),
    "src.tmpl": ("template <class T> T src_scale(T v) { return v * 2; }", ""),
    "src.call": (
        "int src_entry(int v);",
        "static int src_helper(int v) { return v; }\n"
        "int src_entry(int v) { return v; }",
    ),
    "src.vd": (
        "struct SrcBase { virtual ~SrcBase(); virtual int f(); };\n"
        "struct SrcLeft : SrcBase { int f(); };\nint src_dispatch(SrcBase *b);",
        "SrcBase::~SrcBase() {}\nint SrcBase::f() { return 0; }\n"
        "int SrcLeft::f() { return 1; }\nint src_dispatch(SrcBase *b) { return b->f(); }",
    ),
    "src.fn": (
        "int src_count(const char *s);",
        "int src_count(const char *s) { int n = 0; while (s[n]) ++n; return n; }",
    ),
    "src.extra": ("int src_more(int v);", "int src_more(int v) { return v + 2; }"),
}

SRC_SEED = Seed(
    name="cxx_src",
    lang="c++",
    header_template=(
        "#ifndef EDIT_SEED_SRC_HPP",
        "#define EDIT_SEED_SRC_HPP",
        _VIS_OPEN,
        "@@src.macro@@",
        "@@src.dflt@@",
        "@@src.inl@@",
        "@@src.tmpl@@",
        "@@src.call@@",
        "@@src.vd@@",
        "@@src.fn@@",
        "@@src.extra@@",
        _VIS_CLOSE,
        "#endif",
    ),
    source_template=(
        '#include "edit_seed.h"',
        "@@src.dflt@@",
        "@@src.call@@",
        "@@src.vd@@",
        "@@src.fn@@",
        "@@src.extra@@",
    ),
    roles=_SRC_ROLES,
    gate_role="src.gate",
)


# A C++ library laid out as a small project tree for the ``sources`` evidence
# variant: a public header, a private header it includes (``detail/``, never
# given to the dump, so its declarations carry private-header provenance) and
# a second translation unit (``tree_unit2.cpp``, which defines EDIT_UNIT2
# before including the public header). It carries what only a multi-file,
# multi-TU tree shows: private-header provenance, per-TU type definitions,
# anonymous-type coordinates. Gated (``tree.gate``): only
# ``abiforge.operators.source_tree`` edits it.
_TREE_ROLES: dict[str, RoleText] = {
    "tree.gate": ("", ""),
    "tree.anon": (
        "struct TreeHolder { struct { int a; } in; int n; };\n"
        "int tree_holder_n(const TreeHolder *h);",
        "int tree_holder_n(const TreeHolder *h) { return h->n; }",
    ),
    "tree.pair": (
        "#define TREE_TAIL_T int\n"
        "struct TreePair { int a; TREE_TAIL_T tail; };\n"
        "int tree_pair_a(const TreePair *p);\n"
        "int tree_pair_b(const TreePair *p);",
        "int tree_pair_a(const TreePair *p) { return p->a; }",
    ),
    "tree.unit2": ("", "int tree_pair_b(const TreePair *p) { return p->a + 1; }"),
    "tree.fn": ("int tree_count(int v);", "int tree_count(int v) { return v; }"),
    # A public record pointing at a public type, and one pointing at a type
    # the private header defines (the targets of the rename operators).
    "tree.ren": (
        "struct TreeTarget { int v; };\n"
        "struct TreeRef { TreeTarget *t; int n; };\n"
        "int tree_ref_n(const TreeRef *r);",
        "int tree_ref_n(const TreeRef *r) { return r->n; }",
    ),
    "tree.priv": ("struct TreeImpl { int v; };", ""),
    "tree.privref": (
        "struct TreeHandle { TreeImpl *impl; int n; };\n"
        "int tree_handle_n(const TreeHandle *h);",
        "int tree_handle_n(const TreeHandle *h) { return h->n; }",
    ),
    # Private-header declarations an edit adds (empty in the baseline).
    "tree.leak": ("", ""),
    "tree.rtti": ("", ""),
}

TREE_PRIVATE_HEADER = "detail/tree_priv.h"
TREE_SECOND_UNIT = "tree_unit2.cpp"

TREE_SEED = Seed(
    name="cxx_tree",
    lang="c++",
    header_template=(
        "#ifndef EDIT_SEED_TREE_HPP",
        "#define EDIT_SEED_TREE_HPP",
        _VIS_OPEN,
        f'#include "{TREE_PRIVATE_HEADER}"',
        "@@tree.anon@@",
        "@@tree.pair@@",
        "@@tree.fn@@",
        "@@tree.ren@@",
        "@@tree.privref@@",
        _VIS_CLOSE,
        "#endif",
    ),
    source_template=(
        '#include "edit_seed.h"',
        "@@tree.anon@@",
        "@@tree.pair@@",
        "@@tree.fn@@",
        "@@tree.ren@@",
        "@@tree.privref@@",
        "@@tree.leak@@",
        "@@tree.rtti@@",
    ),
    roles=_TREE_ROLES,
    gate_role="tree.gate",
    extra_files=(
        (
            TREE_PRIVATE_HEADER,
            (
                "#ifndef EDIT_SEED_TREE_PRIV_HPP",
                "#define EDIT_SEED_TREE_PRIV_HPP",
                "@@tree.priv@@",
                "@@tree.leak@@",
                "@@tree.rtti@@",
                "#endif",
            ),
        ),
        (
            TREE_SECOND_UNIT,
            ("#define EDIT_UNIT2 1", '#include "edit_seed.h"', "@@tree.unit2@@"),
        ),
    ),
)

# One record, two exposures, for entity-attributed layout edits
# (``abiforge.operators.attribution``). ``c_opaque``: ``struct S`` is defined
# only in the library's source; the header names it through an opaque handle
# the library allocates and frees, so its layout is no part of the public
# contract. ``c_byval``: the same ``struct S`` is defined in the header and
# passed by value, so a client depends on its size and offsets. Each seed also
# carries two builtin-only functions: ``f`` (an edit may remove it) and ``g``
# (a witness no edit touches). Gated: only the attribution operators edit them.
OPAQUE_S = "struct S { int a; int b; };"
_OPAQUE_ROLES: dict[str, RoleText] = {
    "opq.gate": ("", ""),
    "opq.s": ("", OPAQUE_S),
    "opq.api": (
        "typedef struct S S;\nS *s_new(int a, int b);\nint s_sum(const S *s);\n"
        "void s_free(S *s);",
        "S *s_new(int a, int b) { S *s = (S *)calloc(1, sizeof *s); s->a = a; "
        "s->b = b; return s; }\nint s_sum(const S *s) { return s->a * 3 + s->b; }\n"
        "void s_free(S *s) { free(s); }",
    ),
    "opq.f": ("int opq_f(int x);", "int opq_f(int x) { return x * 5; }"),
    "opq.g": ("int opq_g(int x);", "int opq_g(int x) { return x + 7; }"),
}

OPAQUE_SEED = Seed(
    name="c_opaque",
    lang="c",
    header_template=(
        "#ifndef EDIT_SEED_OPQ_H",
        "#define EDIT_SEED_OPQ_H",
        _VIS_OPEN,
        "@@opq.api@@",
        "@@opq.f@@",
        "@@opq.g@@",
        _VIS_CLOSE,
        "#endif",
    ),
    source_template=(
        '#include "edit_seed.h"',
        "#include <stdlib.h>",
        "@@opq.s@@",
        "@@opq.api@@",
        "@@opq.f@@",
        "@@opq.g@@",
    ),
    roles=_OPAQUE_ROLES,
    gate_role="opq.gate",
)

_BYVAL_ROLES: dict[str, RoleText] = {
    "bv.gate": ("", ""),
    "bv.s": (OPAQUE_S, ""),
    "bv.api": (
        "void s_init(struct S *s, int a, int b);\nint s_sum(struct S s);",
        "void s_init(struct S *s, int a, int b) { memset(s, 0x11, sizeof *s); "
        "s->a = a; s->b = b; }\nint s_sum(struct S s) { return s.a * 3 + s.b; }",
    ),
    "bv.f": ("int bv_f(int x);", "int bv_f(int x) { return x * 5; }"),
    "bv.g": ("int bv_g(int x);", "int bv_g(int x) { return x + 7; }"),
}

BYVAL_SEED = Seed(
    name="c_byval",
    lang="c",
    header_template=(
        "#ifndef EDIT_SEED_BV_H",
        "#define EDIT_SEED_BV_H",
        _VIS_OPEN,
        "@@bv.s@@",
        "@@bv.api@@",
        "@@bv.f@@",
        "@@bv.g@@",
        _VIS_CLOSE,
        "#endif",
    ),
    source_template=(
        '#include "edit_seed.h"',
        "#include <string.h>",
        "@@bv.api@@",
        "@@bv.f@@",
        "@@bv.g@@",
    ),
    roles=_BYVAL_ROLES,
    gate_role="bv.gate",
)


# c_layout: the union and bit-field fixtures of ``model/fragments`` (one role
# per operator old state), with ``lf.gate`` admitting only their operators.
def _layout_seed() -> Seed:
    from abiforge.model.fragments import LAYOUT_FIXTURES, role_text

    roles: dict[str, RoleText] = {"lf.gate": ("", "")}
    for fx in LAYOUT_FIXTURES:
        roles[fx.role] = role_text(fx.id, fx.records)
    slots = tuple(f"@@{fx.role}@@" for fx in LAYOUT_FIXTURES)
    return Seed(
        name="c_layout",
        lang="c",
        header_template=(
            "#ifndef EDIT_SEED_LF_H",
            "#define EDIT_SEED_LF_H",
            "#include <stdint.h>",
            _VIS_OPEN,
            *slots,
            _VIS_CLOSE,
            "#endif",
        ),
        source_template=('#include "edit_seed.h"', "#include <string.h>", *slots),
        roles=roles,
        gate_role="lf.gate",
    )


LAYOUT_SEED = _layout_seed()

# cxx_dialect: one library rebuilt under a newer C++ standard with identical
# source text (research/standard-space, cpp.csv). Two declarations whose type
# the standard itself changes -- a noexcept function-pointer parameter (part
# of the function type from C++17, P0012R1) and the element type of a u8
# literal (char8_t from C++20, P0482R6) -- and one whose type no revision
# changes. ``build.cflags`` carries the new side's ``-std=``; ``dl.gate``
# admits only ``operators/dialect``.
_DIALECT_ROLES: dict[str, RoleText] = {
    "dl.gate": ("", ""),
    "dl.cb": (
        "void dl_register(void (*cb)() noexcept);",
        "void dl_register(void (*cb)() noexcept) { if (cb) cb(); }",
    ),
    "dl.u8": (
        'int dl_take(decltype(u8"x"[0]) c);',
        'int dl_take(decltype(u8"x"[0]) c) { return (int)c; }',
    ),
    "dl.keep": ("int dl_keep(int v);", "int dl_keep(int v) { return v + 1; }"),
    "build.cflags": ("", ""),
}

DIALECT_SEED = Seed(
    name="cxx_dialect",
    lang="c++",
    header_template=(
        "#ifndef EDIT_SEED_DL_HPP",
        "#define EDIT_SEED_DL_HPP",
        _VIS_OPEN,
        "@@dl.cb@@",
        "@@dl.u8@@",
        "@@dl.keep@@",
        _VIS_CLOSE,
        "#endif",
    ),
    source_template=('#include "edit_seed.h"', "@@dl.cb@@", "@@dl.u8@@", "@@dl.keep@@"),
    roles=_DIALECT_ROLES,
    gate_role="dl.gate",
)

_MAP_SLOTS = tuple(f"@@{role}@@" for role in MAP_ROLES)
MAP_SEED = Seed(
    name="cxx_linux_map",
    lang="c++",
    header_template=(
        "#ifndef EDIT_SEED_LINUX_MAP_H",
        "#define EDIT_SEED_LINUX_MAP_H",
        _VIS_OPEN,
        *_MAP_SLOTS,
        _VIS_CLOSE,
        "#endif",
    ),
    source_template=(
        '#include "edit_seed.h"',
        "#include <cstdio>",
        "#include <stddef.h>",
        *_MAP_SLOTS,
    ),
    roles=MAP_ROLES,
    gate_role="map.gate",
)


# A library installed in a SYCL runtime directory: beside it the runtime
# (``libsycl.so``, the DPC++ marker) and an OpenCL PI plugin exporting
# ``piPluginInit`` and ``piextDeviceSelect`` (PI 1.1 by its landmarks). The
# siblings are plain C shared objects: they model the distribution's
# inventory, which is what a dump reads, not device execution. Gated: only
# operators naming ``sy.gate`` apply.
# The runtime's versioned file carries its version; the OpenCL plugin names
# the driver it dlopens (a string, ``build.siblings``).
SYCL_RUNTIME_SIBLINGS = (
    "libsycl.so: runtimeAnchor\nlibsycl.so.9.0.0: runtimeAnchor\n"
    "libpi_opencl.so: piPluginInit piextDeviceSelect libOpenCL.so.1"
)
SYCL_RT_SEED = Seed(
    name="c_sycl_rt",
    lang="c",
    header_template=(
        "#ifndef EDIT_SEED_SYCL_RT_H",
        "#define EDIT_SEED_SYCL_RT_H",
        _VIS_OPEN,
        "@@sy@@",
        _VIS_CLOSE,
        "#endif",
    ),
    source_template=('#include "edit_seed.h"', "@@sy@@"),
    roles={
        "sy.gate": ("", ""),
        "sy": ("int sy_offload(int n);", "int sy_offload(int n) { return n + 1; }"),
        "build.siblings": (SYCL_RUNTIME_SIBLINGS, ""),
    },
    gate_role="sy.gate",
)


# A C++ library offering each entry point twice, on the host and on a
# ``sycl::queue&`` (oneDAL's shape). The queue type is only declared, so a
# plain C++ compiler builds it: the overload family is a header fact, the
# kernels behind it are not modelled. Gated: only operators naming
# ``sq.gate`` apply.
_SQ_QUEUE = "namespace sycl { inline namespace _V1 { class queue; } }"


def sycl_queue_overloads(*names: str, queue: bool = True) -> RoleText:
    """Host overloads of *names*, plus ``sycl::queue&`` twins when *queue*."""
    head, src = [_SQ_QUEUE], []
    for n in names:
        head.append(f"int {n}(float *p, unsigned long n);")
        src.append(
            f"int {n}(float *p, unsigned long n) {{ return (int)n + (p != 0); }}"
        )
        if queue:
            head.append(f"int {n}(sycl::queue &q, float *p, unsigned long n);")
            src.append(
                f"int {n}(sycl::queue &q, float *p, unsigned long n) "
                f"{{ return (int)n + 2 * (&q != 0) + (p != 0); }}"
            )
    return "\n".join(head), "\n".join(src)


SYCL_ENTRY_POINTS = ("sq_compute", "sq_train")
SYCL_QUEUE_SEED = Seed(
    name="cxx_sycl",
    lang="c++",
    header_template=(
        "#ifndef EDIT_SEED_SQ_HPP",
        "#define EDIT_SEED_SQ_HPP",
        _VIS_OPEN,
        "@@sq@@",
        _VIS_CLOSE,
        "#endif",
    ),
    source_template=('#include "edit_seed.h"', "@@sq@@"),
    roles={
        "sq.gate": ("", ""),
        "sq": sycl_queue_overloads(*SYCL_ENTRY_POINTS),
    },
    gate_role="sq.gate",
)


# Explicit class-template instantiations behind an umbrella header
# (``abiforge.model.template_seed``; ``abiforge.operators.templates``).
TMPL_SEED = Seed(
    name="cxx_tmpl",
    lang="c++",
    header_template=TMPL_HEADER,
    source_template=TMPL_SOURCE,
    roles=TMPL_ROLES,
    gate_role="tm.gate",
    extra_files=TMPL_EXTRA_FILES,
    include_root=True,
)


# Implicit derived and complete-object destructor imports (Itanium ABI).
# Keep their extra ABI entry points out of the template export census.
LIFETIME_SEED = Seed(
    name="cxx_lifetime",
    lang="c++",
    header_template=(
        "#ifndef EDIT_SEED_LIFETIME_H",
        "#define EDIT_SEED_LIFETIME_H",
        _VIS_OPEN,
        "@@life.base_dtor@@",
        "@@life.complete_dtor@@",
        _VIS_CLOSE,
        "#endif",
    ),
    source_template=(
        '#include "edit_seed.h"',
        "@@life.base_dtor@@",
        "@@life.complete_dtor@@",
    ),
    roles={
        "life.gate": ("", ""),
        "life.base_dtor": (
            "namespace detail { struct LifeBase { ~LifeBase(); }; }\n"
            "struct LifeDerived : detail::LifeBase {};",
            "detail::LifeBase::~LifeBase() {}",
        ),
        "life.complete_dtor": (
            "struct LifeValue { ~LifeValue(); };",
            "LifeValue::~LifeValue() {}",
        ),
    },
    gate_role="life.gate",
)


# A ``std::function`` interface (``abiforge.model.callback_seed``), apart from
# the broad seeds because its standard header is expensive to parse.
CALLBACK_SEED = Seed(
    name="cxx_callback",
    lang="c++",
    header_template=CB_HEADER,
    source_template=CB_SOURCE,
    roles=CB_ROLES,
    gate_role=CB_GATE,
)


# Names, overloads, templates and constant expressions a public header offers
# (``abiforge.model.api_names_seed``; ``abiforge.operators.api_names``).
NAMES_SEED = Seed(
    name="cxx_names",
    lang="c++",
    header_template=NM_HEADER,
    source_template=NM_SOURCE,
    roles=NM_ROLES,
    gate_role="nm.gate",
)


def _fact_seed(name: str, gate: str, roles: dict[str, RoleText]) -> Seed:
    header, source = _fact_templates(name.upper(), roles)
    return Seed(name, "c", header, source, roles, gate_role=gate)


# Binary facts no other baseline carries (``abiforge.model.binary_facts_seed``;
# ``abiforge.operators.binary_facts``).
FACTS_SEED = _fact_seed("c_facts", FACTS_GATE, FACTS_ROLES)
BTF_SEED = _fact_seed("c_btf", BTF_GATE, BTF_ROLES)
SPIRV_SEED = _fact_seed("c_sycl_mod", SPIRV_GATE, SPIRV_ROLES)


# Common library edits crossed with their contexts (``abiforge.model.common_edits``;
# ``abiforge.operators.common``).
_COMMON: tuple[Seed, ...] = tuple(
    Seed(
        name=s.name,
        lang=s.lang,
        header_template=s.header(),
        source_template=s.source(),
        roles=s.roles(),
        gate_role=s.gate,
        extra_files=s.extra_files(),
        # The inner header is one of the library's own.
        include_root=bool(s.included),
    )
    for s in COMMON_SEEDS
)


# Declaration edits of a public header (``abiforge.model.api_basis``;
# ``abiforge.operators.api_basis``), one gated seed per family.
API_BASIS_SEEDS: tuple[Seed, ...] = tuple(
    Seed(
        f.seed,
        f.lang,
        f.header_template,
        f.source_template,
        f.roles,
        gate_role=f.gate,
        extra_files=f.extra_files,
        installs_headers=bool(f.extra_files),
    )
    for f in API_FAMILIES
)


SEEDS: tuple[Seed, ...] = (
    C_SEED,
    CXX_SEED,
    STDLIB_SEED,
    ELF_SEED,
    ALT_SEED,
    XCXX_SEED,
    XA_SEED,
    SRC_SEED,
    TREE_SEED,
    OPAQUE_SEED,
    BYVAL_SEED,
    LAYOUT_SEED,
    DIALECT_SEED,
    MAP_SEED,
    SYCL_RT_SEED,
    SYCL_QUEUE_SEED,
    TMPL_SEED,
    LIFETIME_SEED,
    CALLBACK_SEED,
    NAMES_SEED,
    FACTS_SEED,
    BTF_SEED,
    SPIRV_SEED,
    *_COMMON,
    *API_BASIS_SEEDS,
)
SEED_BY_NAME: dict[str, Seed] = {s.name: s for s in SEEDS}
