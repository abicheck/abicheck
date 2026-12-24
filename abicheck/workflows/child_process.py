# Copyright 2026 Nikolay Petrov
# SPDX-License-Identifier: Apache-2.0
"""The command that starts abicheck again as an isolated child process.

``-I`` keeps the working directory and ``PYTHON*`` variables from shadowing the
installed package, but it also drops the per-user ``site-packages``. When
abicheck lives there (``pip install --user``, or pip's fallback for a
non-writable system Python), a plain ``-I -m abicheck`` child cannot import it.
"""

from __future__ import annotations

import site
import sys

__all__ = ["abicheck_child_command"]

#: Restores the one directory ``-I`` removed, then runs ``python -m abicheck``.
_WITH_USER_SITE = (
    "import runpy, site, sys; site.addsitedir(sys.argv.pop(1)); "
    "runpy.run_module('abicheck', run_name='__main__', alter_sys=True)"
)


def abicheck_child_command() -> list[str]:
    """``argv`` prefix for an isolated ``abicheck`` using this interpreter."""
    if site.ENABLE_USER_SITE:
        user_site = site.getusersitepackages()
        if user_site in sys.path:
            return [sys.executable, "-I", "-c", _WITH_USER_SITE, user_site]
    return [sys.executable, "-I", "-m", "abicheck"]
