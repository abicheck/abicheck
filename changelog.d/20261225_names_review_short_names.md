### Fixed

- A version namespace added beside an old one, a namespace that lost `inline` and
  two inline versions at once are judged by what each short name denotes on both
  sides: a lost, ambiguous or differently declared overload, class, enumeration,
  alias, variable or template is a source break, and a shared C function or
  field that now holds a class of another layout is an ABI break.
