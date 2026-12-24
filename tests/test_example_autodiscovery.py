# pylint: disable=too-many-branches,too-many-statements,too-many-locals,too-many-arguments,too-many-return-statements
"""Integration tests — auto-discovery of all example cases.

Replaces the hard-coded CASES list in test_abi_examples.py with directory
scanning so every new example added to examples/ is automatically tested
without touching this file.

Layout support:
  • v1/v2     — examples/caseXX/v1.c(pp)  + v2.c(pp)  [+ v1.h/.hpp]
  • old/new   — examples/caseXX/old/lib.c + new/lib.c  [+ lib.h/.hpp]
  • good/bad  — examples/caseXX/bad.c (v1) + good.c (v2)  [bad=before, good=fixed]
  • libfoo    — examples/caseXX/libfoo_v1.c + libfoo_v2.c

Expected verdicts are loaded from catalog/ground_truth.json (single source
of truth). Set a case to null in ground_truth.json to skip it entirely.

Cross-platform: cases declare supported platforms in ground_truth.json.
Build uses CMake when a CMakeLists.txt is present, falling back to direct
compilation otherwise.

Marked `@pytest.mark.integration` — requires a C/C++ compiler + castxml in PATH.
"""

from __future__ import annotations

import os
import platform
import re
import shutil
import subprocess
import sys
import warnings
from pathlib import Path

import pytest

try:
    import filelock as _filelock  # explicit dev dependency; used for xdist build locking
except ImportError:
    _filelock = None  # type: ignore[assignment]

# ---------------------------------------------------------------------------
# Paths
# ---------------------------------------------------------------------------
REPO_DIR = Path(__file__).resolve().parent.parent

# Phase 3 resolver (scripts/CLAUDE.md, docs/contribute/plans/examples-catalog-split.md).
if str(REPO_DIR / "scripts") not in sys.path:
    sys.path.insert(0, str(REPO_DIR / "scripts"))
import example_catalog  # noqa: E402

if str(Path(__file__).parent) not in sys.path:
    sys.path.insert(0, str(Path(__file__).parent))
import fixture_preconditions  # noqa: E402


# ---------------------------------------------------------------------------
# Platform helpers
# ---------------------------------------------------------------------------
def _current_platform() -> str:
    """Return the platform tag used in ground_truth.json."""
    if sys.platform.startswith("linux"):
        return "linux"
    if sys.platform == "darwin":
        return "macos"
    if sys.platform == "win32":
        return "windows"
    return sys.platform


CURRENT_PLATFORM = _current_platform()


def _current_architecture() -> str:
    """Return a normalized architecture tag for ground_truth.json."""
    machine = platform.machine().lower()
    if machine in {"amd64", "x86_64"}:
        return "x86_64"
    if machine in {"arm64", "aarch64"}:
        return "aarch64"
    return machine


CURRENT_ARCHITECTURE = _current_architecture()


def _shared_lib_suffix() -> str:
    """Return the shared library file extension for the current platform."""
    if sys.platform == "darwin":
        return ".dylib"
    if sys.platform == "win32":
        return ".dll"
    return ".so"


SHARED_LIB_SUFFIX = _shared_lib_suffix()

