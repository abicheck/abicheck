"""conftest.py — pytest configuration for abicheck tests."""

from __future__ import annotations

import json
import os
import shutil
import stat
import subprocess
import sys
import tempfile
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest

from abicheck.workflows.dump.cache import store as dump_cache_store
from tests import pytest_collect_partition as partition
from tests._abicheck_subprocess import pin_repo_on_path
from tests._run_cache import (
    _one_run_cache_per_test as _one_run_cache_per_test,
    persistent_cache as persistent_cache,
)
from tests._stepped_clock import clock as clock

_COLLECTION_ASSIGNMENT = pytest.StashKey[dict[str, int]]()

# Every subprocess of this session imports the checkout under test, not an
# installed abicheck (F7; see tests/_abicheck_subprocess.py).
pin_repo_on_path()

try:
    import filelock  # explicit dev dependency; used for xdist cmake locking
except ImportError:
    filelock = None  # type: ignore[assignment]


def _hypothesis_profile_for_mutmut() -> None:
    """Adjust Hypothesis for the way mutmut runs this suite.

    Two settings, for two different consequences of that driver:

    `differing_executors` is the one that actually aborted the lane, and the
    traceback took three attempts to obtain because the lane ran with
    `--tb=no`. mutmut runs the whole suite several times inside one process
    (stats, then a clean baseline, then each mutant), so a `@given` method is
    invoked again with a fresh pytest instance and Hypothesis reports it as
    called "from multiple different executors". The check exists to warn that
    replay from its example database may not reproduce — a real concern for a
    developer, and not one here, where each phase is a fresh measurement and
    nothing replays across them. It is suppressed only under mutmut; an
    ordinary run still gets the warning.

    `deadline` is precautionary rather than observed: every call to a mutated
    function goes through a dispatcher, so the code is deliberately slower
    than production and a 200ms per-example limit would fail property tests
    for a reason unrelated to the property.

    Keyed on the variable's *presence*: mutmut sets `MUTANT_UNDER_TEST` to the
    empty string for the clean run and to a mutant name otherwise, so a
    truthiness check would miss exactly the phase this was seen in.
    """
    if "MUTANT_UNDER_TEST" not in os.environ:
        return
    try:
        from hypothesis import HealthCheck, settings
    except ImportError:  # hypothesis is a dev dependency, not a hard one
        return
    settings.register_profile(
        "mutmut",
        deadline=None,
        suppress_health_check=[getattr(HealthCheck, n) for n in _MUTMUT_SUPPRESSED],
    )
    settings.load_profile("mutmut")


# The health checks mutmut's driver trips for reasons unrelated to the
# property under test (see `_hypothesis_profile_for_mutmut`).
_MUTMUT_SUPPRESSED = ("too_slow", "differing_executors")

_hypothesis_profile_for_mutmut()


def _widen_settings_for_mutmut(test_settings: Any) -> Any:
    """`test_settings` plus the mutmut relaxations, keeping everything else.

    A profile alone does not reach every test: a test's own
    `@settings(suppress_health_check=[...])` *replaces* the profile's list
    rather than extending it, so a test suppressing only `too_slow` silently
    re-enabled `differing_executors` under mutmut and aborted the lane's clean
    run. Merging per test closes that for every such test at once.
    """
    from hypothesis import HealthCheck, settings

    extra = {getattr(HealthCheck, n) for n in _MUTMUT_SUPPRESSED}
    merged = set(test_settings.suppress_health_check) | extra
    return settings(
        test_settings,
        deadline=None,
        suppress_health_check=sorted(merged, key=lambda hc: hc.value),
    )


def _apply_mutmut_hypothesis_settings(items: list) -> None:
    if "MUTANT_UNDER_TEST" not in os.environ:
        return
    for item in items:
        fn = getattr(item, "function", None)
        current = getattr(fn, "_hypothesis_internal_use_settings", None)
        if current is not None:
            fn._hypothesis_internal_use_settings = _widen_settings_for_mutmut(current)


_SNAPSHOT_CACHE_BUCKETS: dict[Path, Path] = {}


def _snapshot_cache_bucket(tmp_path_factory: pytest.TempPathFactory) -> Path:
    """The one directory this process's per-test cache directories live in.

    Allocating them *directly* in pytest's basetemp fixed half the cost and
    left the other half in place: ``tmp_path`` still uses pytest's numbered
    allocator, which enumerates every sibling of basetemp to pick the next
    number -- so every ordinary ``tmp_path`` request kept paying for the
    thousands of cache directories this autouse fixture had deposited next to
    it, directories whose names it can never collide with anyway. Keeping them
    in one randomly-named bucket restores basetemp to roughly one entry per
    test while preserving the guarantee that matters: each test still gets its
    own distinct, empty, test-owned directory under pytest's retention policy,
    and no mutable state is shared between tests.

    Allocated once per process (each xdist worker has its own basetemp, so the
    key keeps a worker from ever reading another's entry).

    **Self-healing, because this fixture is autouse.** The bucket's own
    `is_dir()` check was not enough: if the worker's *basetemp* goes away, the
    re-allocation below raises `FileNotFoundError` on the missing parent, and
    since every test enters through this fixture, one transient deletion turns
    into an error for every remaining test in that worker -- each reporting a
    different freshly-generated bucket name, which is what made the real
    failure so hard to read. That is not hypothetical: two Linux unit lanes
    failed with 20,867 and 29,164 such errors (run 34729579282), and the same
    signature appeared in a container where an unrelated process was pruning
    `/tmp`. Recreating the parent makes the recovery independent of *what*
    removed the tree, which is the only version of this fix that closes the
    class: pytest's own retention policy, a tmp reaper, a sandbox cleanup and a
    stray `rmtree` all present identically here.
    """
    basetemp = tmp_path_factory.getbasetemp()
    bucket = _SNAPSHOT_CACHE_BUCKETS.get(basetemp)
    if bucket is None or not bucket.is_dir():
        _recreate_private_tree(basetemp)
        bucket = Path(tempfile.mkdtemp(prefix="snapshot-caches-", dir=basetemp))
        _SNAPSHOT_CACHE_BUCKETS[basetemp] = bucket
    return bucket


