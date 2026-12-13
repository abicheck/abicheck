### Added

- New `FIELD_POINTEE_QUALIFIER_CHANGED` (API_BREAK): a struct or union field whose pointer/reference type gains or loses `const`/`volatile` on the pointed-to data (libuv 1.52's `uv_cpu_info_s::model`, `char *` -> `const char *`) was previously not reported at all. The layout is unchanged, so no field type change is reported, but consumers no longer compile in either direction.

### Fixed

- A pointee `const`/`volatile` change behind a pointer or reference to an array (`char (*)[2]` -> `const char (*)[2]`, clang's grouped-declarator spelling) was reported by no detector: the generic type-change checks treat it as cv-only and the pointee-qualifier detectors did not recognize the grouped spelling. Fields, parameters and return types now report it. A gained element qualifier on such a parameter is `PARAM_POINTEE_QUALIFIER_CHANGED`, and a lost one on a C-linkage return is `FUNC_RETURN_POINTEE_QUALIFIER_CHANGED`, because C before C23 has no implicit conversion between pointers to differently qualified arrays. That rule covers only the array element: a C++ reference to an array keeps `PARAM_POINTEE_QUALIFIER_ADDED` when it gains a qualifier, and `const` on an intervening pointer (`char (* const *)[2]` -> `char (**)[2]`) stays `FUNC_RETURN_POINTEE_QUALIFIER_REMOVED`.
- The finding id of a kind whose description embeds old/new type spellings no longer depends on how the old side was spelled when the new canonical spelling contains it (`const char *` vs `char const *` -> `volatile const char *`): the description is rewritten in one pass.