# ---------------------------------------------------------------------------
# Expected verdicts and known gaps — loaded from ground_truth.json.
# Single source of truth: add cases / known_gap fields there, not here.
# To skip a case, set its "expected" value to null in ground_truth.json.
# ---------------------------------------------------------------------------
_GT_PATH = example_catalog.GROUND_TRUTH_PATH
_gt_data = example_catalog.load_ground_truth()
EXPECTED: dict[str, str | None] = {
    k: v.get("expected") for k, v in _gt_data["verdicts"].items()
}
# platforms: case_name → list of supported platforms
PLATFORMS: dict[str, list[str]] = {
    k: v.get("platforms", ["linux", "macos", "windows"])
    for k, v in _gt_data["verdicts"].items()
}
# known_gap: case_name → xfail reason (sourced from ground_truth.json)
KNOWN_GAPS: dict[str, str] = {
    k: v["known_gap"] for k, v in _gt_data["verdicts"].items() if "known_gap" in v
}
# known_gap_toolchains: case_name → toolchain families the gap applies to.
# When set, the gap only xfails under those producers; on any other producer a
# verdict mismatch is a real FAIL (so e.g. case64's GCC-only gap does not mask a
# clang regression on the calling-convention break — the reason the clang lane
# exists). Absent ⇒ applies to all producers (back-compat).
KNOWN_GAP_TOOLCHAINS: dict[str, list[str]] = {
    k: list(v["known_gap_toolchains"])
    for k, v in _gt_data["verdicts"].items()
    if v.get("known_gap_toolchains")
}
# not_applicable_toolchains: case_name → (families, verdict). Under those
# producers the case's transition does not exist at all (case180: Clang never
# emits STB_GNU_UNIQUE), so the pair is judged by the verdict it actually
# warrants -- applicability, not a detection gap (see validate_examples.py's
# _not_applicable_on).
NOT_APPLICABLE: dict[str, tuple[list[str], str]] = {
    k: (
        list(v["not_applicable_toolchains"]),
        v.get("not_applicable_expected", "NO_CHANGE"),
    )
    for k, v in _gt_data["verdicts"].items()
    if v.get("not_applicable_toolchains")
}
# known_gap_platforms: case_name → platform tags where the gap applies.
# When set, the gap only xfails on those platforms. Absent ⇒ all platforms.
KNOWN_GAP_PLATFORMS: dict[str, list[str]] = {
    k: list(v["known_gap_platforms"])
    for k, v in _gt_data["verdicts"].items()
    if v.get("known_gap_platforms")
}
# known_gap_observed: case_name → the specific wrong verdict(s) the gap
# documents. When set, only THAT verdict xfails; any other mismatch (e.g. a
# false positive in the opposite direction from what was actually observed)
# is a real FAIL instead of being silently swept into the same known gap
# (Codex review). Absent ⇒ any mismatch xfails (back-compat).
KNOWN_GAP_OBSERVED: dict[str, list[str]] = {
    k: list(v["known_gap_observed"])
    for k, v in _gt_data["verdicts"].items()
    if v.get("known_gap_observed")
}
# source_smoke: case_name → consumer compile/link proof declared in ground_truth.
# These cases intentionally need validate_examples.py because plain dump+compare
# cannot observe downstream source-only compile/link failures.
SOURCE_SMOKE_CASES: frozenset[str] = frozenset(
    k for k, v in _gt_data["verdicts"].items() if v.get("source_smoke")
)
# architectures: case_name → machine tags where the fixture can run.
ARCHITECTURES: dict[str, list[str]] = {
    k: list(v["architectures"])
    for k, v in _gt_data["verdicts"].items()
    if v.get("architectures")
}
# requires_feature: case_name → compiler feature that must be available, else
# the case is skipped (the fixture cannot even compile on toolchains lacking
# it — e.g. C23 _BitInt needs GCC 14+, so GCC 13 on ubuntu-latest skips it).
REQUIRES_FEATURE: dict[str, str] = {
    k: v["requires_feature"]
    for k, v in _gt_data["verdicts"].items()
    if "requires_feature" in v
}
# scope_public_headers: case_name → bool. When true the case is compared with
# ADR-024 public-surface scoping enabled (demonstrates that backward-compatible
# changes to non-public API/ABI produce no findings).
SCOPE_PUBLIC_HEADERS: dict[str, bool] = {
    k: bool(v.get("scope_public_headers", False))
    for k, v in _gt_data["verdicts"].items()
}
# pattern_analysis: case_name → bool. When true the case is compared with
# ADR-027 pattern-aware verdicts enabled (opt-in analysis mode); the case's
# expected verdict depends on an idiom/anti-pattern finding.
PATTERN_VERDICTS: dict[str, bool] = {
    k: bool(v.get("pattern_analysis", False)) for k, v in _gt_data["verdicts"].items()
}
# build_info: cases that ship per-side compile_commands.json and assert an L3
# build-evidence finding (a runtime-model flip). This pipeline validates via the
# Python compare() API, which does NOT run the build-evidence diff — only the CLI
# path does — so these are validated by tests/validate_examples.py and skipped
# here rather than producing a spurious "no change" verdict.
BUILD_INFO_CASES: set[str] = {
    k for k, v in _gt_data["verdicts"].items() if v.get("build_info")
}


# ---------------------------------------------------------------------------
# Layout detection helpers
# ---------------------------------------------------------------------------
def _hdr(base_dir: Path, stem: str) -> Path | None:
    """Find a header file (.h or .hpp) with the given stem in *base_dir*."""
    for ext in (".h", ".hpp"):
        h = base_dir / f"{stem}{ext}"
        if h.exists():
            return h
    return None


def _find_v1v2_layout(
    case_dir: Path,
) -> tuple[Path, Path, Path | None, Path | None] | None:
    """Try v1/v2 layout: case_dir/v1.c(pp) + v2.c(pp)."""
    for ext in (".c", ".cpp"):
        v1 = case_dir / f"v1{ext}"
        if v1.exists():
            v2 = case_dir / f"v2{ext}"
            if not v2.exists():
                if case_dir.name == "case04_no_change":
                    v2 = v1  # intentional: identical sources → NO_CHANGE
                else:
                    pytest.fail(f"{case_dir.name}: v2 source missing — broken fixture")
            return v1, v2, _hdr(case_dir, "v1"), _hdr(case_dir, "v2")
    return None


def _find_old_new_layout(
    case_dir: Path,
) -> tuple[Path, Path, Path | None, Path | None] | None:
    """Try old/new layout: case_dir/old/lib.c(pp) + new/lib.c(pp)."""
    old_dir, new_dir = case_dir / "old", case_dir / "new"
    if not (old_dir.is_dir() and new_dir.is_dir()):
        return None
    for ext in (".c", ".cpp"):
        v1 = old_dir / f"lib{ext}"
        if v1.exists():
            v2 = new_dir / f"lib{ext}"
            if not v2.exists():
                pytest.fail(f"{case_dir.name}: new/lib{ext} missing — broken fixture")
            return v1, v2, _hdr(old_dir, "lib"), _hdr(new_dir, "lib")
    return None


