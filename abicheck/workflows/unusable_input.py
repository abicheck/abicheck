# Copyright 2026 Nikolay Petrov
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

"""Name a supplied file that does not decode as unusable input, in one place.

Every reader below this boundary (JSON, zstd, zip, section decoders) reports
damage in its own exception type, so an operand's loader wraps the read rather
than each reader learning which of its callers holds a user's operand.
"""

from __future__ import annotations

from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path
from typing import TYPE_CHECKING

from ..errors import MalformedSnapshotError, SnapshotError, UnusableInputError

if TYPE_CHECKING:
    from ..model.bundle_facts import BundleFacts

__all__ = ["load_bundle_facts_operand", "reading_supplied_file"]


@contextmanager
def reading_supplied_file(context: str = "") -> Iterator[None]:
    """Re-raise a failed read of a user's file as :class:`UnusableInputError`.

    *context* names the file for a decoder message that does not. A document
    of the wrong shape stays a ``TypeError``/``ValueError`` as well
    (:class:`MalformedSnapshotError`), the "malformed package" signal typed
    callers catch.
    """
    try:
        yield
    except (TypeError, ValueError, KeyError) as exc:
        raise MalformedSnapshotError(f"{context}{exc}") from exc
    except OSError as exc:
        raise UnusableInputError(f"{context}{exc}") from exc
    except UnusableInputError:
        raise
    except SnapshotError as exc:
        raise UnusableInputError(str(exc)) from exc


def load_bundle_facts_operand(
    path: Path, *, max_json_object_nodes: int | None = None
) -> BundleFacts:
    """Load a stored ``BundleFacts`` operand of a comparison."""
    from ..serialization import load_bundle_facts

    with reading_supplied_file(f"Failed to load bundle facts '{path}': "):
        return load_bundle_facts(path, max_json_object_nodes=max_json_object_nodes)
