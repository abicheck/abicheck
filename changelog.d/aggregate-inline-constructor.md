### Fixed

- A class or class template that gains an inline constructor such as `S() {}`, or
  inherits its base's constructors, is reported for the brace initialization it no
  longer offers. `S() = default;` is told apart, on both header backends. A class
  template that loses its implicit default constructor is reported too.
  A constructor template that takes no values, such as `template <class... A> C(A...)`,
  keeps `C x;` compiling, so the implicit `C()` it replaces is not reported as lost.
