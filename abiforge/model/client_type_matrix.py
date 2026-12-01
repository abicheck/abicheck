"""Source generators for the bounded C11 and C++17 client type matrices."""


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


def variadic_client(variadic: bool, extra_argument: bool) -> str:
    params = "int first, ..." if variadic else "int first"
    args = "1, 2" if extra_argument else "1"
    return f"int api({params});\nint use(void) {{ return api({args}); }}"


def constructor_client(implicit: bool, copy_init: bool) -> str:
    spec = "" if implicit else "explicit "
    init = " = 1" if copy_init else "(1)"
    return f"struct T {{ {spec}T(int); }};\nvoid use() {{ T value{init}; }}"
