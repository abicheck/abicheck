"""Source generators for the bounded C11 array and C++17 callback clients."""


def array_client(inner_wide: bool, client_wide: bool, *, outer_bound: int) -> str:
    # Only the outermost array dimension is adjusted to a pointer.
    return (
        f"int api(int matrix[{outer_bound}][{2 + inner_wide}]);\n"
        f"int use(int (*matrix)[{2 + client_wide}]) {{ return api(matrix); }}"
    )


def noexcept_client(api_nothrow: bool, client_nothrow: bool) -> str:
    api_spec = " noexcept" if api_nothrow else ""
    slot_spec = " noexcept" if client_nothrow else ""
    return f"void api(){api_spec};\nvoid (*slot)(){slot_spec} = &api;"
