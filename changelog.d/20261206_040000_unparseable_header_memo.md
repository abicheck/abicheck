### Performance

- A release's libraries sharing one header tree no longer repeat the search
  for unparseable headers: the first search's answer is reused within the
  request and verified by one full parse of the remaining headers.
  `dump --bundle-facts-out` now also shares the header graph's bisection
  outcome between libraries, as a release comparison already did.
