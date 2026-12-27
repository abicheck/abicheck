# SPDX-License-Identifier: Apache-2.0
"""The SYCL device-interface goal: its model, its record and a compiled part."""

from __future__ import annotations

import shutil
from itertools import product
from pathlib import Path

import pytest

from abicheck.compare.sycl_arguments import compare_sycl_arguments
from abicheck.compare.sycl_kernels import compare_sycl_kernels
from abicheck.extract.sycl_argument_masks import decode_argument_mask, place_arguments
from abicheck.model.elf_facts import ElfMetadata
from abicheck.model.sycl_facts import UNREAD_ARGUMENT
from abiforge.model.finding import Finding
from abiforge.model.sycl_device_goal import LANES, coverage, table, total
from abiforge.model.sycl_device_image import property_sets
from abiforge.model.sycl_device_predictions import predictions
from abiforge.model.sycl_device_space import FAMILIES, Cell, cell_count, cells
from abiforge.model.sycl_device_states import device
from abiforge.run import sycl_device_cells, sycl_device_clients, sycl_device_sdk
from tests._integration_platform import LINUX_ONLY

_KERNEL = "_ZTS1K"
#: Covered cells of each lane. Raise a floor when a run records more.
FLOORS = {"binary": 12510, "headers": 919, "sdk": 11670}
#: A part of each large family that has every kind of answer.
SAMPLES = {
    "arguments": (
        *("none", "i32", "f32", "dead", "accessor", "local", "i32+i32"),
        *("i32+dead", "dead+i32", "dead+f32", "ptr+record"),
    ),
    "launch": (
        *("i32/any/any/any/i32", "i64/any/any/any/i32", "i32/fp64/any/any/i32"),
        *("i32/any/8/any/i32", "i32/any/16/16/i32", "i32/any/any/8/i64"),
    ),
    "constant": ("absent", "a/0", "b/0", "a/1", "a+c/0", "c+a/0", "a+d/0", "d+a/1"),
    "function": ("absent", "cxx/i32/i32", "cxx/f32/i32", "c/i32/i32", "c/i32/ptr"),
}


def test_the_model_and_the_generator_enumerate_one_space() -> None:
    assert predictions().states == FAMILIES
    assert sum(map(cell_count, FAMILIES)) == sum(1 for _ in cells()) == 12918


def test_every_lane_ran_its_whole_space() -> None:
    rows = coverage()
    assert list(rows) == list(FAMILIES)
    for family, lanes in rows.items():
        open_cells = [c for c in cells((family,)) if sycl_device_cells.needs_headers(c)]
        hidden = sum(map(sycl_device_cells.hidden, open_cells))
        for lane in LANES:
            row = lanes[lane]
            whole = len(open_cells) if lane == "headers" else cell_count(family)
            assert row["cells"] == whole, (family, lane)
            assert row["agree"] + row["hidden"] + row["unbuilt"] == whole, (
                family,
                lane,
            )
        # A break that the libraries hide is covered with the header, every time.
        assert lanes["binary"]["hidden"] == hidden
        assert lanes["headers"]["hidden"] == 0


@pytest.mark.parametrize("lane", LANES)
def test_coverage_only_grows(lane: str) -> None:
    assert total(lane) >= FLOORS[lane]


def test_only_images_for_another_vendors_compiler_are_unbuilt() -> None:
    for family, lanes in coverage().items():
        assert lanes["binary"]["unbuilt"] == lanes["headers"]["unbuilt"] == 0
        assert (lanes["sdk"]["unbuilt"] > 0) == (family == "images")


def test_the_plan_shows_the_recorded_table() -> None:
    plan = Path(__file__).parents[1] / "docs/contribute/plans/abiforge-sycl-coverage.md"
    assert table() in plan.read_text(encoding="utf-8")


def _finding(kind: str, impact: str) -> Finding:
    return Finding(kind, "x", impact=impact)


