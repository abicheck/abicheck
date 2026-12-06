### Changed

- A cold L2 `abicheck dump` now walks and hashes each include tree once per request instead of once per cache key that names it: `/usr/include` (4,300 files) was digested 9 times for one glib dump, now 3. The cold glib dump drops from about 4.9 s to 4.5 s; every digest is unchanged.
