# Copyright 2026 Nikolay Petrov
# SPDX-License-Identifier: Apache-2.0
#
# Licensed under the Apache License, Version 2.0 (the "License");
# you may not use this file except in compliance with the License.
# You may obtain a copy of the License at
#
#     http://www.apache.org/licenses/LICENSE-2.0
#
# Unless required by applicable law or agreed to in writing, software
# distributed under the License is distributed on an "AS IS" BASIS,
# WITHOUT WARRANTIES OR CONDITIONS OF ANY KIND, either express or implied.
# See the License for the specific language governing permissions and
# limitations under the License.

"""ADR-097 D4: ``bind(observe(X, class(E)), E)`` equals today's export-bound
parse of ``X`` with exports ``E``, field by field.

The oracle is the backend's own parser built with ``E`` (what a member dump
uses today), read through ``read_header_ast``. The surface is
observed from that same parse, so the parse class matches by construction.
Each header is checked under several export tables derived from what it
declares: none, all guessed spellings, every other one, the bare names (the
extern-"C" override trigger), and a header-only dump.

The integration tier runs a hand-written corpus on both backends. The slow
tier runs every catalog case's headers (``catalog/cases/*/v1.h``, ``v2.h``).
"""

from __future__ import annotations

import dataclasses
import json
import re
import shutil
import sys
from copy import copy
from pathlib import Path

import pytest
from _clang_ast_cache_isolation import _isolate_ast_cache, _reset_ast_memo

from abicheck.dumper_clang import _ClangAstParser
from abicheck.errors import SnapshotError
from abicheck.extract.header_ast_fields import (
    HeaderAstFields,
    _normalize_header_ast_fields,
    read_header_ast,
)
from abicheck.extract.header_parse_class import parse_class_of
from abicheck.extract.header_surface import (
    bind,
    observation_source,
    observe,
    rebind_fields,
)
from abicheck.extract.headers.backend_protocol import (
    HeaderAstBackend,
    HeaderParseRequest,
)
from abicheck.extract.headers.castxml.backend import CastxmlBackend
from abicheck.extract.headers.castxml.dumper import _CastxmlParser
from abicheck.extract.headers.clang.backend import ClangBackend
from abicheck.model.header_surface_inputs import (
    CxxAbiTarget,
    ExportTable,
    HeaderLanguage,
    ParseClass,
)

_HAVE_CASTXML = shutil.which("castxml") is not None
_HAVE_CLANG = shutil.which("clang") is not None or shutil.which("clang++") is not None

_REPO = Path(__file__).resolve().parents[1]

_CORPUS: dict[str, tuple[str, str]] = {
    "cxx.h": (
        "c++",
        """#pragma once
namespace lib {
struct Point { int x; int y; };
class Widget {
 public:
  Widget();
  virtual ~Widget();
  virtual int area() const;
  bool operator==(const Widget&) const = default;
  static int count;
 private:
  int w;
};
int add(int a, int b);
inline int twice(int a) { return 2 * a; }
extern int counter;
template <class T> T ident(T v) { return v; }
}
extern "C" int c_entry(int);
extern "C" int c_global;
""",
    ),
    "plain.h": (
        "c",
        """#pragma once
struct Node { struct Node *next; int value; };
enum Mode { MODE_A, MODE_B = 4 };
typedef int (*callback_t)(int);
int run(struct Node *head, callback_t cb);
extern const int version;
static inline int local_helper(void) { return 0; }
""",
    ),
    # A C header parsed as C++: unmangled exports select the extern-"C"
    # spelling of a declaration with no linkage specification.
    "c_as_cxx.h": (
        "c++",
        """#pragma once
struct Pod { int a; double b; };
int pod_fn(struct Pod *p);
extern int pod_count;
""",
    ),
}


def _export_tables(fields: HeaderAstFields) -> dict[str, ExportTable]:
    mangled = sorted(
        {d.mangled for d in (*fields.functions, *fields.variables) if d.mangled}
    )
    bare = sorted({d.name for d in (*fields.functions, *fields.variables)})
    return {
        "none": ExportTable(),
        "all": ExportTable.of(mangled, ()),
        "alternate": ExportTable.of(mangled[::2], mangled[1::2][:1]),
        "bare": ExportTable.of(bare, ()),
        "header_only": ExportTable(no_binary_evidence=True),
    }


