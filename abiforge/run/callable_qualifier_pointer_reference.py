"""Replay qualifier removal and pointer or rvalue reference addition in callable aliases."""

from pathlib import Path

from abiforge.run.callable_cv_and_decay import Profile, main, replay_profiles

PROFILES = (
    Profile(
        "remove_const_keeps_volatile",
        "remove_const",
        ("int const volatile", "int const"),
        ("int volatile", "int"),
        pointer_to_result=True,
    ),
    Profile(
        "remove_volatile_keeps_const",
        "remove_volatile",
        ("int const volatile", "int volatile"),
        ("int const", "int"),
        pointer_to_result=True,
    ),
    Profile(
        "remove_const_same_result",
        "remove_const",
        ("int const volatile", "int volatile"),
        ("int volatile", "int volatile"),
        pointer_to_result=True,
    ),
    Profile(
        "add_function_pointer",
        "add_pointer",
        ("int(char)", "int(long)"),
        ("int (*)(char)", "int (*)(long)"),
    ),
    Profile(
        "add_rvalue_reference_category",
        "add_rvalue_reference",
        ("int &", "int &&"),
        ("int &", "int &&"),
    ),
    Profile(
        "add_rvalue_reference_same_result",
        "add_rvalue_reference",
        ("int", "int &&"),
        ("int &&", "int &&"),
    ),
)


def replay(root: Path, cc: str, edition: str, backend: str, *, reduced: bool) -> dict:
    return replay_profiles(PROFILES, root, cc, edition, backend, reduced=reduced)


if __name__ == "__main__":
    main(PROFILES, description=__doc__)