def _find_good_bad_layout(
    case_dir: Path,
) -> tuple[Path, Path, Path | None, Path | None] | None:
    """Try good/bad layout: case_dir/bad.c(pp) (v1) + good.c(pp) (v2).

    Convention: bad=v1 (before, problematic state), good=v2 (after, fixed state).
    Comparing bad->good reveals symbol removals = BREAKING for callers.
    """
    for ext in (".c", ".cpp"):
        bad = case_dir / f"bad{ext}"
        if bad.exists():
            good = case_dir / f"good{ext}"
            if not good.exists():
                pytest.fail(f"{case_dir.name}: good{ext} missing — broken fixture")
            return bad, good, _hdr(case_dir, "bad"), _hdr(case_dir, "good")
    return None


def _find_libfoo_layout(
    case_dir: Path,
) -> tuple[Path, Path, Path | None, Path | None] | None:
    """Try libfoo_v1/v2 layout: case_dir/libfoo_v1.c(pp) + libfoo_v2.c(pp)."""
    for ext in (".c", ".cpp"):
        v1 = case_dir / f"libfoo_v1{ext}"
        if v1.exists():
            v2 = case_dir / f"libfoo_v2{ext}"
            if not v2.exists():
                pytest.fail(f"{case_dir.name}: libfoo_v2{ext} missing — broken fixture")
            return v1, v2, _hdr(case_dir, "foo_v1"), _hdr(case_dir, "foo_v2")
    return None


def _find_sources(
    case_dir: Path,
) -> tuple[Path, Path, Path | None, Path | None]:
    """Return (v1_src, v2_src, v1_hdr, v2_hdr).

    Raises pytest.skip() if no recognised layout is found or if a required
    v2 source is missing (only case04_no_change legitimately has no v2).
    """
    for finder in (
        _find_v1v2_layout,
        _find_old_new_layout,
        _find_good_bad_layout,
        _find_libfoo_layout,
    ):
        result = finder(case_dir)
        if result is not None:
            return result

    pytest.skip(f"{case_dir.name}: no recognised source layout")


def _env_compiler(var: str) -> str | None:
    """Return the compiler named by env var *var* (CC/CXX) if it is on PATH.

    Lets the Clang examples-validation lane steer this harness via ``CC``/``CXX``
    without changing the platform-native fallback order for default runs.
    """
    cc = os.environ.get(var)
    if cc and shutil.which(cc):
        return cc
    return None


def _find_compiler() -> str | None:
    """Find a C compiler available on this platform."""
    env = _env_compiler("CC")
    if env:
        return env
    if sys.platform == "win32":
        # Prefer cl.exe on Windows, fall back to gcc (MinGW)
        for cc in ("cl", "gcc", "clang"):
            if shutil.which(cc):
                return cc
    elif sys.platform == "darwin":
        for cc in ("clang", "gcc"):
            if shutil.which(cc):
                return cc
    else:
        for cc in ("gcc", "clang"):
            if shutil.which(cc):
                return cc
    return None


def _find_cxx_compiler() -> str | None:
    """Find a C++ compiler available on this platform."""
    env = _env_compiler("CXX")
    if env:
        return env
    if sys.platform == "win32":
        for cxx in ("cl", "g++", "clang++"):
            if shutil.which(cxx):
                return cxx
    elif sys.platform == "darwin":
        for cxx in ("clang++", "g++"):
            if shutil.which(cxx):
                return cxx
    else:
        for cxx in ("g++", "clang++"):
            if shutil.which(cxx):
                return cxx
    return None


def _subprocess_failure_detail(
    r: subprocess.CompletedProcess[str], limit: int = 800
) -> str:
    """Diagnostic text for a failed ``subprocess.CompletedProcess``.

    MSVC (``cl.exe``) and MSBuild (the generator ``cmake --build`` drives on
    Windows) write compiler/linker errors to *stdout*, not stderr — unlike
    gcc/clang. A diagnostic built from ``r.stderr`` alone is silently empty
    for every MSVC/MSBuild failure: a real CI escape had five Windows
    `cmake --build` failures each report "cmake build failed for caseXXX:"
    with nothing after the colon, hiding the actual error. Concatenates both
    streams — stdout first, since that's where the real error usually is on
    Windows — each reduced to at most *limit* characters by
    :func:`_condense_stream`.
    """
    parts = [_condense_stream(s, limit) for s in (r.stdout, r.stderr) if s]
    return "\n".join(parts) if parts else "(no output captured)"


_DIAGNOSTIC_LINE = re.compile(
    r"\berror\b|\bfatal\b|: error [A-Z]+\d+|error MSB\d+|\bLNK\d{4}\b",
    re.IGNORECASE,
)


def _condense_stream(text: str, limit: int) -> str:
    """Return *text* if it fits in *limit*, else its diagnostic lines and tail.

    Build logs put the cause at the end (MSBuild prints its banner,
    "Checking Build System" and per-file progress first, then
    ``error C…``/``LNK…``/``error MSB…`` lines). Keeping the head, as an
    earlier version did, cut a Windows ``cmake --build`` failure off right
    after "Creating library …" and hid the error. Lines matching
    :data:`_DIAGNOSTIC_LINE` come first (each clipped to *limit*), then the
    remaining budget is filled from the end of the stream.
    """
    if len(text) <= limit:
        return text
    marker = f"[... {len(text)} chars, showing error lines and tail ...]"
    diag: list[str] = []
    used = 0
    for line in text.splitlines():
        if _DIAGNOSTIC_LINE.search(line):
            line = line.strip()[:limit]
            if used + len(line) + 1 > limit:
                break
            diag.append(line)
            used += len(line) + 1
    budget = max(limit - used, 0)
    tail = text[-budget:] if budget else ""
    return "\n".join([marker, *diag, tail]).rstrip()


