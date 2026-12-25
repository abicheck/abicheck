### Fixed

- **An alias that means another type is reported even when it is spelled the
  same.** A result, parameter, field or variable written `T` can move from
  `p::T` to `q::T`, a trait member can get another value, and a nearer alias can
  take a name over. CastXML printed both sides alike and the comparison was
  clean or only a source break. The recorded size and encoding, or the record the
  slot names, now decide.
  An alias of plain `char` whose sign a compiler option changed still means `char`:
  it is reported as `char_signedness_changed` only, as `char` itself is.
