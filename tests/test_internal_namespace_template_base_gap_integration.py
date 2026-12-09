"""Canary for the known gap "an exported instantiation of an internal-namespace
base of a public class template is out of contract".

Shape (taken from oneDAL's ``kmeans::descriptor<...>`` /
``kmeans::detail::v1::descriptor_base<Task>``): a public class template
derives from a class template declared in a ``detail::`` namespace. The public
template's members are inline and call the base's out-of-line members, which
the library exports only as an explicit instantiation. A consumer built
against the old header therefore links against the base's exported
instantiation. Retyping one of those members breaks that consumer (verified:
``symbol lookup error``), so the correct answer is an ABI break.

Oracle: the consumer program itself, built against v1 and run against v2,
not abicheck's own contract code.
"""

from __future__ import annotations

import shutil
import subprocess
import sys
from pathlib import Path

import pytest
from click.testing import CliRunner

from abicheck.cli import main

pytestmark = [pytest.mark.integration]

_HEADER = """#pragma once
#include <cstdint>
namespace lib { namespace algo {
namespace task { namespace v1 { struct clustering {}; } using v1::clustering; }
namespace NS { namespace v1 {
template <typename Task = task::clustering>
class descriptor_base {
public:
  descriptor_base();
  std::int64_t get_count() const;
protected:
  void set_count_impl(PARAM);
private:
  std::int64_t count_;
};
} using v1::descriptor_base; }
namespace v1 {
template <typename Task = task::clustering>
class descriptor : public NS::descriptor_base<Task> {
public:
  explicit descriptor(std::int64_t c = 2) { this->set_count_impl(c); }
};
} using v1::descriptor;
}}
"""

_IMPL = """#include "lib.hpp"
namespace lib { namespace algo { namespace NS { namespace v1 {
template <typename T> descriptor_base<T>::descriptor_base() : count_(2) {}
template <typename T> std::int64_t descriptor_base<T>::get_count() const { return count_; }
template <typename T> void descriptor_base<T>::set_count_impl(PARAM c) { count_ = c; }
template class descriptor_base<task::clustering>;
}}}}
"""

_APP = """#include "lib.hpp"
int main() { lib::algo::descriptor<> d(5); return d.get_count() == 5 ? 0 : 1; }
"""


def _need_toolchain() -> None:
    if sys.platform != "linux":
        pytest.skip("ELF fixtures need Linux")
    if shutil.which("g++") is None or shutil.which("castxml") is None:
        pytest.skip("needs g++ and castxml")


def _build(root: Path, ns: str, param: str) -> Path:
    root.mkdir(parents=True)
    (root / "lib.hpp").write_text(_HEADER.replace("NS", ns).replace("PARAM", param))
    (root / "lib.cpp").write_text(_IMPL.replace("NS", ns).replace("PARAM", param))
    subprocess.run(
        [
            "g++",
            "-shared",
            "-fPIC",
            "-O1",
            "-o",
            str(root / "liblib.so"),
            str(root / "lib.cpp"),
        ],
        check=True,
    )
    return root


def _assert_consumer_breaks(old: Path, new: Path) -> None:
    """Build the consumer against *old*; it must run on *old* and fail to
    load on *new* with an undefined symbol."""
    (old / "app.cpp").write_text(_APP)
    subprocess.run(
        [
            "g++",
            "-o",
            str(old / "app"),
            str(old / "app.cpp"),
            f"-I{old}",
            f"-L{old}",
            "-llib",
        ],
        check=True,
    )
    app = str(old / "app")
    before = subprocess.run(
        [app], env={"LD_LIBRARY_PATH": str(old)}, capture_output=True, text=True
    )
    assert before.returncode == 0, before.stderr
    after = subprocess.run(
        [app], env={"LD_LIBRARY_PATH": str(new)}, capture_output=True, text=True
    )
    assert after.returncode != 0, after.stderr
    assert "undefined symbol" in after.stderr, after.stderr


def _compare_exit(old: Path, new: Path) -> int:
    result = CliRunner().invoke(
        main,
        [
            "compare",
            str(old / "liblib.so"),
            str(new / "liblib.so"),
            "--header",
            f"old={old / 'lib.hpp'}",
            "--header",
            f"new={new / 'lib.hpp'}",
        ],
    )
    return result.exit_code


@pytest.mark.known_gap_canary
def test_detail_namespace_template_base_retype_reads_clean(tmp_path: Path) -> None:
    """Canary: the retype breaks a real consumer, yet compare exits 0."""
    _need_toolchain()
    old = _build(tmp_path / "v1", "detail", "std::int64_t")
    new = _build(tmp_path / "v2", "detail", "std::int32_t")
    _assert_consumer_breaks(old, new)
    assert _compare_exit(old, new) == 0


def test_public_namespace_template_base_retype_is_an_abi_break(tmp_path: Path) -> None:
    """Control: the same shape outside ``detail::`` is reported as a break,
    so the gap is the internal-namespace rule, not template handling."""
    _need_toolchain()
    old = _build(tmp_path / "v1", "base", "std::int64_t")
    new = _build(tmp_path / "v2", "base", "std::int32_t")
    _assert_consumer_breaks(old, new)
    assert _compare_exit(old, new) == 4