def _compile_shared(src: Path, out: Path) -> None:
    """Compile *src* into a shared library at *out*.

    Cross-platform: uses the appropriate compiler and flags for the current OS.
    Raises ``pytest.fail`` (not skip) on compiler errors so that broken
    fixtures are surfaced immediately rather than silently green-skipped.
    Skip is only appropriate when the *tool* (compiler) is absent.
    """
    is_cpp = src.suffix in (".cpp",)

    if is_cpp:
        compiler = _find_cxx_compiler()
    else:
        compiler = _find_compiler()

    if not compiler:
        lang = "C++" if is_cpp else "C"
        pytest.skip(f"No {lang} compiler found in PATH")

    if compiler == "cl":
        # MSVC
        args = [compiler, "/LD", "/Zi", "/Fe:" + str(out), str(src)]
    elif sys.platform == "darwin":
        args = [
            compiler,
            "-dynamiclib",
            "-g",
            "-Og",
            "-fvisibility=default",
            "-install_name",
            "@rpath/lib.dylib",
            "-o",
            str(out),
            str(src),
        ]
    else:
        args = [
            compiler,
            "-shared",
            "-fPIC",
            "-g",
            "-Og",
            "-fvisibility=default",
            "-o",
            str(out),
            str(src),
        ]

    r = subprocess.run(args, capture_output=True, text=True)
    if r.returncode != 0:
        pytest.fail(
            f"Compile failed for {src.name} (exit {r.returncode}):\n"
            f"{_subprocess_failure_detail(r)}"
        )


def _build_with_cmake(
    case_dir: Path,
    build_dir: Path,
    *,
    already_configured: bool = False,
) -> tuple[Path, Path]:
    """Build a case using CMake. Returns (v1_lib, v2_lib) paths.

    When *already_configured* is True the expensive ``cmake -S … -B …``
    configure step is skipped — the caller guarantees that the build tree
    has already been configured (e.g. via the session-scoped
    ``shared_cmake_build_dir`` fixture).
    """
    cmake = shutil.which("cmake")
    if not cmake:
        pytest.skip("cmake not found in PATH")

    case_name = case_dir.name
    case_out = build_dir / case_name

    # Configure — only when no pre-configured build tree is provided.
    # The CMake project root is catalog/ (catalog/CMakeLists.txt globs
    # cases/case*), not case_dir.parent (catalog/cases/) -- Phase 4 of the
    # examples/catalog split added that extra cases/ nesting level between
    # the project root and each case directory.
    if not already_configured:
        r = subprocess.run(
            [
                cmake,
                "-S",
                str(example_catalog.CATALOG_DIR),
                "-B",
                str(build_dir),
                "-DCMAKE_BUILD_TYPE=Debug",
            ],
            capture_output=True,
            text=True,
            # Per-test fallback only (shared configure failed); bounded so a
            # run where every case falls back cannot exhaust the job budget.
            timeout=180,
        )
        if r.returncode != 0:
            pytest.fail(
                f"cmake configure failed for {case_name}:\n"
                f"{_subprocess_failure_detail(r, limit=600)}"
            )

    # Build only this case's targets (--config for multi-config generators).
    # Under pytest-xdist, serialize cmake --build calls on the shared build
    # tree to avoid concurrent writes to shared CMake internal state (e.g.
    # .ninja_log, CMakeCache reads) which can be flaky on Windows/NTFS.
    v1_target = f"{case_name}_v1"
    v2_target = f"{case_name}_v2"
    build_cmd = [
        cmake,
        "--build",
        str(build_dir),
        "--target",
        v1_target,
        v2_target,
        "--config",
        "Debug",
    ]

    is_xdist = os.environ.get("PYTEST_XDIST_WORKER") is not None
    if is_xdist and already_configured and _filelock is not None:
        lock_path = build_dir.parent / "cmake_build.lock"
        with _filelock.FileLock(str(lock_path), timeout=300):
            r = subprocess.run(
                build_cmd,
                capture_output=True,
                text=True,
                timeout=120,
            )
    else:
        r = subprocess.run(
            build_cmd,
            capture_output=True,
            text=True,
            timeout=120,
        )
    if r.returncode != 0:
        pytest.fail(
            f"cmake build failed for {case_name}:\n"
            f"{_subprocess_failure_detail(r, limit=600)}"
        )

    # Find the built libraries
    v1_lib = _find_built_lib(case_out, "v1")
    v2_lib = _find_built_lib(case_out, "v2")

    if not v1_lib or not v2_lib:
        pytest.fail(
            f"{case_name}: CMake build did not produce libv1/libv2 in {case_out}\n"
            f"Contents: {list(case_out.iterdir()) if case_out.exists() else 'dir missing'}"
        )

    return v1_lib, v2_lib