@pytest.mark.parametrize(
    ("cell", "right", "wrong"),
    [
        (
            Cell("arguments", "i32", "f32"),
            ("SYCL_KERNEL_ARGUMENT_ABI_CHANGED", "COMPATIBLE_WITH_RISK"),
            [("SYCL_KERNEL_ARGUMENT_ABI_CHANGED", "COMPATIBLE"), ("OTHER", "BREAKING")],
        ),
        (
            Cell("images", "spir64+nvptx64/plain", "spir64/plain"),
            ("SYCL_IMAGE_TARGET_REMOVED", "BREAKING"),
            [("SYCL_IMAGE_TARGET_REMOVED", "COMPATIBLE_WITH_RISK")],
        ),
        (
            Cell("images", "spir64/plain", "spir64/zstd"),
            ("SYCL_IMAGE_PACKAGING_CHANGED", "COMPATIBLE"),
            [("SYCL_IMAGE_PACKAGING_CHANGED", "BREAKING")],
        ),
    ],
)
def test_an_answer_needs_its_own_finding(
    cell: Cell, right: tuple[str, str], wrong: list[tuple[str, str]]
) -> None:
    def judged(*findings: tuple[str, str]) -> str | None:
        return sycl_device_cells.problem(
            cell, [_finding(*f) for f in findings], "binary"
        )

    assert judged(right) is None
    assert judged()
    assert judged(right, ("SYCL_KERNEL_REMOVED", "COMPATIBLE_WITH_RISK"))
    for finding in wrong:
        assert judged(finding), finding


def test_a_property_file_reads_back_as_bytes(tmp_path: Path) -> None:
    """The reader of DPC++'s own file, on text that DPC++ wrote."""
    path = tmp_path / "x.prop"
    path.write_text(
        "[SYCL/specialization constants]\n"
        "_Z4keep=2|gBAAAAAAAAAAAAAAAAAAAQAAAAA\n"
        "[SYCL/kernel param opt]\n"
        "_ZTS9sy_kernel=2|CAAAAAAAAAgA\n"
        "[SYCL/misc properties]\noptLevel=1|2\n"
    )
    stated = property_sets(device("constant", "absent"))
    read = sycl_device_sdk.read_properties(path)
    assert read == {name: stated[name] for name in read}
    assert len(read) == 2


# The checker's part: which launch the eliminated arguments let through.


def _row(shapes: list[str], *, positions: bool = True) -> dict[str, object]:
    image = {"target": "spir64", "arguments": {_KERNEL: shapes}}
    if positions:
        image["positions_observed"] = True
    return {"kernels": [_KERNEL], "kernel_arguments": image}


def _launches(given: list[str | None], kernel: list[str]) -> bool:
    """The runtime's rule, stated on its own: each argument read is given, with its
    shape. ``None`` is a value whose shape the old image does not record."""
    if len(given) > len(kernel):
        return False
    padded: list[str | None] = [*given, *["missing"] * (len(kernel) - len(given))]
    return all(
        shape == UNREAD_ARGUMENT or value in (None, shape)
        for value, shape in zip(padded, kernel, strict=True)
    )


def test_an_argument_change_is_reported_exactly_when_a_launch_fails() -> None:
    shapes = ("i32", "f32", UNREAD_ARGUMENT)
    lists = [list(p) for n in range(4) for p in product(shapes, repeat=n)]
    for old, new in product(lists, repeat=2):
        given = [None if shape == UNREAD_ARGUMENT else shape for shape in old]
        changes = compare_sycl_arguments([_row(old)], [_row(new)])
        assert bool(changes) == (not _launches(given, new)), (old, new)


def test_a_snapshot_without_positions_is_compared_by_what_the_kernel_reads() -> None:
    placed = _row(["i32", UNREAD_ARGUMENT, "f32"])
    assert not compare_sycl_arguments([_row(["i32", "f32"], positions=False)], [placed])
    (change,) = compare_sycl_arguments([_row(["i32"], positions=False)], [placed])
    assert change.kind.name == "SYCL_KERNEL_ARGUMENT_ABI_CHANGED"


