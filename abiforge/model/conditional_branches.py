"""Ordered C++ preprocessor arms selected by two consumer macros."""

from .single_factor_edits import HeaderEdit

FIRST = "ABIFORGE_FIRST"
ALTERNATE = "ABIFORGE_ALTERNATE"
CLIENT = 'static_assert(arm != 2, "public branch contract");'


def header(standard: str, *, inverted: bool) -> str:
    if standard in {"c++23", "c++26"}:
        condition = f"#{'elifndef' if inverted else 'elifdef'} {ALTERNATE}"
    else:
        condition = f"#elif {'!' if inverted else ''}defined({ALTERNATE})"
    return f"""#ifdef {FIRST}
extern "C" int branch_api();
inline constexpr int arm = 1;
{condition}
extern "C" int branch_api();
inline constexpr int arm = 2;
#else
extern "C" int branch_api();
inline constexpr int arm = 3;
#endif
"""


CONDITIONAL_HEADERS = tuple(
    HeaderEdit(
        f"preprocessor-elif-group-{year}",
        "elif-group",
        header(f"c++{year % 100}", inverted=False),
        header(f"c++{year % 100}", inverted=True),
        CLIENT,
        since=year,
        through=2020 if year == 2020 else None,
    )
    for year in (2020, 2023)
)
