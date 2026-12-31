"""Differential pin for the compile-invocation model (parent plan P1; L4/L2 plan Phase 3).

The compile-command argv that L4 replay and the L5 AST passes run is built
from a ``CompileUnit`` by ``clang_command``. Phase 3 moves that construction
onto one parsed invocation model. The model must not change behaviour, so this
module renders the clang AST-dump and macro argv (and the replay directory) for
every unit of a representative compile database, and compares the result with
a golden file recorded **before** the refactor.

The corpus goes through the production adapter (``CompileDbAdapter``), so the
``CompileUnit`` fields are the ones a real ``dump --sources`` run produces, not
hand-built fixtures. It covers GNU and clang drivers, clang-cl, ``-I``,
``-isystem``, ``-iquote``, ``-idirafter``, ``-D``/``-U``, ``-include``,
``-std`` (including a conflicting pair), ``-x`` language forcing, a response
file, a relative directory with an ``env -C`` prefix, a cleared environment,
``--sysroot``/``--target``/``-isysroot``, a code-loading option, and the
SYCL host-only rules (accepted under Intel, a clean error under stock clang).

To regenerate after a deliberate, reviewed change: run
``regenerate_golden()`` from this module and review the diff.
"""

from __future__ import annotations

import json
import sys
from pathlib import Path, PureWindowsPath
from typing import Any

import pytest

from abicheck.buildsource.adapters.compile_db import CompileDbAdapter
from abicheck.buildsource.build_evidence import CompileUnit
from abicheck.buildsource.source_extractors.base import SourceExtractionError
from abicheck.buildsource.source_extractors.castxml import build_castxml_command
from abicheck.buildsource.source_extractors.clang_command import (
    build_clang_command,
    build_clang_macro_command,
    compile_unit_invocation,
)
from abicheck.buildsource.source_extractors.clang_public_roots import (
    _compile_unit_include_roots,
)
from abicheck.buildsource.source_extractors.compile_invocation import (
    parse_compile_invocation,
    replayed_tokens_for,
)

_DATA = Path(__file__).parent / "data" / "compile_invocation"
_CORPUS = _DATA / "compile_commands.json"
_GOLDEN = _DATA / "clang_argv_golden.json"

#: The three AST-dump drivers a unit is replayed under: the default ``clang``,
#: an explicit ``clang++``, and ``icpx`` (Intel's SYCL driver, which exercises
#: the host-only append). All reach ``clang_command`` with the same
#: ``compiler_binary=None``, so only the driver token differs.
_CLANG_BINS = ("clang", "clang++", "icpx")


#: The argv goldens were recorded on a POSIX host from a corpus of POSIX-rooted
#: paths, and pin every rendered byte. Windows resolves each entry's ``file``
#: onto the current drive (``/work/x.c`` -> ``D:\\work\\x.c``) and renders paths
#: with its own separator, so no row can match there; the operand and routing
#: rules they guard are platform-independent and their oracle tests below run
#: on every lane through :func:`corpus_spelling`. Same rule as
#: ``test_compile_db_operand_routing.py``.
POSIX_HOST_GOLDEN = pytest.mark.skipif(
    sys.platform == "win32",
    reason="argv golden recorded on a POSIX host pins POSIX absolute paths",
)


def corpus_spelling(path: str) -> str:
    """*path* as the POSIX corpus spells it: the drive Windows resolved a
    POSIX-rooted path onto is dropped and either separator is read as ``/``.
    The identity for a POSIX path, on every host."""
    win = PureWindowsPath(path)
    return win.as_posix().removeprefix(win.drive)


def _render_unit(cu: Any) -> dict[str, Any]:
    source, run_directory = compile_unit_invocation(cu)
    row: dict[str, Any] = {
        "source": str(source),
        "run_directory": str(run_directory),
        "castxml": build_castxml_command(cu, source, Path("out.xml")),
    }
    for clang_bin in _CLANG_BINS:
        try:
            row[f"ast[{clang_bin}]"] = build_clang_command(
                cu, source, clang_bin=clang_bin
            )
            row[f"macro[{clang_bin}]"] = build_clang_macro_command(
                cu, source, clang_bin=clang_bin
            )
        except SourceExtractionError as exc:
            row[f"error[{clang_bin}]"] = f"SourceExtractionError: {exc}"
    return row


