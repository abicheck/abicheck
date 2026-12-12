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

"""The naming grammar of versioned vendored include roots.

A library that vendors a header-only dependency often installs it under a
versioned directory next to its own headers::

    include/
    ├── svs/...                  # the library's own headers
    └── eve-2023.2.15/eve/...    # a vendored dependency

:func:`vendored_root_name` gives such a root its version-free name, so a
dependency upgrade (``eve-2023`` -> ``eve-2024``) reads as the same root.
Finding the roots on disk is ``extract.vendored_include_roots``'s job.
"""

from __future__ import annotations

import re
from pathlib import Path

__all__ = ["INCLUDE_ROOT_NAMES", "is_versioned_root_name", "vendored_root_name"]

#: Directory names header parsing treats as an include root (``include/``).
INCLUDE_ROOT_NAMES = frozenset({"include", "inc"})

# `<name>-<version>`, the version starting with a digit: `eve-2023.2.15`,
# `boost-1.84`, `fmt-10`. The name may itself contain hyphens.
_VERSIONED_DIR = re.compile(r"^(?P<name>.+?)-(?P<version>\d[\w.+-]*)$")


def is_versioned_root_name(name: str) -> bool:
    """Whether a directory *name* spells ``<name>-<version>``."""
    return _VERSIONED_DIR.match(name) is not None


def vendored_root_name(directory: Path) -> str:
    """*directory*'s name without a trailing ``-<version>`` suffix."""
    match = _VERSIONED_DIR.match(directory.name)
    return match.group("name") if match else directory.name
