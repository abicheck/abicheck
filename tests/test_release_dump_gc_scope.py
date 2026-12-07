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

"""A release ``dump --bundle-facts-out`` holds the profile's collector
setting over its release-level work, not only inside each member's dump."""

from __future__ import annotations

import gc
from pathlib import Path
from types import SimpleNamespace

import pytest

from abicheck.model.performance import (
    parse_performance_profile,
    performance_profile_scope,
)
from abicheck.storage import acyclic_json
from abicheck.workflows import (
    no_baseline_set,
    release_bundle,
    release_public_surface,
    release_stored_inventory,
)
from abicheck.workflows.release_bundle_facts_dump import (
    ReleaseBundleFactsDumpRequest,
    dump_release_bundle_facts,
)


@pytest.mark.parametrize("profile", ["balanced", "low-memory"])
@pytest.mark.parametrize("raises", [False, True])
def test_release_level_work_runs_under_the_profile_collector_setting(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, profile: str, raises: bool
) -> None:
    monkeypatch.setattr(acyclic_json, "_gil_enabled", lambda: True)
    prior = gc.get_threshold()
    expected = acyclic_json.RELAXED_GC_THRESHOLDS if profile == "balanced" else prior
    observed: dict[str, tuple[int, ...]] = {}
    lib = tmp_path / "libx.so"
    side = SimpleNamespace(
        members={"libx.so": lib},
        headers=(),
        includes=(),
        debug_dir=None,
        unclassified=(),
    )
    plan = SimpleNamespace(side=side, warnings=())
    monkeypatch.setattr(
        no_baseline_set, "resolve_no_baseline_set_plan", lambda *a, **k: plan
    )
    monkeypatch.setattr(no_baseline_set, "cleanup_no_baseline_set_plan", lambda p: None)
    monkeypatch.setattr(
        release_stored_inventory, "stored_side_degraded_members", lambda *a, **k: {}
    )

    def surface(*args: object, **kwargs: object) -> object:
        observed["surface"] = gc.get_threshold()
        return SimpleNamespace(old_surface=None)

    def write(*args: object, **kwargs: object) -> None:
        observed["write"] = gc.get_threshold()
        if raises:
            raise RuntimeError("write failed")

    monkeypatch.setattr(
        release_public_surface, "reconcile_release_public_surface", surface
    )
    monkeypatch.setattr(release_bundle, "write_bundle_facts_out", write)
    monkeypatch.setattr(release_bundle, "resolve_bundle_manifest", lambda *a, **k: None)
    request = ReleaseBundleFactsDumpRequest(
        operand=tmp_path, output=tmp_path / "o.json"
    )
    with performance_profile_scope(parse_performance_profile(profile)):
        if raises:
            with pytest.raises(RuntimeError, match="write failed"):
                dump_release_bundle_facts(request)
        else:
            dump_release_bundle_facts(request)
    assert observed == {"surface": expected, "write": expected}
    assert gc.get_threshold() == prior