def render_corpus() -> dict[str, dict[str, Any]]:
    """Render every compile unit of the corpus, keyed by its ``source`` spelling."""
    evidence = CompileDbAdapter(_CORPUS).collect()
    rows: dict[str, dict[str, Any]] = {}
    for cu in evidence.compile_units:
        rows[cu.source] = _render_unit(cu)
    return rows


def regenerate_golden() -> None:
    """Rewrite the golden file from the current code. Review the diff before committing."""
    _GOLDEN.write_text(
        json.dumps(render_corpus(), indent=2, sort_keys=True) + "\n",
        encoding="utf-8",
    )


def test_corpus_covers_every_unit_the_plan_names() -> None:
    rows = render_corpus()
    assert len(rows) == 16
    assert all("ast[clang]" in row or "error[clang]" in row for row in rows.values())


@POSIX_HOST_GOLDEN
def test_rendered_clang_argv_matches_pre_change_golden(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from abicheck.extract import dpcpp_jobs

    # The golden uses a single-pass stock Clang and a split oneAPI driver.
    monkeypatch.setattr(dpcpp_jobs, "host_and_device_are_available", lambda *_: False)
    golden = json.loads(_GOLDEN.read_text(encoding="utf-8"))
    assert render_corpus() == golden


# ---------------------------------------------------------------------------
# L2 header-AST argv (``extract.headers.ast_config._build_clang_header_command``)
#
# The L2 header backend has no ``CompileUnit``: its include, sysroot and
# pass-through inputs arrive as the header-level arguments below. These rows pin
# the argv those inputs produce, recorded before the header renderer moved onto
# the compile-invocation model. Every case must stay byte-identical.
# ---------------------------------------------------------------------------

_HEADER_GOLDEN = _DATA / "clang_header_argv_golden.json"
_HEADER_AGG = Path("<abicheck-aggregate>.h")

#: Each case is the keyword arguments of ``_build_clang_header_command`` (other
#: than the fixed driver, include list and aggregate path, which are passed
#: positionally). Chosen to cover the include-dedup rule, the ``-isystem``
#: ordering, sysroot/nostdinc, C vs C++ language selection, SYCL host/multi
#: context, and the clang-cl driver.
_HEADER_CASES: dict[str, dict[str, Any]] = {
    "plain-c": {
        "clang_bin": "clang",
        "cc_id": "gnu",
        "extra_includes": ["/src/include"],
    },
    "cxx20-forced": {
        "clang_bin": "clang++",
        "cc_id": "gnu",
        "extra_includes": ["/src/include"],
        "force_cpp": True,
        "force_cpp20": True,
    },
    "cxx-explicit-std": {
        "clang_bin": "clang++",
        "cc_id": "gnu",
        "gcc_options": "-std=c++17",
        "force_cpp": True,
        "force_cpp20": True,
    },
    "gcc-option-duplicates-include": {
        "clang_bin": "clang",
        "cc_id": "gnu",
        "extra_includes": ["/src/include"],
        "gcc_option_tokens": ("-I", "/src/include", "-DFOO=1"),
    },
    "gcc-option-joined-include-and-iquote": {
        "clang_bin": "clang",
        "cc_id": "gnu",
        "extra_includes": ["/src/include"],
        "gcc_option_tokens": ("-I/src/include", "-iquote", "/q", "-iquote/q2"),
    },
    "sysroot-nostdinc-system-includes": {
        "clang_bin": "clang",
        "cc_id": "gnu",
        "sysroot": "/sdk",
        "nostdinc": True,
        "system_includes": ("/usr/include",),
    },
    "system-includes-with-user-isystem": {
        "clang_bin": "clang",
        "cc_id": "gnu",
        "gcc_option_tokens": ("-isystem", "/usr/include"),
        "system_includes": ("/usr/include", "/opt/inc"),
    },
    "intel-sycl-host-context": {
        "clang_bin": "icpx",
        "cc_id": "gnu",
        "dpcpp_host_context": True,
    },
    "intel-sycl-multi-context": {
        "clang_bin": "icpx",
        "cc_id": "gnu",
        "dpcpp_multi_context": True,
    },
    "stock-clang-sycl-host-context": {
        "clang_bin": "clang++",
        "cc_id": "gnu",
        "dpcpp_host_context": True,
    },
    "clang-cl-msvc": {
        "clang_bin": "clang-cl",
        "cc_id": "msvc",
        "extra_includes": ["C:/inc"],
    },
}


def _render_header_case(kwargs: dict[str, Any]) -> list[str]:
    from abicheck.extract.headers.ast_config import _build_clang_header_command

    args = dict(kwargs)
    clang_bin = args.pop("clang_bin")
    cc_id = args.pop("cc_id")
    extra_includes = [Path(p) for p in args.pop("extra_includes", [])]
    if "sysroot" in args:
        args["sysroot"] = Path(args["sysroot"])
    return _build_clang_header_command(
        clang_bin, cc_id, extra_includes, _HEADER_AGG, **args
    )


def _posix_argv(argv: list[str]) -> list[str]:
    """*argv* with Windows path separators spelled POSIX-style.

    The renderer takes ``Path`` operands and emits ``str(path)``, which is
    ``\\src\\include`` on Windows. The golden records the POSIX spelling, so
    the comparison normalizes separators; no case carries a literal backslash,
    so the renderer's output is compared unchanged apart from that spelling.
    """
    return [token.replace("\\", "/") for token in argv]


def render_header_corpus() -> dict[str, list[str]]:
    """Render every L2 header-AST case, keyed by its case name."""
    return {
        name: _posix_argv(_render_header_case(kwargs))
        for name, kwargs in _HEADER_CASES.items()
    }


def regenerate_header_golden() -> None:
    """Rewrite the L2 header golden from the current code. Review the diff before committing."""
    _HEADER_GOLDEN.write_text(
        json.dumps(render_header_corpus(), indent=2, sort_keys=True) + "\n",
        encoding="utf-8",
    )


def test_header_argv_matches_pre_change_golden() -> None:
    golden = json.loads(_HEADER_GOLDEN.read_text(encoding="utf-8"))
    assert render_header_corpus() == golden


#: The clang AST-dump tail every header argv ends with (copied from the golden).
_HEADER_TAIL = [
    "-D__malloc__(...)=__malloc__",
    "-fsyntax-only",
    "-ferror-limit=0",
    "-Xclang",
    "-ast-dump=json",
    "<abicheck-aggregate>.h",
]
#: A C++ parse also declares what GCC's own C++ headers may call.
_CXX_HEADER_TAIL = ["-fsized-deallocation", *_HEADER_TAIL]


@pytest.mark.parametrize(
    ("kwargs", "expected"),
    [
        pytest.param(
            {"clang_bin": "clang", "cc_id": "gnu", "gcc_options": "-std=c11"},
            ["clang", "-std=c11", "-x", "c", *_HEADER_TAIL],
            id="c-mode-explicit-std-keeps-caller-standard",
        ),
        # A C build's own -std (compile database) under the default clang++
        # driver: without an explicit -x c the .h aggregate read as c++-header
        # and clang rejected "-std=gnu11 not allowed with 'C++'".
        pytest.param(
            {"clang_bin": "clang++", "cc_id": "gnu", "gcc_options": "-std=gnu11"},
            ["clang++", "-std=gnu11", "-x", "c", *_HEADER_TAIL],
            id="cxx-driver-c-build-std-still-selects-c",
        ),
        pytest.param(
            {
                "clang_bin": "clang",
                "cc_id": "gnu",
                "force_cpp": True,
                "gcc_options": "-std=c++17",
            },
            ["clang", "-std=c++17", "-x", "c++", *_CXX_HEADER_TAIL],
            id="c-driver-cxx-build-std-still-selects-cxx",
        ),
        # A language the build forwards itself, with its own -std, is kept:
        # an appended -x would override it.
        pytest.param(
            {
                "clang_bin": "clang++",
                "cc_id": "gnu",
                "force_cpp": True,
                "gcc_options": "-std=c++17 -x objective-c++",
            },
            ["clang++", "-std=c++17", "-x", "objective-c++", *_CXX_HEADER_TAIL],
            id="forwarded-language-kept-with-explicit-std",
        ),
        pytest.param(
            {
                "clang_bin": "clang++",
                "cc_id": "gnu",
                "force_cpp": True,
                "gcc_options": "-std=c++17 -x objective-c++ -x none",
            },
            [
                "clang++",
                "-std=c++17",
                "-x",
                "objective-c++",
                "-x",
                "none",
                "-x",
                "c++",
                *_CXX_HEADER_TAIL,
            ],
            id="forwarded-x-none-resets-the-selection",
        ),
        pytest.param(
            {"clang_bin": "clang++", "cc_id": "gnu", "force_cpp": True},
            ["clang++", "-x", "c++", *_CXX_HEADER_TAIL],
            id="cxx-forced-without-cpp20-leaves-default-dialect",
        ),
        pytest.param(
            {
                "clang_bin": "icpx",
                "cc_id": "gnu",
                "gcc_option_tokens": ("-fsycl", "-fsycl-host-only"),
                "dpcpp_host_context": True,
            },
            [
                "icpx",
                "-fsycl",
                "-fsycl-host-only",
                "-x",
                "c",
                "-std=gnu11",
                *_HEADER_TAIL,
            ],
            id="sycl-host-context-does-not-duplicate-pinned-flags",
        ),
        pytest.param(
            {
                "clang_bin": "icpx",
                "cc_id": "gnu",
                "gcc_option_tokens": ("-fsycl",),
            },
            [
                "icpx",
                "-fsycl",
                "-fsycl-host-only",
                "-x",
                "c",
                "-std=gnu11",
                *_HEADER_TAIL,
            ],
            id="intel-fsycl-from-argv-appends-host-only",
        ),
    ],
)
def test_header_argv_branches_match_hand_written_expectation(
    kwargs: dict[str, Any], expected: list[str]
) -> None:
    assert _posix_argv(_render_header_case(kwargs)) == expected


# ---------------------------------------------------------------------------
# MSVC/clang-cl include-search operands (typed ``replayed_include_dirs``)
#
# ``/I``, ``-I`` and ``/external:I`` in CL-mode context are read from the raw
# argv into the typed probe field, in both spellings. The rendered replay argv
# is unchanged by this field: a ``-I`` or ``/external:I`` operand reaches the
# public-root probe only.
# ---------------------------------------------------------------------------


def _single_unit(tmp_path: Path, command: str) -> CompileUnit:
    """The one compile unit a one-entry ``compile_commands.json`` records."""
    db = tmp_path / "compile_commands.json"
    db.write_text(
        json.dumps(
            [{"directory": str(tmp_path), "command": command, "file": "src.cpp"}]
        ),
        encoding="utf-8",
    )
    (cu,) = CompileDbAdapter(db).collect().compile_units
    return cu


_MSVC_SPELLINGS = [
    pytest.param(["/I", "inc"], ("inc",), id="slash-I-separate"),
    pytest.param(["/Iinc"], ("inc",), id="slash-I-joined"),
    pytest.param(["-I", "inc"], ("inc",), id="dash-I-separate"),
    pytest.param(["-Iinc"], ("inc",), id="dash-I-joined"),
    pytest.param(["/external:I", "ext"], ("ext",), id="external-I-separate"),
    pytest.param(["/external:Iext"], ("ext",), id="external-I-joined"),
]


@pytest.mark.parametrize("driver", ["cl", "clang-cl"])
@pytest.mark.parametrize(("spelling", "expected"), _MSVC_SPELLINGS)
def test_msvc_include_operand_reaches_typed_probe_field(
    tmp_path: Path, driver: str, spelling: list[str], expected: tuple[str, ...]
) -> None:
    cu = _single_unit(tmp_path, " ".join([driver, "/c", *spelling, "src.cpp"]))
    assert parse_compile_invocation(cu).replayed_include_dirs == expected


@pytest.mark.parametrize(
    ("command", "expected"),
    [
        # GNU spelling in a GNU driver is structured, never replayed as a probe operand.
        pytest.param("g++ -c -I inc src.cpp", (), id="gnu-I-is-structured"),
        pytest.param(
            "g++ -c -iquote q src.cpp", ("q",), id="gnu-iquote-still-replayed"
        ),
        # The MSVC spelling is not an include-search option outside CL mode.
        pytest.param(
            "g++ -c /external:I ext src.cpp", (), id="gnu-mode-ignores-external-I"
        ),
        # ``/imsvc`` is a system bucket, deliberately outside this change.
        pytest.param("clang-cl /c /imsvc sys src.cpp", (), id="imsvc-not-probed"),
    ],
)
def test_include_operand_probe_rules_are_scoped_to_their_dialect(
    tmp_path: Path, command: str, expected: tuple[str, ...]
) -> None:
    cu = _single_unit(tmp_path, command)
    assert parse_compile_invocation(cu).replayed_include_dirs == expected


def test_external_include_is_a_public_root_candidate(tmp_path: Path) -> None:
    cu = _single_unit(tmp_path, "clang-cl /c /external:I ext src.cpp")
    assert [raw for raw, _ in _compile_unit_include_roots(cu)] == ["ext"]


def test_external_include_is_carried_into_the_rendered_replay(tmp_path: Path) -> None:
    # Formerly pinned the opposite (``/external:I`` reached the probe only).
    # The replay driver is clang in ``--driver-mode=cl``, which accepts
    # ``/external:I`` itself, so the operand is carried verbatim with its
    # directory, as ``/I`` is. Without it the replay searched a different
    # directory set than the real compile (the system-include headers went
    # missing or resolved differently).
    cu = _single_unit(tmp_path, "clang-cl /c /external:I ext src.cpp")
    assert replayed_tokens_for(cu) == ["/external:I", "ext"]


@pytest.mark.parametrize("option", ["/I", "/external:I", "-external:I", "/EXTERNAL:i"])
@pytest.mark.parametrize(
    ("following", "expected"),
    [
        pytest.param("/FI cfg.h", ["/FI", "cfg.h"], id="forced-include"),
        pytest.param("/Ficfg.h", [], id="joined-forced-include-not-replayed"),
        pytest.param("/I inc", ["/I", "inc"], id="another-I"),
        pytest.param("/external:I ext", ["/external:I", "ext"], id="another-external"),
        pytest.param("-DX", [], id="dash-option"),
    ],
)
def test_a_separate_include_option_never_swallows_a_following_option(
    tmp_path: Path, option: str, following: str, expected: list[str]
) -> None:
    """A bare include-search option whose next token is another option has no
    operand: it is dropped alone, and the following option replays exactly as
    it would without it."""
    cu = _single_unit(tmp_path, f"clang-cl /c {option} {following} src.cpp")
    (tmp_path / "alone").mkdir()
    alone = _single_unit(tmp_path / "alone", f"clang-cl /c {following} src.cpp")
    assert replayed_tokens_for(cu) == replayed_tokens_for(alone) == expected


@pytest.mark.parametrize("option", ["/I", "/external:I"])
def test_a_posix_absolute_directory_is_still_an_include_operand(
    tmp_path: Path, option: str
) -> None:
    cu = _single_unit(tmp_path, f"clang-cl /c {option} /usr/include src.cpp")
    assert replayed_tokens_for(cu) == [option, "/usr/include"]
