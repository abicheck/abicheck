### Fixed

- An exported specialization of an internal-namespace (`detail::`) base of a public class template is now in the public contract even when the public template has no member alias naming its base. Clang prints such a base as `family<>` when its arguments equal the defaults; the base witness now takes the only complete specialization of that base template and selects none when there are several. A retyped base member in this shape is reported as an ABI break (exit 4) instead of reading clean. The rule is recorded as ADR-049's 2026-12-11 amendment.
