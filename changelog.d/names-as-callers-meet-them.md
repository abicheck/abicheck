### Fixed

- A declaration that moved behind a using-directive or a namespace alias is no
  longer reported as removed when its old name still finds it.
- An inline function that lost its body, with no export for it, is an API break.
- A first member initializer that ends a trivial default constructor is a risk.
- With the clang backend, a private class that a public member hands out is
  reported when it can no longer be copied.
