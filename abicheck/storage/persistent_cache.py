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

A parse is cached twice over: the two halves of one run hand each other the
AST through a file, and a later run of the same inputs reads that file again.
``ABICHECK_PERSISTENT_CACHE=0`` keeps the first and drops the second: the
files go to a directory that is removed with the process, and no key hashes
the content of an include root, which a run that reads nothing back pays for
in full.
"""

from __future__ import annotations

import os
from pathlib import Path

from .scratch_dir import process_scratch_dir

__all__ = ["PERSISTENT_CACHE_ENV", "persistent_cache_enabled", "run_cache_base"]

PERSISTENT_CACHE_ENV = "ABICHECK_PERSISTENT_CACHE"


def persistent_cache_enabled() -> bool:
    """``ABICHECK_PERSISTENT_CACHE`` (default on)."""
    raw = os.environ.get(PERSISTENT_CACHE_ENV, "")
    return raw.strip().lower() not in {"0", "false", "no", "off"}


def run_cache_base() -> Path | None:
    """The directory that replaces the user's cache directory for this run,
    or ``None`` when the cache persists. Forked sides share their parent's."""
    if persistent_cache_enabled():
        return None
    return process_scratch_dir() / "cache"
