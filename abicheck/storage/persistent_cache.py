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
"""Whether anything abicheck caches outlives the run, and where it is kept.

By default nothing does (ADR-100): most scans run once, and a run that
nobody repeats pays for storing a parse and gains nothing. The two halves of
one run still hand each other the AST through a file, in a directory that is
removed with the process, and no key hashes the content of an include root.
``ABICHECK_PERSISTENT_CACHE=1`` keeps the files in the user's cache directory
instead, where a later run of the same inputs reads them again.
"""

from __future__ import annotations

import os
from pathlib import Path

from .scratch_dir import process_scratch_dir

__all__ = [
    "PERSISTENT_CACHE_ENV",
    "cache_outlives_process",
    "persistent_cache_enabled",
    "run_cache_base",
    "shared_cache_dir",
]

PERSISTENT_CACHE_ENV = "ABICHECK_PERSISTENT_CACHE"


def persistent_cache_enabled() -> bool:
    """``ABICHECK_PERSISTENT_CACHE`` (default off)."""
    raw = os.environ.get(PERSISTENT_CACHE_ENV, "")
    return raw.strip().lower() in {"1", "true", "yes", "on"}


def shared_cache_dir() -> Path | None:
    """``ABICHECK_TEMPORARY_SNAPSHOT_DIR``: a directory that several processes
    share, named by the user or by a command that starts others."""
    named = os.environ.get("ABICHECK_TEMPORARY_SNAPSHOT_DIR")
    return Path(named) if named else None


def cache_outlives_process() -> bool:
    """Whether another process may read what this one stores, so that a key
    has to name content and a lookup can find something."""
    return persistent_cache_enabled() or shared_cache_dir() is not None


def run_cache_base() -> Path | None:
    """The directory that replaces the user's cache directory for this run,
    or ``None`` when the cache persists. Forked sides share their parent's;
    the commands of a client matrix share the directory they were given."""
    if persistent_cache_enabled():
        return None
    return shared_cache_dir() or process_scratch_dir() / "cache"