def _find_built_lib(directory: Path, name: str) -> Path | None:
    """Find a shared library named *name* in *directory* (any platform extension).

    Also checks common multi-config generator subdirectories (Debug/, Release/)
    in case the per-config output directory overrides were not applied.
    """
    if not directory.exists():
        return None
    # Directories to search: the directory itself, then config subdirs
    search_dirs = [directory]
    for cfg in ("Debug", "Release", "RelWithDebInfo", "MinSizeRel"):
        sub = directory / cfg
        if sub.is_dir():
            search_dirs.append(sub)
    for search_dir in search_dirs:
        for prefix in ("lib", ""):
            for suffix in (".so", ".dylib", ".dll"):
                lib = search_dir / f"{prefix}{name}{suffix}"
                if lib.exists():
                    return lib
    return None


# ---------------------------------------------------------------------------
# _subprocess_failure_detail: no compiler/cmake needed, runs in the fast lane
# ---------------------------------------------------------------------------
def _completed(
    stdout: str = "", stderr: str = "", returncode: int = 1
) -> subprocess.CompletedProcess[str]:
    return subprocess.CompletedProcess(
        args=["dummy"], returncode=returncode, stdout=stdout, stderr=stderr
    )


def test_subprocess_failure_detail_surfaces_stdout_only_output() -> None:
    """The exact shape MSVC/MSBuild produce: the real error is on stdout,
    stderr is empty. A stderr-only diagnostic (the pre-fix behaviour) would
    render this as the empty string -- reproducing the real CI escape where
    five Windows `cmake --build` failures each showed "cmake build failed
    for caseXXX:" with nothing after the colon."""
    r = _completed(stdout="error C2039: 'foo': is not a member of 'Bar'")
    detail = _subprocess_failure_detail(r)
    assert "error C2039" in detail


def test_subprocess_failure_detail_surfaces_stderr_only_output() -> None:
    """Negative control: a gcc/clang-shaped failure (stderr only, stdout
    empty) must not regress -- the fix adds stdout, it doesn't drop stderr."""
    r = _completed(stderr="fatal error: 'foo.h' file not found")
    detail = _subprocess_failure_detail(r)
    assert "fatal error" in detail


def test_subprocess_failure_detail_includes_both_streams() -> None:
    """A tool that writes to both streams (e.g. a warning on stderr plus the
    real error on stdout) must not have either one silently dropped."""
    r = _completed(stdout="stdout error text", stderr="stderr warning text")
    detail = _subprocess_failure_detail(r)
    assert "stdout error text" in detail
    assert "stderr warning text" in detail


def test_subprocess_failure_detail_no_output_is_explicit() -> None:
    """Both streams empty (e.g. a killed process) must say so explicitly,
    not silently render as an empty string indistinguishable from a bug in
    the diagnostic itself."""
    assert _subprocess_failure_detail(_completed()) == "(no output captured)"


def test_subprocess_failure_detail_bounds_each_stream_independently() -> None:
    r = _completed(stdout="A" * 2000, stderr="B" * 2000)
    detail = _subprocess_failure_detail(r, limit=100)
    a_part, b_part = detail.split("\n[...")
    assert a_part.count("A") == 100 and "B" not in a_part
    assert b_part.count("B") == 100 and "A" not in b_part


def test_subprocess_failure_detail_short_output_is_verbatim() -> None:
    r = _completed(stdout="line one\nline two")
    assert _subprocess_failure_detail(r, limit=600) == "line one\nline two"


_MSBUILD_PREAMBLE = (
    "MSBuild version 18.11.1 for .NET Framework\n\n"
    "  1>Checking Build System\n"
    "  Building Custom Rule D:/a/catalog/cases/caseX/CMakeLists.txt\n"
    "  v1.c\n  Auto build dll exports\n"
    "     Creating library C:/"
    + "x" * 400
    + "/v1.lib and object v1.exp\n"
    + "  progress line\n" * 40
)


@pytest.mark.parametrize(
    "error_line",
    [
        "v2.c(12): error C2065: 'x': undeclared identifier",
        "LINK : fatal error LNK1104: cannot open file 'v2.dll'",
        "C:/vs/Microsoft.CppCommon.targets(254,5): error MSB8066: Custom build exited with code 1.",
        "v1.c:3:10: fatal error: v1.h: No such file or directory",
    ],
)
def test_subprocess_failure_detail_keeps_late_error_line(error_line: str) -> None:
    """The real CI shape: a long MSBuild preamble, then the error near the
    end. A head-truncated diagnostic ended at "Creating library ..." and
    dropped the error; the condensed one must keep the error line whole."""
    stdout = _MSBUILD_PREAMBLE + error_line + "\n" + "  trailing summary\n" * 3
    detail = _subprocess_failure_detail(_completed(stdout=stdout), limit=600)
    assert error_line in detail
    assert len(detail) <= 600 + 100  # limit plus the truncation marker


# ---------------------------------------------------------------------------
# Auto-discovery: build test parameter list
# ---------------------------------------------------------------------------
def _collect_cases() -> list[tuple[str, str | None]]:
    # ground_truth.json["verdicts"] (via example_catalog.iter_case_dirs), not a
    # directory scan -- a case's identity is the ground-truth entry, and this
    # survives Phase 4's planned catalog/{rules,patterns,...} directory split
    # without this file needing to change (docs/contribute/plans/
    # examples-catalog-split.md).
    cases = []
    for case_id, case_dir in sorted(example_catalog.iter_case_dirs()):
        if not case_dir.is_dir():
            continue
        expected = EXPECTED.get(case_id, "UNKNOWN")
        cases.append((case_id, expected))
    return cases


