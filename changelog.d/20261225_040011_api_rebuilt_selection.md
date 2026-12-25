### Added

- `function_template_specialization_added` (risk): the header gained a `template <>` specialization of a function template, or of a member of a class template, that it already defined. A rebuilt client calls it instead of the instance it made before. The report held `func_added` only.
- `initializer_list_constructor_added` (risk): an existing class gained a constructor from `std::initializer_list`, which `X{a, b}` considers before every other one.