def _parse(
    backend: HeaderAstBackend,
    header: Path,
    lang: str | None,
    exports: ExportTable,
    *,
    option_tokens: tuple[str, ...] = (),
    includes: tuple[Path, ...] = (),
) -> object:
    return backend.parse(
        HeaderParseRequest(
            headers=[header],
            extra_includes=[header.parent, *includes],
            gcc_option_tokens=option_tokens,
            lang=lang,
            exported_dynamic=set(exports.dynamic),
            exported_static=set(exports.static),
            public_header_paths=[str(header)],
            no_binary_evidence=exports.no_binary_evidence,
        )
    )


def _reference_parse(
    parser: object, exports: ExportTable, producer: str
) -> HeaderAstFields:
    """Rebuild the former parser-time binding over the frontend's same AST."""
    source = observation_source(parser)
    if source is not None and source.prepare is not None:
        source.prepare()
    if isinstance(parser, _CastxmlParser):
        oracle = copy(parser)
        oracle._ctx = copy(parser._ctx)
        oracle._ctx.exports = exports
        oracle._ctx.cxx_only_files = None
        oracle._ctx.export_lookups = {}
        oracle._ctx.spelling_choices = {}
        oracle._ctx.function_dependencies = {}
    elif isinstance(parser, _ClangAstParser):
        oracle = copy(parser)
        oracle._exports = exports
        oracle.export_lookups = {}
    else:
        raise TypeError(type(parser).__name__)
    fields = read_header_ast(oracle, producer)
    return dataclasses.replace(
        fields, semantic_ir=_normalize_header_ast_fields(fields, producer=producer)
    )


def _differences(left: HeaderAstFields, right: HeaderAstFields) -> list[str]:
    return [
        f.name
        for f in dataclasses.fields(HeaderAstFields)
        if getattr(left, f.name) != getattr(right, f.name)
    ]


def _assert_equivalent(
    backend: HeaderAstBackend,
    header: Path,
    lang: str | None,
    *,
    option_tokens: tuple[str, ...] = (),
    includes: tuple[Path, ...] = (),
) -> None:
    def parse(exports: ExportTable) -> object:
        return _parse(
            backend,
            header,
            lang,
            exports,
            option_tokens=option_tokens,
            includes=includes,
        )

    neutral = observe(parse(ExportTable()), producer=backend.name)
    for label, exports in _export_tables(neutral.fields).items():
        parser = parse(exports)
        oracle = _reference_parse(parser, exports, backend.name)
        surface = observe(parser, producer=backend.name)
        bound = bind(surface, exports)
        assert _differences(bound, oracle) == [], (
            f"{backend.name} {header.name} exports={label}"
        )
        # The surface of this export table's parse class (ADR-097 D2): the
        # same AST, observed without exports. Until step 4 the parse class can
        # differ between export tables, so a surface from another table's
        # parse is not this one's.
        _assert_rebinds_without_the_ast(surface.fields, oracle, exports, backend.name)


#: Binding bookkeeping, not observations: a lookup records the linker
#: spelling the parse chose, so the neutral and bound parses' lookups differ
#: by construction while every observed field must agree.
_BOOKKEEPING = frozenset({"function_export_lookups", "variable_export_lookups"})


def _assert_rebinds_without_the_ast(neutral, oracle, exports, producer) -> None:
    """Steps 2-3: re-deciding the neutral surface's recorded choices for
    *exports* -- the extern-"C" spellings, then the export annotations --
    reproduces the export-bound parse in every field, ``semantic_ir``
    included, without re-reading the AST."""
    rebound = rebind_fields(neutral, exports, producer)
    assert [
        name for name in _differences(rebound, oracle) if name not in _BOOKKEEPING
    ] == []