_ALL_CASES = _collect_cases()


# ---------------------------------------------------------------------------
# Parametrized integration test
# ---------------------------------------------------------------------------
def _header_list(hdr: Path | None) -> list[Path]:
    """Return a single-element list if *hdr* exists, else an empty list."""
    return [hdr] if hdr and hdr.exists() else []


def _build_via_cmake(
    case_dir: Path,
    tmp_path: Path,
    shared_cmake_build_dir: Path | None,
) -> tuple[Path, Path] | None:
    """Try to build with CMake. Returns (v1_lib, v2_lib) or None."""
    has_cmake_file = (case_dir / "CMakeLists.txt").exists()
    has_cmake = bool(shutil.which("cmake"))
    if not has_cmake_file or not has_cmake:
        return None

    if shared_cmake_build_dir is not None:
        return _build_with_cmake(
            case_dir,
            shared_cmake_build_dir,
            already_configured=True,
        )
    build_dir = tmp_path / "cmake_build"
    return _build_with_cmake(case_dir, build_dir)


def _build_direct_or_skip(
    case_name: str,
    case_dir: Path,
    tmp_path: Path,
    v1_src: Path,
    v2_src: Path,
) -> tuple[Path, Path]:
    """Compile directly, or skip if CMakeLists.txt needs special flags."""
    if (case_dir / "CMakeLists.txt").exists():
        cmake_text = (case_dir / "CMakeLists.txt").read_text()
        _special = (
            "FORCE_INCLUDE",
            "LINK_OPTIONS",
            "COMPILE_OPTIONS",
            "fvisibility",
            "version-script",
            "soname",
        )
        if any(tok in cmake_text for tok in _special):
            pytest.skip(
                f"{case_name} requires cmake (CMakeLists.txt has special "
                f"build flags) but cmake is not in PATH"
            )
    v1_lib = tmp_path / f"libv1{SHARED_LIB_SUFFIX}"
    v2_lib = tmp_path / f"libv2{SHARED_LIB_SUFFIX}"
    _compile_shared(v1_src, v1_lib)
    _compile_shared(v2_src, v2_lib)
    return v1_lib, v2_lib


def _build_libs_for_case(
    case_name: str,
    case_dir: Path,
    tmp_path: Path,
    shared_cmake_build_dir: Path | None,
    v1_src: Path,
    v2_src: Path,
) -> tuple[Path, Path]:
    """Build v1 and v2 shared libraries using the best available strategy."""
    cmake_result = _build_via_cmake(case_dir, tmp_path, shared_cmake_build_dir)
    if cmake_result is not None:
        return cmake_result
    return _build_direct_or_skip(case_name, case_dir, tmp_path, v1_src, v2_src)


def _dump_and_compare(
    case_name: str,
    v1_lib: Path,
    v2_lib: Path,
    headers_v1: list[Path],
    headers_v2: list[Path],
    scope_to_public_surface: bool = False,
    pattern_verdicts: bool = False,
) -> tuple[str, list]:
    """Run abicheck dump+compare and return (verdict, changes).

    The headers are also the public-header set, as the CLI and the dump
    workflow resolve ``-H`` (``workflows/dump/request.py``); a bare
    ``dumper.dump(headers=...)`` would leave every declaration's origin
    unknown, a configuration no front end produces.
    """
    from abicheck.checker import compare
    from abicheck.dumper import dump

    try:
        snap1 = dump(
            v1_lib, headers=headers_v1, public_headers=headers_v1, version="v1"
        )
        snap2 = dump(
            v2_lib, headers=headers_v2, public_headers=headers_v2, version="v2"
        )
    except Exception as exc:
        pytest.fail(f"{case_name}: dump failed: {exc}")

    result = compare(
        snap1,
        snap2,
        scope_to_public_surface=scope_to_public_surface,
        pattern_verdicts=pattern_verdicts,
    )
    return result.verdict.value.upper(), result.changes


def _toolchain_family(is_cpp: bool) -> str:
    """Producer family ("gcc"|"clang"|"") of the compiler used for *is_cpp*.

    Resolved per source language via the same selectors `_compile_shared` uses
    (CXX/`_find_cxx_compiler` for C++, CC/`_find_compiler` for C), so a mixed
    `CC=gcc CXX=clang++` run scopes a C fixture's known_gap to gcc, not clang.
    """
    comp = _find_cxx_compiler() if is_cpp else _find_compiler()
    name = Path(comp or "").name
    if "clang" in name:
        return "clang"
    if "gcc" in name or "g++" in name:
        return "gcc"
    return ""


def _gap_applies(case_name: str, is_cpp: bool) -> bool:
    """Whether *case_name*'s known_gap applies under the case's actual compiler."""
    toolchains = KNOWN_GAP_TOOLCHAINS.get(case_name)
    if toolchains and _toolchain_family(is_cpp) not in toolchains:
        return False
    platforms = KNOWN_GAP_PLATFORMS.get(case_name)
    if platforms and CURRENT_PLATFORM not in platforms:
        return False
    return True


