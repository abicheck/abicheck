### Performance

- **Faster SDK comparisons.** Reuse graph labels across dependency paths, skip JSON re-encoding for numbered graph identities, and request header-order evidence only when a stored-to-live comparison can use it. Concurrent comparisons share cached header observations. Bundle archive loading releases raw bytes earlier and avoids extra copies of validated sections.
- **Faster baseline loading.** Scan escaped JSON strings in bounded chunks, normalize anonymous type locations in marked records, and validate migrated sections without building a second frozen copy. Register stored graph rows as they decode and resolve each ordinary node's facts once.