def _recreate_private_tree(path: Path) -> None:
    """Recreate *path* and any missing ancestor, with pytest's own guarantees.

    A plain ``mkdir(parents=True, exist_ok=True)`` is the wrong tool here, and
    not for style reasons (Codex review). These paths are *predictable*
    (``/tmp/pytest-of-<user>/pytest-N/popen-gwM``) and sit on a temp root that
    is shared between users on Unix, and pytest deliberately creates every
    level ``0o700``, refuses a level that is a symlink, refuses one owned by
    somebody else, and tightens a level whose group/other bits are set. Raw
    ``parents=True`` would recreate the hierarchy with the process umask
    (commonly world-traversable ``0o755``) and, through ``exist_ok``, silently
    accept a directory or symlink that someone else planted in the window
    between the deletion and this recovery. So the recovery reproduces pytest's
    checks rather than discarding them: re-creating the tree must not be a
    weaker act than creating it was.

    Each level is created individually (no ``parents=True``) so the mode
    applies to every one, and ``chmod`` follows the ``mkdir`` because ``mkdir``
    masks its mode with the umask while ``chmod`` does not. An ancestor that
    already exists is validated, never adjusted into place -- except for the
    one fixup pytest also performs, clearing group/other bits on a directory we
    own.

    The uid and symlink checks are skipped where the platform cannot express
    them (no ``os.getuid`` on Windows), exactly as pytest skips them. They also
    apply only within pytest's own root -- see `_pytest_owned_levels`.
    """
    owned = _pytest_owned_levels(path)
    # Anything ABOVE pytest's own root is the system's, not ours: create a
    # missing level plainly and never validate or chmod it.
    for level in reversed([p for p in path.parents if p not in owned]):
        if not level.exists():
            level.mkdir(exist_ok=True)
    for level in owned:
        # `exist_ok` for the race where a sibling worker creates the same
        # level first -- that is cooperation, not the planted-path case the
        # validation covers. An already-existing level is validated too: the
        # planted path this guards against is one that exists when recovery
        # runs.
        level.mkdir(mode=0o700, exist_ok=True)
        _require_private_dir(level)


def _pytest_owned_levels(path: Path) -> list[Path]:
    """*path* and the ancestors pytest itself owns, outermost first.

    The boundary matters more than it looks, and getting it wrong is worse than
    the bug this recovery fixes (Codex review). Validating *every* ancestor
    walks into `/tmp` and `/`, which nobody running tests owns: on an ordinary
    non-root runner the ownership check then raises on `/tmp` during the first
    autouse allocation, so every test errors -- and running as root it is worse
    than that, because the group/other fixup would strip `/tmp` down from its
    usual `01777` and break the whole machine's shared temp directory.

    pytest's own root is `<temproot>/pytest-of-<user>`; everything at or below
    it is created, owned and privacy-checked by pytest, and that is exactly the
    region this recovery may assert about. Found by name rather than by
    comparing against `tempfile.gettempdir()`, because `PYTEST_DEBUG_TEMPROOT`,
    a `TMPDIR` that changed mid-session, and a resolved symlink all move the
    temp root without moving the marker.

    With `--basetemp` there is no such marker: pytest creates exactly that one
    directory (`mkdir(mode=0o700)`) and treats its parents as the caller's, so
    the owned region is the path itself.
    """
    chain = [path, *path.parents]
    for index, level in enumerate(chain):
        if level.name.startswith("pytest-of-"):
            return list(reversed(chain[: index + 1]))
    return [path]


def _require_private_dir(path: Path) -> None:
    """Fail unless *path* is a real directory this user owns privately."""
    follow = os.stat not in os.supports_follow_symlinks
    info = path.stat(follow_symlinks=follow)
    if stat.S_ISLNK(info.st_mode):
        raise OSError(f"refusing to use {path}: it is a symbolic link")
    uid = os.getuid() if hasattr(os, "getuid") else None
    if uid is not None and info.st_uid != uid:
        raise OSError(f"refusing to use {path}: it is owned by another user")
    if uid is not None and (info.st_mode & 0o077):
        chmod_follow = os.chmod not in os.supports_follow_symlinks
        path.chmod(info.st_mode & ~0o077, follow_symlinks=chmod_follow)


