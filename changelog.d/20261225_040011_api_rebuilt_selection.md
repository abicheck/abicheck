### Added

- `function_template_specialization_added` (risk): the header gained a `template <>` specialization of a function template, or of a member of a class template, that it already defined. A rebuilt client calls it instead of the instance it made before. The report held `func_added` only. Constructors, destructors and members of nested classes count too; a specialization that is `= delete` is `deleted_overload_added` (API break).
- `initializer_list_constructor_added` (risk): an existing class gained a constructor from `std::initializer_list`, which `X{a, b}` considers before every other one. It is an API break when that list would narrow an argument an old constructor takes (`X{1.0}` with a list of `int`).