#: The C++ standard library headers (C++23); clang on a host without a C++
#: standard library cannot find them. Any other missing include fails.
_CXX_STANDARD_HEADERS = frozenset(
    """
    algorithm any array atomic barrier bit bitset cassert cctype cerrno cfenv
    cfloat charconv chrono cinttypes climits clocale cmath codecvt compare
    complex concepts condition_variable coroutine csetjmp csignal cstdarg
    cstddef cstdint cstdio cstdlib cstring ctime cuchar cwchar cwctype deque
    exception execution expected filesystem flat_map flat_set format
    forward_list fstream functional future generator initializer_list iomanip
    ios iosfwd iostream istream iterator latch limits list locale map mdspan
    memory memory_resource mutex new numbers numeric optional ostream print
    queue random ranges ratio regex scoped_allocator semaphore set
    shared_mutex source_location span spanstream sstream stack stacktrace
    stdexcept stdfloat stop_token streambuf string string_view strstream
    syncstream system_error thread tuple type_traits typeindex typeinfo
    unordered_map unordered_set utility valarray variant vector version
    """.split()
)

_MISSING_INCLUDE = re.compile(r"fatal error: '([^']+)' file not found")
_ERROR_LINE = re.compile(r"^.*\b(?:fatal )?error: .*$", re.MULTILINE)


def _missing_system_include(
    backend: HeaderAstBackend, header: Path, exc: SnapshotError
) -> bool:
    """Whether *exc* is clang missing a C++ standard library header."""
    if backend.name != "clang":
        return False
    # Every error diagnostic must be a missing standard header: a mixed
    # failure (an #error, a syntax error) is a real failure, not a host limit.
    errors = _ERROR_LINE.findall(str(exc))
    missing = [_MISSING_INCLUDE.search(line) for line in errors]
    return bool(errors) and all(
        m is not None
        and m.group(1) in _CXX_STANDARD_HEADERS
        and not (header.parent / m.group(1)).exists()
        for m in missing
    )


_STANDARD_INCLUDE = re.compile(r"^\s*#\s*include\s*<([^>]+)>", re.MULTILINE)


def _host_cannot_parse_its_standard_headers(
    backend: HeaderAstBackend, header: Path, scratch: Path
) -> bool:
    """Whether *backend* fails on the C++ standard headers *header* includes,
    parsed alone.

    Asked of the host, not read from the diagnostic: a Windows clang over
    MinGW's libstdc++ fails inside ``<memory>`` itself, with no missing file
    to name. When the standard headers alone parse, the case's own failure
    is a real one.
    """
    standard = sorted(
        {
            name
            for name in _STANDARD_INCLUDE.findall(header.read_text(encoding="utf-8"))
            if name in _CXX_STANDARD_HEADERS and not (header.parent / name).exists()
        }
    )
    if not standard:
        return False
    probe = scratch / "standard_headers_only.hpp"
    probe.write_text("".join(f"#include <{name}>\n" for name in standard))
    try:
        _parse(backend, probe, "c++", ExportTable())
    except SnapshotError:
        return True
    return False


def _backends() -> list[HeaderAstBackend]:
    found: list[HeaderAstBackend] = []
    if _HAVE_CASTXML:
        found.append(CastxmlBackend())
    if _HAVE_CLANG:
        found.append(ClangBackend())
    return found


