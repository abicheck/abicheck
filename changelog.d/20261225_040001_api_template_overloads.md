### Fixed

- A template overload added beside a function template is reported (`overload_added`, or `func_added` in a set that was already overloaded), also when it repeats the old one with further defaulted parameters. A more specialized one can take over an existing call; the comparison read as no change.
- A function template that gained only default arguments is `param_default_value_added`. One that gained a defaulted parameter, or a reference qualifier, changed its type: `header_only_function_params_changed` (API break), because `&f<int>` no longer converts.