@pytest.mark.parametrize("count", range(18))
def test_a_mask_reads_back(count: int) -> None:
    for pattern in range(0, 1 << count, max(1, (1 << count) // 37)):
        gone = tuple(bool(pattern >> i & 1) for i in range(count))
        value = count.to_bytes(8, "little") + pattern.to_bytes(
            (count + 7) // 8, "little"
        )
        assert decode_argument_mask(value) == gone
        if count:
            assert decode_argument_mask(value[:-1]) is None


def test_a_mask_that_does_not_fit_leaves_the_device_numbers() -> None:
    image = {"target": "spir64", "arguments": {_KERNEL: ["i32"]}}
    for mask in (None, (False, False), (True,)):
        kept = {**image, "arguments": dict(image["arguments"])}
        place_arguments(kept, {_KERNEL: mask})
        assert kept == image
    place_arguments(image, {_KERNEL: (True, False)})
    assert image["arguments"] == {_KERNEL: [UNREAD_ARGUMENT, "i32"]}
    assert image["positions_observed"] is True


def _constant_row(*members: tuple[int, int]) -> dict[str, object]:
    size = sum(width for _, width in members)
    return {
        "kernels": [_KERNEL],
        "spec_constants": {"cfg": size},
        "spec_defaults": {"cfg": "00" * size},
        "spec_default_members": {
            "cfg": [{"offset": at, "value": "00" * width} for at, width in members]
        },
    }


def test_a_member_that_moves_in_a_constant_of_the_same_size_is_reported() -> None:
    layouts = [
        ((0, 4), (4, 8), (12, 4)),
        ((0, 8), (8, 8)),
        ((0, 4), (4, 4), (8, 8)),
        ((0, 16),),
        ((0, 8), (8, 4), (12, 4)),
    ]
    for old, new in product(layouts, repeat=2):
        before, after = ElfMetadata(), ElfMetadata()
        before.sycl_kernel_requirements = [_constant_row(*old)]
        after.sycl_kernel_requirements = [_constant_row(*new)]
        changes = compare_sycl_kernels(before, after)
        kinds = [change.kind.name for change in changes]
        assert kinds == (["SYCL_SPEC_CONSTANT_SIZE_CHANGED"] if old != new else [])


# A compiled part of the space.


def _judge(family: str, lane: str, out: Path, compiler: str = "") -> None:
    for tool in ("cc", "c++", *(("castxml",) if lane == "headers" else ())):
        if shutil.which(tool) is None:
            pytest.skip(f"{tool} is not installed")
    states = SAMPLES.get(family, ())
    report = sycl_device_cells.run_family(family, lane, out, compiler, states)
    assert not report.wrong
    assert report.agree > 0


@pytest.mark.integration
@LINUX_ONLY
@pytest.mark.parametrize("family", FAMILIES)
def test_the_checker_agrees_on_the_libraries(family: str, tmp_path: Path) -> None:
    _judge(family, "binary", tmp_path)


@pytest.mark.integration
@LINUX_ONLY
@pytest.mark.parametrize("family", ["arguments", "constant"])
def test_a_header_shows_what_the_library_hides(family: str, tmp_path: Path) -> None:
    _judge(family, "headers", tmp_path)


#: DPC++ takes about ten seconds for each state.
SDK_SAMPLES = {
    "arguments": ("i32", "dead+i32", "accessor"),
    "names": ("one/none", "two/first"),
    "images": ("spir64/plain", "spir64/zstd", "spir64_x86_64/plain"),
    "launch": ("i32/any/any/any/i32", "i64/fp64/8/16/i64"),
    "constant": ("a+c/0", "c+a/1"),
    "function": ("cxx/i32/i32", "c/f32/ptr"),
    "global": ("i32/shared", "i64/image"),
}


@pytest.mark.integration
@pytest.mark.sycl
@pytest.mark.parametrize("family", FAMILIES)
def test_dpcpp_builds_the_stated_facts(family: str, tmp_path: Path) -> None:
    if shutil.which("icpx") is None:
        pytest.skip("icpx is not installed")
    report = sycl_device_cells.run_family(
        family, "sdk", tmp_path, "icpx", SDK_SAMPLES[family]
    )
    assert not report.wrong
    assert report.agree > 0


@pytest.mark.integration
@pytest.mark.sycl
def test_a_frozen_client_agrees_with_the_model(tmp_path: Path) -> None:
    if shutil.which("icpx") is None:
        pytest.skip("icpx is not installed")
    states = ("i32", "dead", "f32", "i32+dead", "i32+i32")
    counts, problems = sycl_device_clients.launch_campaign(
        "arguments", tmp_path, "icpx", 2, ("i32",), states
    )
    assert not problems
    assert counts == len(states) - 1