@pytest.fixture(autouse=True)
def _isolate_snapshot_cache(tmp_path_factory: pytest.TempPathFactory, monkeypatch):
    """Redirect the whole-snapshot cache (``workflows/dump/cache/``) to a fresh
    per-test directory instead of the real ``~/.cache/abi_check/snapshots/``.

    Without this, two tests that happen to dump byte-identical synthetic
    fixture binaries with the same (empty) headers/version/lang would collide
    on the same cache key and one could silently serve the other's cached
    snapshot — a test-isolation hazard, not a real-world one (this only
    matters because unrelated tests share one persistent on-disk cache
    directory across the whole run).
    """

    # Test infrastructure intentionally supports distro CastXML builds whose
    # bundled Clang cannot parse the host headers. Keep that portability opt-in
    # explicit; dedicated fallback-policy tests remove this variable and prove
    # the production default remains fail-closed.
    monkeypatch.setenv("ABICHECK_ALLOW_AST_FALLBACK", "1")

    # ``tmp_path_factory.mktemp`` allocates a *numbered* directory, which
    # means enumerating every existing sibling to pick the next number. This
    # fixture is autouse, so a worker that has executed N tests pays that
    # enumeration on entry to test N+1 -- roughly quadratic total work over a
    # session, charged even to tests that only compare two enum values and
    # never touch the cache at all. ``mkdtemp`` gets the same guarantee
    # (a distinct, empty, test-owned directory) from an atomic random name,
    # with no scan of the base directory. Keep it inside pytest's own base
    # temp dir so pytest's existing retention/cleanup policy still applies.
    cache_dir = Path(
        tempfile.mkdtemp(
            prefix="snapshot_cache-",
            dir=_snapshot_cache_bucket(tmp_path_factory),
        )
    )
    monkeypatch.setattr(dump_cache_store, "_CACHE_DIR", cache_dir)
    # The header include-pass cache (`clang -M` per header) is redirected the
    # same way, so a test's entries never reach the real user cache either.
    from abicheck.buildsource import header_include_disk_cache

    include_dir = Path(
        tempfile.mkdtemp(
            prefix="include_cache-",
            dir=_snapshot_cache_bucket(tmp_path_factory),
        )
    )
    monkeypatch.setattr(
        header_include_disk_cache, "include_cache_dir", lambda: include_dir
    )


@pytest.fixture(autouse=True)
def _side_resolution_in_process(monkeypatch: pytest.MonkeyPatch) -> None:
    """Resolve a comparison's two live-binary sides in this process.

    The ``balanced`` profile forks one child per side for two live binaries;
    a test that patches side resolution (``resolve_input``, the dumper) and
    then asserts on the calls would see them happen in a child and vanish.
    Tests of the fork path itself set ``ABICHECK_SIDE_PROCESSES=1``.
    """
    monkeypatch.setenv("ABICHECK_SIDE_PROCESSES", "0")


@pytest.fixture(autouse=True)
def _silence_progress_lines(monkeypatch: pytest.MonkeyPatch) -> None:
    """Keep the CLI's default-on progress lines (``abicheck/progress.py``) out
    of every test's captured output.

    ``CliRunner`` folds stderr into ``result.output``, which a large share of
    this suite parses as the command's JSON; a progress line there would
    break those tests for a reason unrelated to what they check. Tests of the
    progress output itself set ``ABICHECK_PROGRESS=1`` explicitly.
    """
    monkeypatch.setenv("ABICHECK_PROGRESS", "0")


