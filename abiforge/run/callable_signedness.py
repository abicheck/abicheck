"""Replay signedness transforms on concrete integer and enum operands."""

from pathlib import Path

from abiforge.run.callable_cv_and_decay import Profile, main, replay_profiles

ENUMS = (
    "enum class U16 : unsigned short { value };",
    "enum class U32 : unsigned int { value };",
    "enum class S16 : short { value };",
    "enum class S32 : int { value };",
)

PROFILES = (
    Profile(
        "signed_width",
        "make_signed",
        ("unsigned short const", "unsigned int const"),
        ("short const", "int const"),
        pointer_to_result=True,
        intrinsic_template=True,
    ),
    Profile(
        "unsigned_cv",
        "make_unsigned",
        ("int const", "int volatile"),
        ("unsigned int const", "unsigned int volatile"),
        pointer_to_result=True,
        intrinsic_template=True,
    ),
    Profile(
        "signed_same_result",
        "make_signed",
        ("int const", "unsigned int const"),
        ("int const", "int const"),
        pointer_to_result=True,
        intrinsic_template=True,
    ),
    Profile(
        "signed_enum",
        "make_signed",
        ("U16 const", "U32 const"),
        ("short const", "int const"),
        pointer_to_result=True,
        intrinsic_template=True,
    ),
    Profile(
        "unsigned_enum",
        "make_unsigned",
        ("S16 volatile", "S32 volatile"),
        ("unsigned short volatile", "unsigned int volatile"),
        pointer_to_result=True,
        intrinsic_template=True,
    ),
    Profile(
        "unsigned_same_result",
        "make_unsigned",
        ("U16 volatile", "short volatile"),
        ("unsigned short volatile", "unsigned short volatile"),
        pointer_to_result=True,
        intrinsic_template=True,
    ),
)


def replay(root: Path, cc: str, edition: str, backend: str, *, reduced: bool) -> dict:
    return replay_profiles(
        PROFILES, root, cc, edition, backend, reduced=reduced, extra_declarations=ENUMS
    )


if __name__ == "__main__":
    main(PROFILES, description=__doc__, extra_declarations=ENUMS)