def _assert_verdict(
    case_name: str,
    expected_verdict: str,
    got: str,
    changes: list,
    is_cpp: bool,
) -> None:
    """Assert that the verdict matches, handling known gaps as xfail."""
    na = NOT_APPLICABLE.get(case_name)
    if na is not None and _toolchain_family(is_cpp) in na[0]:
        expected_verdict = na[1]
    if case_name in KNOWN_GAPS and _gap_applies(case_name, is_cpp):
        allowed_verdicts = KNOWN_GAP_OBSERVED.get(case_name)
        if got != expected_verdict and (
            allowed_verdicts is None or got in allowed_verdicts
        ):
            pytest.xfail(KNOWN_GAPS[case_name])

    assert got == expected_verdict, (
        f"{case_name}: expected={expected_verdict!r}, got={got!r}\n"
        f"Changes:\n" + "\n".join(f"  {c.kind.value}: {c.description}" for c in changes)
    )


@pytest.mark.integration
@pytest.mark.parametrize(
    "case_name,expected_verdict",
    [(c, e) for c, e in _ALL_CASES if e is not None],
    ids=[c for c, e in _ALL_CASES if e is not None],
)
def test_example_pipeline(
    case_name: str,
    expected_verdict: str,
    tmp_path: Path,
    shared_cmake_build_dir: Path | None,
) -> None:
    """Compile → dump → compare for every example case."""
    # --- Platform filter ---
    case_platforms = PLATFORMS.get(case_name, ["linux", "macos", "windows"])
    if CURRENT_PLATFORM not in case_platforms:
        pytest.skip(
            f"{case_name} not supported on {CURRENT_PLATFORM} "
            f"(requires {case_platforms})"
        )
    case_architectures = ARCHITECTURES.get(case_name)
    if case_architectures and CURRENT_ARCHITECTURE not in case_architectures:
        pytest.skip(
            f"{case_name} not supported on {CURRENT_ARCHITECTURE} "
            f"(requires {case_architectures})"
        )

    if case_name in BUILD_INFO_CASES:
        pytest.skip(
            f"{case_name}: L3 build-info case — exercised by "
            "test_example_build_evidence (the Python compare() API used here "
            "does not run the build-evidence diff; the CLI path does)"
        )

    if case_name in SOURCE_SMOKE_CASES:
        pytest.skip(
            f"{case_name}: consumer source-smoke case — exercised by "
            "test_example_source_smoke (plain dump+compare cannot observe it)"
        )

    if not shutil.which("castxml"):
        pytest.skip("castxml not found in PATH")

    # --- Compiler-feature filter ---
    # Some cases use language features the native toolchain may not implement
    # (e.g. C23 _BitInt needs GCC 14+). The fixture cannot compile at all on
    # such toolchains, so skip rather than fail.
    feature = REQUIRES_FEATURE.get(case_name)
    if feature is not None:
        from tests.feature_probe import compiler_supports

        if not compiler_supports(feature):
            pytest.skip(
                f"{case_name} requires compiler feature {feature!r} which the "
                f"native toolchain does not support"
            )

    case_dir = example_catalog.case_dir(case_name)
    assert case_dir.is_dir(), f"Case directory not found: {case_dir}"

    v1_src, v2_src, v1_hdr, v2_hdr = _find_sources(case_dir)

    v1_lib, v2_lib = _build_libs_for_case(
        case_name,
        case_dir,
        tmp_path,
        shared_cmake_build_dir,
        v1_src,
        v2_src,
    )
    # Same fixture premise check as tests/validate_examples.py: a toolchain
    # that cannot produce the property the case compares is a SKIP, not a
    # verdict mismatch.
    unmet = fixture_preconditions.unmet(
        _gt_data["verdicts"].get(case_name, {}), v1_lib, v2_lib
    )
    if unmet:
        pytest.skip(f"{case_name}: {unmet}")

    headers_v1 = _header_list(v1_hdr)
    headers_v2 = _header_list(v2_hdr)

    got, changes = _dump_and_compare(
        case_name,
        v1_lib,
        v2_lib,
        headers_v1,
        headers_v2,
        scope_to_public_surface=SCOPE_PUBLIC_HEADERS.get(case_name, False),
        pattern_verdicts=PATTERN_VERDICTS.get(case_name, False),
    )

    _assert_verdict(
        case_name, expected_verdict, got, changes, is_cpp=v1_src.suffix in (".cpp",)
    )


# ---------------------------------------------------------------------------
# L3 build-evidence cases (case130–case133): the Python compare() API used by
# test_example_pipeline does not run the build-evidence diff, so those cases are
# skipped there. Rather than leave them validated only by the separate
# validate_examples.py harness (the split the recommendations call out), drive
# the same CLI build-evidence path here via validate_examples.run_case so the L3
# signal is a first-class part of this integration suite.
# ---------------------------------------------------------------------------
def _load_validate_examples():
    """Import the sibling validate_examples.py module by path (robust to sys.path)."""
    import importlib.util

    path = Path(__file__).parent / "validate_examples.py"
    spec = importlib.util.spec_from_file_location("validate_examples", path)
    assert spec and spec.loader, f"cannot load {path}"
    mod = importlib.util.module_from_spec(spec)
    # validate_examples imports the sibling feature_probe by bare name.
    sys.path.insert(0, str(path.parent))
    try:
        spec.loader.exec_module(mod)
    finally:
        sys.path.remove(str(path.parent))
    return mod


