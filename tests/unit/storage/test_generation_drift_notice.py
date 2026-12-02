"""ADR-062 D2: a stored package's extractor/resolver generation drift is
reported by the run that loads it -- never refused, never an exit-code change.

Bug class: a reader that never states its own generations makes
``check_reader_compatibility``'s ``semantics_differ`` unreachable, so a
package produced under older resolution semantics read as today's answer.
The oracle is the literal notice text each {axis} x {state} must produce,
written out here rather than derived from the implementation's helpers.
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest
from click.testing import CliRunner

from abicheck.storage import generation_ledger, reader_compatibility
from abicheck.storage.storage_versions import StorageVersions
from tests._generation_axis_patch import patch_generation_axis

READER = 5

#: state -> (stated package generation, whether a notice is expected)
STATES: dict[str, tuple[int, bool]] = {
    "same": (READER, False),
    "older": (READER - 1, True),
    "newer": (READER + 1, True),
    "unrecorded": (0, False),
}


def _expected_reason(axis: str, stated: int) -> str:
    return (
        f"package was produced under different {axis} semantics "
        f"({axis} {stated} vs this build's {READER}); "
        "derived results may differ from the original producer's"
    )


@pytest.fixture
def reader_at_five(monkeypatch: pytest.MonkeyPatch) -> None:
    patch_generation_axis(monkeypatch, "EXTRACTOR_GENERATION", READER)
    patch_generation_axis(monkeypatch, "RESOLVER_GENERATION", READER)


@pytest.mark.parametrize("axis", ["extractor", "resolver"])
@pytest.mark.parametrize("state", sorted(STATES))
def test_reader_reports_drift_per_axis_and_state(
    reader_at_five: None, axis: str, state: str
) -> None:
    stated, drifts = STATES[state]
    other = "resolver" if axis == "extractor" else "extractor"
    versions = StorageVersions(
        **{f"{axis}_generation": stated, f"{other}_generation": READER}
    )

    result = reader_compatibility.reader_generation_compatibility(versions)

    assert result.readable
    assert result.semantics_differ is drifts
    assert result.reason == (_expected_reason(axis, stated) if drifts else "")


# --- end to end: writer stamps, reader loads, report carries the notice -------


def _write_package(root: Path, *, ret: str) -> Path:
    from abicheck.model import AbiSnapshot, Function, Visibility
    from abicheck.project_snapshot_legacy import write_legacy_snapshot_package
    from abicheck.serialization import SCHEMA_VERSION

    snap = AbiSnapshot(
        library="libone.so",
        version="1",
        functions=[
            Function(
                name="f", mangled="_Z1fv", return_type=ret, visibility=Visibility.PUBLIC
            )
        ],
    )
    write_legacy_snapshot_package(
        snap,
        root,
        artifact_id="libone.so",
        max_known_schema_version=SCHEMA_VERSION,
        # Stands in for a fresh dump: these facts were extracted now.
        generations=generation_ledger.this_build_generations(),
    )
    return root


def _set_generation(root: Path, axis: str, value: int | None) -> None:
    manifest = root / "manifest.json"
    data = json.loads(manifest.read_text())
    if value is None:
        data["versions"].pop(f"{axis}_generation", None)
    else:
        data["versions"][f"{axis}_generation"] = value
    manifest.write_text(json.dumps(data))


def _compare(old: Path, new: Path) -> tuple[int, dict]:
    from abicheck.cli import main

    out = old.parent / "report.json"
    result = CliRunner().invoke(
        main, ["compare", str(old), str(new), "-o", f"json={out}"]
    )
    return result.exit_code, json.loads(out.read_text())


def test_writer_stamps_this_builds_generations(tmp_path: Path) -> None:
    root = _write_package(tmp_path / "pkg", ret="int")
    stored = json.loads((root / "manifest.json").read_text())["versions"]
    assert stored["extractor_generation"] == generation_ledger.EXTRACTOR_GENERATION >= 1
    assert stored["resolver_generation"] == generation_ledger.RESOLVER_GENERATION >= 1


@pytest.mark.parametrize("axis", ["extractor", "resolver"])
@pytest.mark.parametrize("state", ["same", "older", "newer", "unrecorded"])
@pytest.mark.parametrize("ret", ["int", "long"])  # clean and breaking pair
def test_compare_report_carries_the_notice_without_moving_the_exit_code(
    tmp_path: Path, axis: str, state: str, ret: str
) -> None:
    current = getattr(generation_ledger, f"{axis.upper()}_GENERATION")
    old = _write_package(tmp_path / "old", ret="int")
    new = _write_package(tmp_path / "new", ret=ret)
    baseline_exit, baseline = _compare(old, new)
    stated, reader = current, current
    with pytest.MonkeyPatch.context() as mp:
        if state == "older":
            # The current generation may be 1, so "older" raises the reader
            # rather than lowering the package to the unstated 0.
            reader = current + 1
            patch_generation_axis(mp, f"{axis.upper()}_GENERATION", reader)
            _set_generation(new, axis, reader)  # only the old side drifts
        elif state == "newer":
            stated = current + 1
            _set_generation(old, axis, stated)
        elif state == "unrecorded":
            _set_generation(old, axis, None)
        exit_code, report = _compare(old, new)

    notices = [
        w for w in report.get("coverage_warnings", []) if axis in w and "semantics" in w
    ]
    if state in ("same", "unrecorded"):
        assert notices == []
    else:
        assert notices == [
            f"old side: stored package '{old}': package was produced under "
            f"different {axis} semantics ({axis} {stated} vs this build's "
            f"{reader}); derived results may differ from the original producer's"
        ]
    # Informational only: verdict and exit code are the no-notice run's.
    assert exit_code == baseline_exit
    assert report["verdict"] == baseline["verdict"]


# --- importers never claim an imported document's facts as this build's -----


def _legacy_doc() -> dict:
    from abicheck.model import AbiSnapshot
    from abicheck.serialization import snapshot_to_dict

    return snapshot_to_dict(AbiSnapshot(library="libone.so", version="1"))


def _import_v1(generations):  # type: ignore[no-untyped-def]
    from abicheck.serialization import SCHEMA_VERSION
    from abicheck.storage import InMemoryObjectStore, import_legacy_snapshot

    return import_legacy_snapshot(
        _legacy_doc(),
        store=InMemoryObjectStore(),
        artifact_id="libone.so",
        max_known_schema_version=SCHEMA_VERSION,
        generations=generations,
    )


def _import_bundle(generations):  # type: ignore[no-untyped-def]
    from abicheck.serialization import SCHEMA_VERSION
    from abicheck.storage import InMemoryObjectStore
    from abicheck.storage.import_bundle_facts import import_bundle_facts

    return import_bundle_facts(
        {"per_library_snapshots": {"libone.so": _legacy_doc()}},
        store=InMemoryObjectStore(),
        max_known_schema_version=SCHEMA_VERSION,
        generations=generations,
    )


def _import_baseline(generations):  # type: ignore[no-untyped-def]
    from abicheck.serialization import SCHEMA_VERSION
    from abicheck.storage import InMemoryObjectStore, import_baseline_set

    return import_baseline_set(
        {"manifest_version": 1, "artifacts": [{"library": "libone.so"}]},
        {"libone.so": _legacy_doc()},
        store=InMemoryObjectStore(),
        max_known_schema_version=SCHEMA_VERSION,
        generations=generations,
    )


@pytest.mark.parametrize("importer", [_import_v1, _import_bundle, _import_baseline])
@pytest.mark.parametrize("source", [None, (3, 7, 0), "this_build"])
def test_importers_stamp_the_producers_generations_not_this_builds(
    reader_at_five: None, importer, source
) -> None:  # type: ignore[no-untyped-def]
    generations = (
        generation_ledger.this_build_generations() if source == "this_build" else source
    )
    versions = importer(generations).versions
    expected = {
        None: (0, 0),
        (3, 7, 0): (3, 7),
        "this_build": (READER, READER),
    }[source if source is None or source == "this_build" else (3, 7, 0)]
    assert (versions.extractor_generation, versions.resolver_generation) == expected
    # Unknown provenance is never reported as drift against this build.
    drift = reader_compatibility.reader_generation_compatibility(
        versions
    ).semantics_differ
    assert drift is (source == (3, 7, 0))
