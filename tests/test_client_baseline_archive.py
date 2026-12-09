# SPDX-License-Identifier: Apache-2.0
import hashlib
import json
from pathlib import Path
from zipfile import ZipFile

import pytest

from abicheck.errors import SnapshotError
from abicheck.model import AbiSnapshot, Variable
from abicheck.model.bundle_facts import BUNDLE_FACTS_SCHEMA_VERSION
from abicheck.serialization import load_bundle_facts, snapshot_to_dict, snapshot_to_json
from abicheck.storage.bundle_archive import BundleArchiveReader, BundleArchiveWriter
from abicheck.storage.bundle_facts_archive import BUNDLE_ARCHIVE_SCHEMA_VERSION
from abicheck.storage.bundle_facts_validation import BUNDLE_ARCHIVE_ARTIFACT_TYPE
from abicheck.storage.client_baseline_archive import (
    pack_client_baselines,
    stage_client_baseline,
)


def _snapshot(name: str, version: str) -> AbiSnapshot:
    return AbiSnapshot(
        library=name,
        version=version,
        variables=[Variable(name="setting", mangled="setting", type="int")],
    )


def _declarations_digest(snapshot: AbiSnapshot) -> str:
    declarations = json.loads(snapshot_to_json(snapshot))["sections"]["declarations"]
    return hashlib.sha256(
        json.dumps(declarations, separators=(",", ":")).encode("ascii")
    ).hexdigest()


def _baseline(path: Path, names: tuple[str, ...], *, version: str) -> None:
    with BundleArchiveWriter(path) as writer:
        libraries = {}
        for name in names:
            snapshot = _snapshot(name, version)
            libraries[name] = writer.put_blob(snapshot_to_json(snapshot).encode())
        writer.write_manifest(
            {
                "artifact_type": BUNDLE_ARCHIVE_ARTIFACT_TYPE,
                "schema_version": BUNDLE_ARCHIVE_SCHEMA_VERSION,
                "bundle_facts_schema_version": BUNDLE_FACTS_SCHEMA_VERSION,
                "library_blobs": libraries,
                "variant_fingerprint": path.stem,
                "inventory_complete": True,
            }
        )


def test_pack_shares_sections_and_stages_only_the_selected_profile(
    tmp_path, monkeypatch
):
    first, second = (tmp_path / name for name in ("clang.zip", "gcc.zip"))
    _baseline(first, ("libshared.so",), version="1")
    _baseline(second, ("libshared.so", "libgcc.so"), version="2")
    archive = tmp_path / "release.zip"
    pack_client_baselines(archive, [first, second])

    with BundleArchiveReader.open(archive) as reader:
        index = reader.read_manifest()
        profiles, recipes = index["profiles"], index["recipes"]
        lhs = profiles[first.name]["library_blobs"]["libshared.so"]
        rhs = profiles[second.name]["library_blobs"]["libshared.so"]
        assert lhs != rhs
        shared = _declarations_digest(_snapshot("libshared.so", "1"))
        assert shared in set(recipes[lhs]) & set(recipes[rhs])
        assert sum(len(frames) for frames in recipes.values()) > len(
            {frame for frames in recipes.values() for frame in frames}
        )
        touched = []
        read_stored = reader.read_stored_blob

        def observe(digest, **kwargs):
            touched.append(digest)
            return read_stored(digest, **kwargs)

        def unexpected_decode(*_args, **_kwargs):
            pytest.fail("staging should copy compressed frames")

        monkeypatch.setattr(reader, "read_stored_blob", observe)
        monkeypatch.setattr(reader, "read_blob", unexpected_decode)
        chosen = tmp_path / "selected.zip"
        stage_client_baseline(reader, archive, first.name, chosen)
        assert touched == recipes[lhs]
    actual, expected = load_bundle_facts(chosen), load_bundle_facts(first)
    assert actual.inventory_complete is expected.inventory_complete is True
    assert actual.variant_fingerprint == expected.variant_fingerprint
    assert {
        name: snapshot_to_dict(snap)
        for name, snap in actual.per_library_snapshots.items()
    } == {
        name: snapshot_to_dict(snap)
        for name, snap in expected.per_library_snapshots.items()
    }

    other = tmp_path / "other.zip"
    pack_client_baselines(other, [second, first])
    assert archive.read_bytes() == other.read_bytes()


def test_staged_bundle_rejects_a_reordered_recipe(tmp_path):
    source = tmp_path / "clang.zip"
    _baseline(source, ("lib.so",), version="1")
    packed = tmp_path / "original.zip"
    pack_client_baselines(packed, [source])
    wrong = tmp_path / "wrong.zip"
    with ZipFile(packed) as original, ZipFile(wrong, "w") as archive:
        index = json.loads(original.read("manifest.json"))
        digest = index["profiles"][source.name]["library_blobs"]["lib.so"]
        index["recipes"][digest].reverse()
        for item in original.infolist():
            if item.filename != "manifest.json":
                archive.writestr(item, original.read(item))
        archive.writestr("manifest.json", json.dumps(index))
    staged = tmp_path / "staged.zip"
    with BundleArchiveReader.open(wrong) as reader:
        stage_client_baseline(reader, wrong, source.name, staged)
    with pytest.raises(SnapshotError, match="hashing"):
        load_bundle_facts(staged)


def test_pack_enforces_the_index_budget_before_publishing(tmp_path, monkeypatch):
    from abicheck.storage import client_baseline_archive

    source = tmp_path / "clang.zip"
    _baseline(source, ("lib.so",), version="1")
    target = tmp_path / "published.zip"
    target.write_bytes(b"previous release")
    monkeypatch.setattr(
        client_baseline_archive, "DEFAULT_MAX_MANIFEST_JSON_CONTAINER_NODES", 1
    )
    with pytest.raises(SnapshotError, match="client baseline index"):
        pack_client_baselines(target, [source])
    assert target.read_bytes() == b"previous release"