def _short_work_root(tmp_path: Path) -> Path:
    """A work root short enough for MSVC on Windows.

    The case build nests ``cmake_build/<case>/CMakeFiles/<case>_v1.dir/`` and
    MSVC writes its program database there; with pytest's per-worker
    ``tmp_path`` (~115 characters) a 44-49 character case name repeated twice
    passes MAX_PATH, and ``cl`` fails with C1041 (case223/225/227/228). Elsewhere
    the pytest path is fine and is used as is.
    """
    if sys.platform != "win32":
        return tmp_path
    import tempfile

    return Path(tempfile.mkdtemp(prefix="ss"))


# This is validate_examples.run_case, which examples-validation.yml runs over
# the same catalog on Linux pull requests. No other job runs it on macOS or
# Windows.
_EXAMPLES_VALIDATION_RUNS_IT = (
    pytest.mark.sparse_matrix(full_only=True)
    if sys.platform == "linux"
    else pytest.mark.sparse_matrix()
)


@pytest.mark.integration
@_EXAMPLES_VALIDATION_RUNS_IT
@pytest.mark.parametrize("case_name", sorted(SOURCE_SMOKE_CASES))
def test_example_source_smoke(case_name: str, tmp_path: Path) -> None:
    """Run consumer compile/link smoke proofs declared in ground_truth.json."""
    entry = _gt_data["verdicts"][case_name]

    case_platforms = entry.get("platforms", ["linux", "macos", "windows"])
    if CURRENT_PLATFORM not in case_platforms:
        pytest.skip(f"{case_name} not supported on {CURRENT_PLATFORM}")

    ve = _load_validate_examples()
    work = _short_work_root(tmp_path)
    try:
        result = ve.run_case(case_name, entry, work)
    finally:
        if work != tmp_path:
            # Never raise here (it would mask the test's own failure), but do
            # not leave a locked directory behind silently either.
            def _warn(*args: object) -> None:
                warnings.warn(
                    f"could not remove source-smoke work dir {args[1]}", stacklevel=1
                )

            if sys.version_info >= (3, 12):
                shutil.rmtree(work, onexc=_warn)
            else:
                shutil.rmtree(work, onerror=_warn)

    if result.status == "SKIP":
        pytest.skip(f"{case_name}: {result.message}")
    if result.status == "XFAIL":
        # A documented, producer-scoped known_gap (e.g. a castxml attribute
        # gap, or a macOS-only detection limitation) — run_case() now checks
        # the real compare() verdict in addition to the source_smoke proof
        # (previously it returned on the smoke PASS alone, before ever
        # reaching this known_gap path). Mirrors test_example_build_evidence.
        pytest.xfail(result.message or KNOWN_GAPS.get(case_name, "known gap"))
    assert result.status == "PASS", (
        f"{case_name}: source-smoke validation {result.status} — "
        f"expected={result.expected!r} got={result.got!r} ({result.message})"
    )


@pytest.mark.integration
@pytest.mark.parametrize("case_name", sorted(BUILD_INFO_CASES))
def test_example_build_evidence(case_name: str, tmp_path: Path) -> None:
    """Compile + dump(--build-info) + compare for each L3 build-evidence case.

    Closes the harness asymmetry the recommendations flag: case130–case133 used
    to pass only in validate_examples.py and skip here. This exercises the CLI
    build-evidence diff (the only path that runs it) inside the integration
    suite, asserting the ground-truth verdict (or a documented known-gap xfail).
    """
    entry = _gt_data["verdicts"][case_name]

    case_platforms = entry.get("platforms", ["linux", "macos", "windows"])
    if CURRENT_PLATFORM not in case_platforms:
        pytest.skip(f"{case_name} not supported on {CURRENT_PLATFORM}")
    case_architectures = ARCHITECTURES.get(case_name)
    if case_architectures and CURRENT_ARCHITECTURE not in case_architectures:
        pytest.skip(
            f"{case_name} not supported on {CURRENT_ARCHITECTURE} "
            f"(requires {case_architectures})"
        )
    if not shutil.which("castxml"):
        pytest.skip("castxml not found in PATH")

    ve = _load_validate_examples()
    variants = entry.get("build_info_variants")
    variant = variants[0] if variants else ve.DEFAULT_ARTIFACT_VARIANT
    result = ve.run_case(case_name, entry, tmp_path, variant=variant)

    if result.status == "SKIP":
        pytest.skip(f"{case_name}: {result.message}")
    if result.status == "XFAIL":
        pytest.xfail(result.message or KNOWN_GAPS.get(case_name, "known gap"))
    assert result.status == "PASS", (
        f"{case_name}: build-evidence validation {result.status} — "
        f"expected={result.expected!r} got={result.got!r} ({result.message})"
    )
    # A PASS on a runtime-model-flip case is itself proof the build-evidence
    # diff fired: without the L3 build context the per-binary symbol/type sets
    # are identical and the verdict would be NO_CHANGE, not {result.expected!r}.
