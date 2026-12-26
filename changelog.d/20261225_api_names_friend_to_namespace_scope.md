### Fixed

- **A hidden friend that became an ordinary function is no source break** —
  argument-dependent lookup still finds a friend that is now declared at
  namespace scope, so `hidden_friend_removed` is compatible there.
