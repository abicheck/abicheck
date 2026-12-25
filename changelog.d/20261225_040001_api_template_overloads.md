### Fixed

- A template overload added beside a function template is reported (`overload_added`, or `func_added` in a set that was already overloaded). A more specialized one can take over an existing call; the comparison read as no change.
