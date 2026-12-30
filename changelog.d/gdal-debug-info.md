### Changed

- Comparing a very large C++ library from its debug info is faster: GDAL went
  from 714 s to 585 s in all. Its
  comparison stage went from 357 s to 288 s and writing its JSON report from
  33 s to 11 s, with the same findings.
- The JSON report writes each name of the persisted contract type graph once
  (report schema 7.18, contract evidence schema 3), which took GDAL's report
  from 1034 MB to 303 MB. `edges` entries are now strings of node positions;
  reports in the earlier form are still read.