@pytest.fixture(autouse=True)
def _pin_host_memory_probe(
    request: pytest.FixtureRequest, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Make ``process_resources.available_mem_gib`` report "not probeable".

    Same hazard class as ``_silence_progress_lines`` above, from a different
    source: the live ``MemAvailable``/cgroup reading depends on whatever else
    the host is doing, and under ``pytest -n N`` that includes the other
    workers. When it dipped, the release fan-out
    (``workflows.release_jobs.plan_release_workers``) clamped its pool and
    printed a correct ``Note: parallel release workers reduced ...`` line to
    stderr -- which ``CliRunner`` folds into ``result.output``, so release
    tests parsing that as JSON failed on whichever worker ran them while
    memory was short. ``None`` is the documented "cannot probe" answer
    (non-Linux / sandbox): every memory clamp is skipped, so a unit test's
    result no longer depends on host load.

    Tests of memory sizing keep patching the probe themselves (their
    ``monkeypatch.setattr`` runs after this one and wins); a test of the real
    probe opts out with ``@pytest.mark.host_memory_probe``.
    """
    if request.node.get_closest_marker("host_memory_probe") is not None:
        return
    from abicheck import process_resources

    monkeypatch.setattr(process_resources, "available_mem_gib", lambda: None)


@pytest.fixture(autouse=True)
def _model_warning_hygiene(request: pytest.FixtureRequest) -> Iterator[None]:
    """Opt-in gate (``@pytest.mark.model_warning_hygiene``): an unexpected
    ``abicheck.model.*`` WARNING fails the test (``_model_warning_hygiene``)."""
    if request.node.get_closest_marker("model_warning_hygiene") is None:
        yield
        return
    from tests._model_warning_hygiene import model_warning_gate

    with model_warning_gate():
        yield


@pytest.fixture(autouse=True)
def _isolate_ast_memo() -> Iterator[None]:
    """Clear the in-process clang-AST memo slot (``dumper_cache._ast_memo_slot``,
    G31 Phase C AST reuse) before and after every test.

    Several fixture headers across ``test_dumper_clang.py`` share identical
    trivial content (e.g. ``int foo(void);``), so two unrelated tests can
    compute the same content-addressed cache key — without this, a memo
    entry left behind by one test could serve a stale/wrong result to a
    later test expecting a genuine cache miss (the same hazard
    ``_isolate_snapshot_cache`` above already guards against for the
    whole-snapshot disk cache). The pytest main thread is reused across
    tests, so a ContextVar set by one test is otherwise still visible to
    the next.
    """
    from abicheck.buildsource.header_include_memo import clear_include_memo
    from abicheck.storage import header_ast_cache as dumper_cache

    # The header-only `clang -M` include-pass memo is process-wide for the
    # same reason and with the same hazard: a test faking the extractor
    # must never be served another test's include map.
    dumper_cache._ast_memo_slot.value = None
    clear_include_memo()
    yield
    dumper_cache._ast_memo_slot.value = None
    clear_include_memo()


@pytest.fixture
def source_tree_with_compile_db(tmp_path: Path) -> Path:
    """A minimal source tree with a compile_commands.json for L3/L4 scan tests.

    The compile DB makes L3 resolve cleanly (no stderr "no compile_commands.json"
    note that would otherwise prepend to JSON stdout), so an `s5` scan reaches the
    L4 replay path. Returns the source dir. Shared so multiple suites can drive a
    `scan --sources` run without re-deriving the tree (ADR-035 P3 tests).
    """
    src = tmp_path / "src"
    src.mkdir()
    (src / "foo.cpp").write_text("int foo() { return 0; }\n", encoding="utf-8")
    (src / "compile_commands.json").write_text(
        json.dumps(
            [
                {
                    "directory": str(src),
                    "file": "foo.cpp",
                    "arguments": ["c++", "-c", "foo.cpp"],
                }
            ]
        ),
        encoding="utf-8",
    )
    return src


_WIDGET_HEADER = """
#pragma once
struct Widget {
    int x;
#ifdef WIDGET_EXTRA
    int y;
#endif
};
int touch(Widget* w);
"""

_WIDGET_SOURCE = """
#include "widget.h"
int touch(Widget* w) { return w->x; }
"""


def _have_tool(tool: str) -> bool:
    return shutil.which(tool) is not None


@pytest.fixture
def widget_lib(tmp_path: Path) -> tuple[Path, Path, Path]:
    """Build a real .so (compiled *with* WIDGET_EXTRA, so its real ABI has the
    extra field) plus its public header and a compile_commands.json recording
    that same real -DWIDGET_EXTRA=1 (+ two ABI-relevant flags).

    Shared by ``tests/test_header_compile_context.py``'s P0.3
    ``@pytest.mark.integration`` end-to-end suite (real clang/g++ required),
    per AGENTS.md's guidance that a real-compiler fixture like this belongs
    in ``conftest.py``/``tests/fixtures/`` rather than inline in a test file.
    """
    if not (_have_tool("clang") and _have_tool("g++")):
        pytest.skip("clang and g++ are required for this P0.3 integration test")
    header = tmp_path / "widget.h"
    header.write_text(_WIDGET_HEADER, encoding="utf-8")
    src = tmp_path / "widget.cpp"
    src.write_text(_WIDGET_SOURCE, encoding="utf-8")
    so = tmp_path / "libwidget.so"
    subprocess.run(
        [
            "g++",
            "-shared",
            "-fPIC",
            "-fno-omit-frame-pointer",
            "-DWIDGET_EXTRA=1",
            "-o",
            str(so),
            str(src),
            f"-I{tmp_path}",
        ],
        check=True,
        capture_output=True,
    )
    (tmp_path / "compile_commands.json").write_text(
        json.dumps(
            [
                {
                    "directory": str(tmp_path),
                    "file": str(src),
                    "arguments": [
                        "g++",
                        "-c",
                        str(src),
                        "-o",
                        "widget.o",
                        "-DWIDGET_EXTRA=1",
                        "-fPIC",
                        "-fno-omit-frame-pointer",
                        "-std=c++17",
                    ],
                }
            ]
        ),
        encoding="utf-8",
    )
    return so, header, tmp_path


_C_WIDGET_HEADER = """
#pragma once
struct Widget {
    int x;
    int y;
};
int touch(struct Widget* w);
"""

_C_WIDGET_SOURCE = """
#include "widget.h"
int touch(struct Widget* w) { return w->x; }
"""


@pytest.fixture
def c_widget_lib(tmp_path: Path) -> tuple[Path, Path, Path]:
    """Build a real, plain-C .so plus its public header and a
    compile_commands.json recording a real ``gcc -std=c17`` compile of it.

    Shared by ``tests/test_header_compile_context.py``'s P0.3
    ``@pytest.mark.integration`` end-to-end suite (real clang/gcc required)
    for ``discussion_r3787398644``'s own repro shape: a matched C compile
    unit (``standard="c17"``) with the caller explicitly forcing a C++
    parse of the same header via ``DumpRequest(lang="c++",
    lang_explicit=True)``.
    """
    if not (_have_tool("clang") and _have_tool("gcc")):
        pytest.skip("clang and gcc are required for this P0.3 integration test")
    header = tmp_path / "widget.h"
    header.write_text(_C_WIDGET_HEADER, encoding="utf-8")
    src = tmp_path / "widget.c"
    src.write_text(_C_WIDGET_SOURCE, encoding="utf-8")
    so = tmp_path / "libwidget.so"
    subprocess.run(
        [
            "gcc",
            "-shared",
            "-fPIC",
            "-std=c17",
            "-o",
            str(so),
            str(src),
            f"-I{tmp_path}",
        ],
        check=True,
        capture_output=True,
    )
    (tmp_path / "compile_commands.json").write_text(
        json.dumps(
            [
                {
                    "directory": str(tmp_path),
                    "file": str(src),
                    "arguments": [
                        "gcc",
                        "-c",
                        str(src),
                        "-o",
                        "widget.o",
                        "-fPIC",
                        "-std=c17",
                    ],
                }
            ]
        ),
        encoding="utf-8",
    )
    return so, header, tmp_path


def pytest_addoption(parser: pytest.Parser) -> None:
    """Register --update-goldens CLI option for golden-output tests."""
    parser.addoption(
        "--update-goldens",
        action="store_true",
        default=False,
        help="Re-generate golden output files in tests/golden/ instead of comparing.",
    )
    parser.addoption(
        "--shard",
        default=None,
        metavar="K/N",
        help="Run only shard K of N (whole test files, balanced by recorded duration; see tests/pytest_shards.py).",
    )
    parser.addoption(
        "--shard-weights",
        default=None,
        metavar="PATH",
        help="Per-file seconds to balance --shard or --collect-partition.",
    )
    from tests._abiforge_pytest import add_pytest_options as add_corpus_options
    from tests.pytest_marker_prefilter import add_option

    add_option(parser)
    partition.add_option(parser)
    add_corpus_options(parser)


def pytest_ignore_collect(collection_path: Path, config: pytest.Config) -> bool | None:
    from tests.pytest_marker_prefilter import OPTION, should_ignore

    if should_ignore(
        collection_path, config.getoption(OPTION)
    ) or partition.should_ignore(
        collection_path,
        config.rootpath,
        config.getoption(partition.OPTION),
        config.stash.get(_COLLECTION_ASSIGNMENT, None),
    ):
        return True
    # None, not False: leave every other plugin's ignore decision intact.
    return None


def _materialize_generated_skill_trees() -> None:
    """Regenerate `.agents/skills/`, `.claude/skills/`, `.gemini/skills/` from
    `skills-src/` before the suite runs.

    Those three trees are build output (2026-08-21 ADR-058 amendment — see
    `scripts/gen_agent_skills.py`'s module docstring), no longer committed,
    but several tests (`test_skill_eval_pack.py`, `test_ai_readiness.py`,
    `test_gen_harbor_tasks.py`, ...) read them directly off disk at runtime
    as the real installed artifact a consumer would see, not through a
    render-to-tempdir fixture of their own. A clean checkout has none of
    them, so without this hook every one of those tests fails on a plain
    `pytest tests/` — not just in whichever CI job happens to run
    `gen_agent_skills.py --check` first. Deterministic and reruns cheaply
    (see that script's docstring: pure-Python, sub-second, no network), so
    the render itself is recomputed every time rather than trusting the
    trees to still be what `skills-src/` says -- that is what keeps them
    from silently drifting stale mid-session.

    The *write*, though, happens only when the render and the trees actually
    disagree. Under pytest-xdist every worker calls `pytest_configure`
    independently, so an unconditional write meant N+1 destructive rewrites
    per session; a file lock keyed on skills-src's own module serializes the
    writers that remain, so no two race `write_trees()`'s rm-then-rewrite
    against each other.
    """
    scripts_dir = Path(__file__).resolve().parent.parent / "scripts"
    if str(scripts_dir) not in sys.path:
        sys.path.insert(0, str(scripts_dir))
    try:
        import gen_agent_skills as gen
    except Exception:  # pragma: no cover - defensive; let tests surface the real error
        return

    lock_path = scripts_dir.parent / ".pytest_cache" / "gen_agent_skills.lock"
    lock_path.parent.mkdir(parents=True, exist_ok=True)

    try:
        rendered = gen.render_all()
    except gen.SkillGenerationError:
        return  # a skills-src authoring error; let the real gen/AI-readiness checks report it

    def _is_stale() -> bool:
        # Content-keyed, not "have I already run": `check_trees` compares every
        # owned file's bytes against the render, so a tree that is already
        # correct is left untouched and a stale or partially-written one is
        # still repaired. That is what makes this safe for both topologies --
        # xdist workers sharing one checkout (the first writes, the rest
        # verify and no-op) and remote workers with their own filesystem
        # (each writes its own, because its own check fails).
        try:
            return bool(gen.check_trees(rendered))
        except OSError:
            # `check_trees` enumerates then reads, so a file that another
            # process removes between those two steps raises here. That can
            # only happen while a writer is mid-`write_trees`, which means the
            # trees really are being rebuilt: answer "stale" and let the
            # locked path settle it, rather than letting a transient
            # FileNotFoundError abort pytest configuration outright
            # (Codex review, PR #1252).
            return True

    def _write_if_stale() -> None:
        if _is_stale():
            gen.write_trees(rendered)

    # Unconditional rewriting was not merely redundant work: `write_trees`
    # removes each owned skill directory before restoring it, so every extra
    # writer reopened a window in which a concurrent reader -- another worker's
    # test, a parallel session, a restarted worker -- sees the tree absent.
    # Checking first closes that window in the common case; the lock still
    # serializes the writers that remain, and the re-check *inside* the lock is
    # what decides, so this unlocked one can only ever cost a lock acquisition.
    if not _is_stale():
        return
    if filelock is not None:
        try:
            with filelock.FileLock(str(lock_path), timeout=120):
                _write_if_stale()
        except filelock.Timeout:
            pass  # another worker is already materializing; proceed, it'll be done shortly
    else:
        _write_if_stale()


def _keep_mutmut_stats_out_of_child_processes() -> None:
    """Stop a real subprocess inheriting mutmut's ``stats`` phase.

    Under ``mutmut run``'s stats phase every mutated function records its hit
    through ``mutmut.configuration.config()``, which locates ``[tool.mutmut]``
    from the *current directory*. A test that runs ``python -m abicheck...``
    in a temp directory inherits ``MUTANT_UNDER_TEST=stats``, finds no config
    and dies ("Could not figure out where the code to mutate is"), aborting
    the whole run -- which is why ``[tool.mutmut]`` had grown one
    ``--ignore`` per such file. A child's hits never reach this process's
    stats anyway, so the child loses nothing by running unmutated-stats.
    The phase is pinned in mutmut's process-local copy first, so this process
    keeps recording after the environment entry is removed.
    """
    if os.environ.get("MUTANT_UNDER_TEST") != "stats":
        return
    try:
        from mutmut.mutation import trampoline
    except ImportError:
        return
    setter = getattr(trampoline, "set_mutant_under_test", None)
    if setter is None:
        return  # an older mutmut with no process-local copy: leave it alone
    setter("stats")
    os.environ.pop("MUTANT_UNDER_TEST", None)


#: Git settings forced on every git process a test starts. A test that
#: makes real commits otherwise inherits the developer's global config, and
#: commit signing there (an SSH/GPG signer, a pinentry prompt, a hardware
#: key) makes those tests fail -- or hang -- on that machine only: 22 tests
#: failed at once when a signing helper went missing. `GIT_CONFIG_COUNT`
#: overrides every config file without replacing the rest of the user's
#: config (identity, `safe.directory`), so nothing else changes.
_HERMETIC_GIT_CONFIG = (("commit.gpgsign", "false"), ("tag.gpgsign", "false"))


def _effective_git_env_config() -> dict[str, str]:
    """What the `GIT_CONFIG_*` environment currently forces, key -> value.

    A later index wins, matching git's own precedence among those entries.
    """
    effective: dict[str, str] = {}
    for i in range(int(os.environ.get("GIT_CONFIG_COUNT", "0") or 0)):
        key = os.environ.get(f"GIT_CONFIG_KEY_{i}")
        if key is not None:
            effective[key.lower()] = os.environ.get(f"GIT_CONFIG_VALUE_{i}", "")
    return effective


def _make_git_hermetic() -> None:
    """Force `_HERMETIC_GIT_CONFIG` via `GIT_CONFIG_*`, appended last so it
    wins over any existing entry. Idempotent: a process that already forces
    every pair (an xdist worker inheriting the controller's environment) is
    left alone rather than growing the list again. An existing entry forcing a
    *different* value (e.g. `commit.gpgsign=true`) does not count."""
    effective = _effective_git_env_config()
    if all(effective.get(key) == value for key, value in _HERMETIC_GIT_CONFIG):
        return
    start = int(os.environ.get("GIT_CONFIG_COUNT", "0") or 0)
    for offset, (key, value) in enumerate(_HERMETIC_GIT_CONFIG):
        os.environ[f"GIT_CONFIG_KEY_{start + offset}"] = key
        os.environ[f"GIT_CONFIG_VALUE_{start + offset}"] = value
    os.environ["GIT_CONFIG_COUNT"] = str(start + len(_HERMETIC_GIT_CONFIG))


def pytest_configure(config: pytest.Config) -> None:
    from tests._abiforge_pytest import apply_pytest_options
    from tests.pytest_marker_prefilter import NamesItsMarkers, share_trees

    config.pluginmanager.register(NamesItsMarkers())

    share_trees(config)
    if spec := config.getoption(partition.OPTION):
        if config.getoption("--shard"):
            raise pytest.UsageError(
                f"{partition.OPTION} and --shard cannot be combined"
            )
        try:
            _, total = partition.parse_partition(spec)
        except ValueError as exc:
            raise pytest.UsageError(str(exc)) from exc
        if weights := config.getoption("--shard-weights"):
            config.stash[_COLLECTION_ASSIGNMENT] = partition.weighted_assignment(
                config.rootpath, Path(weights), total
            )

    _keep_mutmut_stats_out_of_child_processes()
    _make_git_hermetic()
    _materialize_generated_skill_trees()
    apply_pytest_options(config)
    # Last, so the server inherits the environment set above. Workers use the
    # controller's.
    if os.environ.get("ABICHECK_WARM_CLI") and not hasattr(config, "workerinput"):
        from abiforge.checkers import warm_cli

        config.add_cleanup(warm_cli.start())
    config.addinivalue_line(
        "markers",
        "sparse_matrix(axes=, sample=, offset=, full_only=): how "
        "ABICHECK_TEST_MATRIX=sparse thins this test (tests/pytest_sparse_matrix.py)",
    )
    config.addinivalue_line(
        "markers",
        "integration: requires platform-specific compiler (gcc/g++ on Linux, clang on macOS, MinGW gcc on Windows)",
    )
    config.addinivalue_line(
        "markers",
        "abicc: requires abi-compliance-checker + gcc/g++ — ABICC parity tests",
    )
    config.addinivalue_line(
        "markers",
        "golden: golden-output regression test (use --update-goldens to refresh)",
    )
    config.addinivalue_line(
        "markers",
        "slow: marks tests as slow (deselect with '-m \"not slow\"')",
    )
    config.addinivalue_line(
        "markers",
        "msvc: requires the MSVC toolchain (cl.exe) — Windows PDB end-to-end tests",
    )


def _integration_skip_reason() -> str | None:
    """Return a skip reason if integration tests cannot run, or None if they can.

    Platform-specific requirements:
    - Linux: castxml + gcc + g++ (ELF integration tests)
    - macOS: clang (Mach-O integration tests; ships with Xcode CLT)
    - Windows: gcc from MinGW (PE/DLL integration tests)
    """
    if sys.platform == "darwin":
        if shutil.which("clang") is None:
            return "clang not found in PATH (required for macOS integration tests)"
        return None

    if sys.platform == "win32":
        if shutil.which("gcc") is None:
            return (
                "gcc (MinGW) not found in PATH (required for Windows integration tests)"
            )
        return None

    # Linux / other Unix: require castxml + gcc + g++ for ELF tests
    missing = [t for t in ("castxml", "gcc", "g++") if shutil.which(t) is None]
    if missing:
        return f"Required tools not found: {', '.join(missing)}"
    return None


# Marker → external tool that must be on PATH for that marker's tests to run.
# Add a row here to gate a new marker on tool availability — no copy-paste loop.
_MARKER_REQUIRED_TOOL: dict[str, str] = {
    "abicc": "abi-compliance-checker",
    "msvc": "cl",  # MSVC compiler driver (set up by the MSVC dev environment)
}


@pytest.hookimpl(trylast=True)
def pytest_collection_modifyitems(config: pytest.Config, items: list) -> None:
    _apply_mutmut_hypothesis_settings(items)
    _apply_sparse_matrix(config, items)
    # trylast: shard what survives `-m`/`-k` deselection, so each shard's
    # share is balanced over the tests that will actually run.
    _apply_shard(config, items)

    reason = _integration_skip_reason()
    if reason:
        skip = pytest.mark.skip(reason=reason)
        for item in items:
            if "integration" in item.keywords:
                item.add_marker(skip)

    for marker, tool in _MARKER_REQUIRED_TOOL.items():
        if shutil.which(tool) is not None:
            continue
        skip = pytest.mark.skip(reason=f"{tool} not found in PATH")
        for item in items:
            if marker in item.keywords:
                item.add_marker(skip)


def _apply_sparse_matrix(config: pytest.Config, items: list) -> None:
    from tests import pytest_pr_slice, pytest_sparse_matrix as sparse

    try:
        dropped = sparse.deselect(items) if sparse.enabled() else set()
        dropped |= pytest_pr_slice.deselect(
            [item for item in items if item.nodeid not in dropped]
        )
    except ValueError as exc:
        raise pytest.UsageError(str(exc)) from exc
    if dropped:
        config.hook.pytest_deselected(items=[i for i in items if i.nodeid in dropped])
        items[:] = [item for item in items if item.nodeid not in dropped]


def _apply_shard(config: pytest.Config, items: list) -> None:
    spec = config.getoption("--shard")
    if not spec:
        return
    from tests.pytest_shards import load_weights, parse_shard, select

    try:
        index, total = parse_shard(spec)
    except ValueError as exc:
        raise pytest.UsageError(str(exc)) from exc
    weights_path = config.getoption("--shard-weights")
    weights = load_weights(Path(weights_path)) if weights_path else load_weights()
    keep = select((item.nodeid for item in items), index, total, weights)
    deselected = [item for item in items if item.nodeid not in keep]
    if deselected:
        config.hook.pytest_deselected(items=deselected)
        items[:] = [item for item in items if item.nodeid in keep]


@pytest.fixture
def update_goldens(request: pytest.FixtureRequest) -> bool:
    """True when --update-goldens flag is passed."""
    return bool(request.config.getoption("--update-goldens"))


# ---------------------------------------------------------------------------
# Silent-skip guard
# ---------------------------------------------------------------------------
#
# Marker-gated lanes (abicc / libabigail / integration / msvc) self-skip when
# their external tool is missing — correct locally, but dangerous in CI: if the
# tool silently fails to install, every test in the lane skips and the lane goes
# *green with zero work done*. To close that hole, a lane can export
# ``ABICHECK_MIN_EXECUTED=<n>``; the session then fails unless at least <n>
# tests actually reached their call phase (passed or failed — skips don't count).

_EXECUTED_TESTS = 0

# Optional per-phase duration capture for test-time tracking. When
# ``ABICHECK_DURATIONS_JSON`` is set, every (nodeid, phase, duration) tuple is
# collected and written out at session end (see pytest_sessionfinish). Under
# xdist the controller receives every worker's forwarded reports, so it alone
# holds the complete picture — workers don't write. Zero cost when the env var
# is unset.
_PHASE_DURATIONS: list[dict[str, object]] = []


def pytest_runtest_logreport(report: pytest.TestReport) -> None:
    """Count tests that actually executed, and (optionally) record durations."""
    global _EXECUTED_TESTS
    if report.when == "call" and report.outcome in ("passed", "failed"):
        _EXECUTED_TESTS += 1
    if os.environ.get("ABICHECK_DURATIONS_JSON"):
        _PHASE_DURATIONS.append(
            {
                "nodeid": report.nodeid,
                "when": report.when,
                "duration": float(report.duration),
            }
        )


def pytest_sessionfinish(session: pytest.Session, exitstatus: int) -> None:
    """Fail the session if fewer tests ran than ``ABICHECK_MIN_EXECUTED`` demands.

    Skipped on xdist workers (the controller aggregates every worker's reports
    and is the one that owns the final exit status).
    """
    is_worker = hasattr(session.config, "workerinput")

    # Test-time tracking: write the captured per-phase durations once, from the
    # controller (it has aggregated every worker's reports under xdist). The CI
    # job renders the slowest entries into the run summary and uploads the file
    # as an artifact for trend tracking.
    durations_path = os.environ.get("ABICHECK_DURATIONS_JSON")
    if durations_path and not is_worker:
        try:
            Path(durations_path).write_text(
                json.dumps(_PHASE_DURATIONS), encoding="utf-8"
            )
        except OSError:
            pass

    if is_worker:
        return  # this is an xdist worker; let the controller decide
    raw = os.environ.get("ABICHECK_MIN_EXECUTED")
    if not raw:
        return
    try:
        minimum = int(raw)
    except ValueError:
        return
    if _EXECUTED_TESTS < minimum:
        session.exitstatus = 1
        reporter = session.config.pluginmanager.get_plugin("terminalreporter")
        msg = (
            f"ABICHECK_MIN_EXECUTED={minimum} but only {_EXECUTED_TESTS} test(s) "
            "actually ran — the lane's external tool likely failed to install "
            "(tests silently skipped). Treating as a CI failure."
        )
        if reporter is not None:
            reporter.write_line("")
            reporter.write_line(msg, red=True, bold=True)
        else:  # pragma: no cover - terminalreporter always present in practice
            print(msg)


# Must stay below pytest-timeout's per-test 600s (pyproject.toml), which
# counts session-fixture setup in the first test that requests it; the
# lock waiters below add their slack on top of this and must fit too.
_CMAKE_CONFIGURE_TIMEOUT_S = 420
_CMAKE_LOCK_WAIT_S = _CMAKE_CONFIGURE_TIMEOUT_S + 60


def _cmake_configure_once(build_dir: Path) -> bool:
    """Run cmake configure into *build_dir*.  Returns True on success."""
    # The CMake project root is catalog/ (catalog/CMakeLists.txt globs
    # cases/case*), not examples/ -- Phase 4 of the examples/catalog split.
    catalog_dir = Path(__file__).parent.parent / "catalog"
    cmake = shutil.which("cmake")
    if not cmake:
        return False
    try:
        r = subprocess.run(
            [
                cmake,
                "-S",
                str(catalog_dir),
                "-B",
                str(build_dir),
                "-DCMAKE_BUILD_TYPE=Debug",
            ],
            capture_output=True,
            text=True,
            # The catalog has hundreds of cases; a Visual Studio-generator
            # configure on a slow Windows runner exceeded 120s, and the
            # per-test fallback that followed blew MSBuild's MAX_PATH budget
            # (FTK1011) under deep pytest tmp dirs.
            timeout=_CMAKE_CONFIGURE_TIMEOUT_S,
        )
    except subprocess.TimeoutExpired:
        return False
    return r.returncode == 0


@pytest.fixture(scope="session")
def shared_cmake_build_dir(tmp_path_factory: pytest.TempPathFactory) -> Path | None:
    """Session-scoped CMake build directory for integration tests.

    Configures the catalog/ CMakeLists.txt **once** per session so that
    individual tests only need to run ``cmake --build`` for their specific
    targets.  On Windows this avoids ~30 redundant cmake-configure passes
    (each one re-parses all 63 example CMakeLists).

    When running under pytest-xdist, a file lock ensures only the first
    worker runs the expensive cmake configure; other workers wait and
    reuse the same build directory.
    """
    catalog_dir = Path(__file__).parent.parent / "catalog"
    cmake_lists = catalog_dir / "CMakeLists.txt"
    cmake = shutil.which("cmake")

    if not cmake or not cmake_lists.exists():
        return None

    # Under pytest-xdist, share a single build dir across all workers
    is_xdist = os.environ.get("PYTEST_XDIST_WORKER") is not None

    if is_xdist and filelock is not None:
        # All workers share the same root tmp dir; use a fixed name
        root_tmp = tmp_path_factory.getbasetemp().parent
        build_dir = root_tmp / "cmake_shared_build"
        lock_path = root_tmp / "cmake_shared_build.lock"
        done_flag = root_tmp / "cmake_shared_build.done"
        fail_flag = root_tmp / "cmake_shared_build.fail"

        try:
            with filelock.FileLock(str(lock_path), timeout=_CMAKE_LOCK_WAIT_S):
                if fail_flag.exists():
                    return None
                if not done_flag.exists():
                    build_dir.mkdir(exist_ok=True)
                    if _cmake_configure_once(build_dir):
                        done_flag.write_text("ok")
                    else:
                        fail_flag.write_text("fail")
                        return None
        except filelock.Timeout:
            return None

        return build_dir

    # Sequential execution: one configure per session
    build_dir = tmp_path_factory.mktemp("cmake_build")
    if not _cmake_configure_once(build_dir):
        return None

    return build_dir


@pytest.fixture
def compile_db(tmp_path: Path) -> Path:
    """A minimal ``compile_commands.json`` supplying L3 build metadata (no compiler).

    Shared across scan tests: lets a pinned deep level collect L3 so auto-strict
    (ADR-037 D5 — a pinned depth with no source input is an error) does not fire in
    tests whose intent is level reporting / seed resolution, not collection.
    """
    src = tmp_path / "u.c"
    src.write_text("int u(void){return 0;}\n", encoding="utf-8")
    cdb = tmp_path / "compile_commands.json"
    cdb.write_text(
        json.dumps(
            [{"directory": str(tmp_path), "file": str(src), "command": "cc -c u.c"}]
        ),
        encoding="utf-8",
    )
    return cdb


# A real CMake C++ library (source tree + compiled .so), shared by the scan-level
# integration suite — kept here per the "fixtures live in conftest.py" convention
# so future source-scan integration tests can reuse it. Builds once per session;
# only instantiated when a test requests it (no cost to other tests).
_CMAKE_CXX_FOO_H = """\
#ifndef FOO_H
#define FOO_H
namespace foo {
class Widget {
public:
  Widget();
  int value() const;
  void set_value(int v);
private:
  int v_;
};
int add(int a, int b);
}
#endif
"""

_CMAKE_CXX_FOO_CPP = """\
#include "foo.h"
namespace foo {
Widget::Widget() : v_(0) {}
int Widget::value() const { return v_; }
void Widget::set_value(int v) { v_ = v; }
int add(int a, int b) { return a + b; }
}
"""

_CMAKE_CXX_CMAKELISTS = """\
cmake_minimum_required(VERSION 3.10)
project(foo CXX)
add_library(foo SHARED foo.cpp)
target_include_directories(foo PUBLIC ${CMAKE_CURRENT_SOURCE_DIR}/include)
set_target_properties(foo PROPERTIES VERSION 1.0.0 SOVERSION 1)
"""


@pytest.fixture(scope="session")
def cmake_cxx_project(tmp_path_factory: pytest.TempPathFactory) -> Path:
    """A real CMake C++ library: source tree (CMakeLists + public header) plus a
    compiled ELF ``.so``. The compile DB is intentionally *absent* so scans over it
    exercise the zero-config cmake inference path. Requires gcc/g++."""
    root = tmp_path_factory.mktemp("cmake_cxx_project")
    (root / "include").mkdir()
    (root / "include" / "foo.h").write_text(_CMAKE_CXX_FOO_H, encoding="utf-8")
    (root / "foo.cpp").write_text(_CMAKE_CXX_FOO_CPP, encoding="utf-8")
    (root / "CMakeLists.txt").write_text(_CMAKE_CXX_CMAKELISTS, encoding="utf-8")
    so = root / "libfoo.so.1.0.0"
    subprocess.run(
        [
            "g++",
            "-shared",
            "-fPIC",
            f"-I{root / 'include'}",
            "-o",
            str(so),
            str(root / "foo.cpp"),
        ],
        check=True,
        capture_output=True,
    )
    (root / "libfoo.so").symlink_to(so.name)
    return root
