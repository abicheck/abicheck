"""Replay pointer, array extent, and lvalue reference transforms in callable aliases."""

from pathlib import Path

from abiforge.run.callable_cv_and_decay import Profile, main, replay_profiles

PROFILES = (
    Profile(
        "remove_one_pointer",
        "remove_pointer",
        ("int const ** volatile", "int ** const"),
        ("int const *", "int *"),
    ),
    Profile(
        "remove_extent_inner",
        "remove_extent",
        ("int const[2][3]", "int const[4][5]"),
        ("int const[3]", "int const[5]"),
        pointer_to_result=True,
    ),
    Profile(
        "remove_extent_outer",
        "remove_extent",
        ("int const[2][3]", "int const[4][3]"),
        ("int const[3]", "int const[3]"),
        pointer_to_result=True,
    ),
    Profile(
        "remove_all_extents_element",
        "remove_all_extents",
        ("int const[2][3]", "int[2][3]"),
        ("int const", "int"),
        pointer_to_result=True,
    ),
    Profile(
        "add_reference_referent",
        "add_lvalue_reference",
        ("int const &&", "int volatile &&"),
        ("int const &", "int volatile &"),
    ),
    Profile(
        "add_reference_collapse",
        "add_lvalue_reference",
        ("int &", "int &&"),
        ("int &", "int &"),
    ),
)


def replay(root: Path, cc: str, edition: str, backend: str, *, reduced: bool) -> dict:
    return replay_profiles(PROFILES, root, cc, edition, backend, reduced=reduced)


if __name__ == "__main__":
    main(PROFILES, description=__doc__)
