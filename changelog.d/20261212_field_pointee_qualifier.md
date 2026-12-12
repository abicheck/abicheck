### Added

- New `FIELD_POINTEE_QUALIFIER_CHANGED` (API_BREAK): a struct or union field whose pointer/reference type gains or loses `const`/`volatile` on the pointed-to data (libuv 1.52's `uv_cpu_info_s::model`, `char *` -> `const char *`) was previously not reported at all. The layout is unchanged, so no field type change is reported, but consumers no longer compile in either direction.