@pytest.fixture
def isolated_cache(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    _isolate_ast_cache(monkeypatch, tmp_path)
    _reset_ast_memo()


@pytest.mark.integration
@pytest.mark.skipif(not (_HAVE_CASTXML or _HAVE_CLANG), reason="needs castxml or clang")
@pytest.mark.parametrize("name", sorted(_CORPUS))
def test_bind_of_observe_equals_export_bound_parse(
    name: str, tmp_path: Path, isolated_cache: None
) -> None:
    lang, text = _CORPUS[name]
    header = tmp_path / name
    header.write_text(text, encoding="utf-8")
    for backend in _backends():
        _assert_equivalent(backend, header, lang)


@pytest.mark.integration
@pytest.mark.skipif(not (_HAVE_CASTXML or _HAVE_CLANG), reason="needs castxml or clang")
def test_parse_class_correlates_language_but_reads_full_abi_evidence(
    tmp_path: Path, isolated_cache: None
) -> None:
    header = tmp_path / "api.h"
    header.write_text("int api(int);\n", encoding="utf-8")
    # MSVC and Itanium exports coexist. Only the Itanium one names a
    # declaration in this header, but the other one still affects the ABI.
    cases = (
        (
            ExportTable.of({"?elsewhere@@YAHH@Z"}, ()),
            ParseClass(HeaderLanguage.C, CxxAbiTarget.MSVC),
        ),
        (
            ExportTable.of((), {"_Z3apii"}),
            ParseClass(HeaderLanguage.CXX, CxxAbiTarget.ITANIUM),
        ),
        (
            ExportTable.of({"?elsewhere@@YAHH@Z"}, {"_Z3apii"}),
            ParseClass(HeaderLanguage.CXX),
        ),
    )
    for backend in _backends():
        for exports, expected in cases:
            parser = _parse(backend, header, None, exports)
            assert parse_class_of(parser, backend.name, exports) == expected
            surface = observe(parser, producer=backend.name)
            assert surface.parse_class.language is expected.language


@pytest.mark.integration
@pytest.mark.skipif(
    not (_HAVE_CASTXML and _HAVE_CLANG), reason="needs castxml and clang"
)
def test_castxml_call_traits_do_not_require_an_exported_record_slot(
    tmp_path: Path, isolated_cache: None
) -> None:
    header = tmp_path / "api.hpp"
    header.write_text(
        "struct Payload { int value; };\nvoid header_only(Payload p);\nint api(int);\n",
        encoding="utf-8",
    )
    backend = CastxmlBackend()
    for exports in (ExportTable(), ExportTable.of({"_Z3apii"}, ())):
        surface = observe(
            _parse(backend, header, "c++", exports), producer=backend.name
        )
        record = next(
            record for record in surface.fields.types if record.name == "Payload"
        )
        assert record.trivial_for_calls is True


@pytest.mark.integration
@pytest.mark.skipif(
    not (_HAVE_CASTXML and _HAVE_CLANG), reason="needs castxml and clang"
)
@pytest.mark.skipif(
    sys.platform == "win32", reason="uses the same default ABI class on Unix"
)
@pytest.mark.parametrize("producer", ["castxml", "clang"])
def test_warm_observation_rebinds_across_requests(
    producer: str, tmp_path: Path, isolated_cache: None, monkeypatch: pytest.MonkeyPatch
) -> None:
    from abicheck.extract import header_surface
    from abicheck.extract.headers.clang import backend as clang_backend
    from abicheck.storage.header_ast_cache import ast_acquisition_scope

    header = tmp_path / "api.hpp"
    header.write_text(
        "struct Payload { int value; };\n"
        "typedef Payload PayloadAlias;\n"
        "enum Kind { kOne, kTwo };\n"
        "Payload uses_records(PayloadAlias p);\n"
        "int api(int);\n",
        encoding="utf-8",
    )
    backend = CastxmlBackend() if producer == "castxml" else ClangBackend()
    exports_a = ExportTable.of({"api"}, ())
    exports_b = ExportTable.of((), {"_Z3apii"})
    original = header_surface.read_header_ast
    calls = []
    probes = []
    original_probe = clang_backend.probe_enum_types

    def counted_probe(*args, **kwargs):
        probes.append(1)
        return original_probe(*args, **kwargs)

    monkeypatch.setattr(clang_backend, "probe_enum_types", counted_probe)

    def counted(*args, **kwargs):
        calls.append(1)
        return original(*args, **kwargs)

    monkeypatch.setattr(header_surface, "read_header_ast", counted)
    with ast_acquisition_scope():
        a = observe(_parse(backend, header, "c++", exports_a), producer=backend.name)

    # A fresh request with another export table uses the same disk artifact
    # when its effective ABI class is the same.
    with ast_acquisition_scope():
        warm = observe(_parse(backend, header, "c++", exports_b), producer=backend.name)
    assert _differences(a.fields, warm.fields) == []
    from abicheck.model.declaration_headers import declaring_header

    assert declaring_header(warm.fields.typedefs, "PayloadAlias") == str(header)
    assert len(calls) == 1
    assert len(probes) == (1 if producer == "clang" else 0)

    cold_binding = bind(a, exports_b)
    warm_binding = bind(warm, exports_b)
    assert _differences(cold_binding, warm_binding) == []
    assert (
        next(fn for fn in warm_binding.functions if fn.name == "api").mangled
        == "_Z3apii"
    )
    spellings = {"castxml": "api", "clang": "_Z3apii"}
    assert (
        next(fn for fn in bind(warm, exports_a).functions if fn.name == "api").mangled
        == spellings[producer]
    )

    header.write_text("int added();\n", encoding="utf-8")
    with ast_acquisition_scope():
        changed = observe(
            _parse(backend, header, "c++", exports_a), producer=backend.name
        )
    assert {fn.name for fn in changed.fields.functions} == {"added"}
    assert len(calls) == 2


_FIELD_SHAPES = sorted((_REPO / "tests" / "field_shapes").glob("*/v*/api.h"))


@pytest.mark.integration
@pytest.mark.skipif(not (_HAVE_CASTXML or _HAVE_CLANG), reason="needs castxml or clang")
@pytest.mark.parametrize(
    "header", _FIELD_SHAPES, ids=lambda p: f"{p.parents[1].name}/{p.parent.name}"
)
def test_field_shape_headers_bind_equivalently(
    header: Path, isolated_cache: None
) -> None:
    case = header.parents[1]
    truth = json.loads((case / "ground_truth.json").read_text(encoding="utf-8"))
    if sys.platform not in truth.get("platforms", ["linux"]):
        pytest.skip("field shape's ground truth is specific to another platform")
    options = tuple(f"-D{name}" for name in truth.get("parse_defines", ()))
    includes = tuple(case / path for path in truth.get("parse_includes", ()))
    for backend in _backends():
        _assert_equivalent(
            backend, header, "c++", option_tokens=options, includes=includes
        )


@pytest.mark.integration
@pytest.mark.skipif(not _HAVE_CLANG, reason="needs clang")
def test_clang_observation_retries_an_unavailable_enum_probe(
    tmp_path: Path, isolated_cache: None, monkeypatch: pytest.MonkeyPatch
) -> None:
    from abicheck.extract import cache_dep_manifest
    from abicheck.extract.headers.clang import backend as clang_backend
    from abicheck.storage.header_ast_cache import ast_acquisition_scope

    header = tmp_path / "enum.h"
    header.write_text("enum Mode { MODE_A, MODE_B = 4 };\n", encoding="utf-8")
    backend = ClangBackend()
    original = clang_backend.probe_enum_types
    probes = 0

    def fail_once(*args, **kwargs):
        nonlocal probes
        probes += 1
        if probes == 1:
            cache_dep_manifest.note_uncacheable()
            return {}
        return original(*args, **kwargs)

    monkeypatch.setattr(clang_backend, "probe_enum_types", fail_once)
    with ast_acquisition_scope():
        first, second, third = (
            observe(_parse(backend, header, "c", ExportTable()), producer=backend.name)
            for _ in range(3)
        )
    assert first.fields.enums[0].underlying_type == "?"
    assert second.fields.enums[0].underlying_type != "?"
    assert third.fields is second.fields


def _catalog_headers() -> list[Path]:
    return sorted((_REPO / "catalog" / "cases").glob("*/v[12].h"))


@pytest.mark.slow
@pytest.mark.integration
@pytest.mark.skipif(not (_HAVE_CASTXML or _HAVE_CLANG), reason="needs castxml or clang")
# The sweep re-parses every catalog header 30 times; the macOS and Windows
# integration jobs run unsharded and it pushed macOS past its 55-minute
# budget. The binding rules are platform-independent Python, and the
# synthetic corpus above still runs on every OS's own toolchain.
@pytest.mark.skipif(
    sys.platform != "linux", reason="full-catalog sweep runs on the sharded Linux lane"
)
@pytest.mark.parametrize(
    "header", _catalog_headers(), ids=lambda p: f"{p.parent.name}/{p.name}"
)
def test_catalog_headers_bind_equivalently(
    header: Path, tmp_path: Path, isolated_cache: None
) -> None:
    # A header a backend cannot parse on this host (e.g. a C++ standard
    # library header clang cannot find on Windows) has no export-bound parse
    # to compare against; equivalence is checked on every backend that parses.
    compared = []
    for backend in _backends():
        try:
            _parse(backend, header, None, ExportTable())
        except SnapshotError as exc:
            # Only a host that cannot compile the C++ standard library is a
            # limitation (clang finding none, or failing inside MinGW's);
            # any other parse failure is a regression this test must report.
            if not (
                _missing_system_include(backend, header, exc)
                or _host_cannot_parse_its_standard_headers(backend, header, tmp_path)
            ):
                raise
            continue
        _assert_equivalent(backend, header, None)
        compared.append(backend.name)
    if not compared:
        pytest.skip(f"no backend parses {header.parent.name}/{header.name} here")


@pytest.mark.parametrize(
    ("backend", "missing", "skips"),
    [
        ("clang", "vector", True),
        ("clang", "type_traits", True),
        ("clang", "v1_internal.h", False),
        ("clang", "detail/impl", False),
        ("clang", "config", False),
        ("clang", "memroy", False),
        ("clang", "/abs/vector", False),
        ("castxml", "vector", False),
    ],
)
def test_only_clang_missing_a_standard_header_is_a_host_limit(
    tmp_path: Path, backend: str, missing: str, skips: bool
) -> None:
    from types import SimpleNamespace

    header = tmp_path / "v1.h"
    error = SnapshotError(f"x.h:1:10: fatal error: '{missing}' file not found")
    got = _missing_system_include(
        SimpleNamespace(name=backend),  # type: ignore[arg-type]
        header,
        error,
    )
    assert got is skips


def test_a_standard_header_name_the_case_ships_is_not_a_host_limit(
    tmp_path: Path,
) -> None:
    from types import SimpleNamespace

    (tmp_path / "vector").write_text("")
    error = SnapshotError("fatal error: 'vector' file not found")
    clang = SimpleNamespace(name="clang")
    assert not _missing_system_include(clang, tmp_path / "v1.h", error)  # type: ignore[arg-type]


@pytest.mark.parametrize(
    "stderr",
    [
        "x.h:1:2: error: #error project_configuration_missing\n"
        "x.h:2:10: fatal error: 'vector' file not found",
        "x.h:3:1: error: unknown type name 'foo'\n"
        "x.h:2:10: fatal error: 'vector' file not found",
    ],
)
def test_a_mixed_failure_is_not_a_host_limit(tmp_path: Path, stderr: str) -> None:
    from types import SimpleNamespace

    clang = SimpleNamespace(name="clang")
    error = SnapshotError(stderr)
    assert not _missing_system_include(clang, tmp_path / "v1.h", error)  # type: ignore[arg-type]


class _ProbeBackend:
    """A backend whose parse fails for the headers named in *failing*."""

    name = "clang"

    def __init__(self, failing: bool) -> None:
        self.failing = failing
        self.parsed: list[str] = []

    def parse(self, request: HeaderParseRequest) -> object:
        text = request.headers[0].read_text(encoding="utf-8")
        self.parsed.append(text)
        if self.failing:
            raise SnapshotError("c++config.h: error: use of undeclared identifier")
        return object()


@pytest.mark.parametrize(
    ("includes", "ships", "host_fails", "probed", "skips"),
    [
        # The standard headers alone fail: the host cannot judge the case.
        (["memory"], [], True, "#include <memory>\n", True),
        (
            ["vector", "memory"],
            [],
            True,
            "#include <memory>\n#include <vector>\n",
            True,
        ),
        # They parse alone: the case's own failure is real.
        (["memory"], [], False, "#include <memory>\n", False),
        # No standard header, or one the case ships itself: nothing to blame.
        (["v1_internal.h"], [], True, None, False),
        (["vector"], ["vector"], True, None, False),
        ([], [], True, None, False),
    ],
)
def test_a_host_limit_is_the_standard_headers_failing_alone(
    tmp_path: Path,
    includes: list[str],
    ships: list[str],
    host_fails: bool,
    probed: str | None,
    skips: bool,
) -> None:
    case = tmp_path / "case"
    case.mkdir()
    for name in ships:
        (case / name).write_text("")
    header = case / "v1.h"
    header.write_text(
        "".join(f"#include <{name}>\n" for name in includes) + "struct S { int a; };\n"
    )
    scratch = tmp_path / "scratch"
    scratch.mkdir()
    backend = _ProbeBackend(host_fails)
    got = _host_cannot_parse_its_standard_headers(backend, header, scratch)  # type: ignore[arg-type]
    assert got is skips
    assert backend.parsed == ([] if probed is None else [probed])
