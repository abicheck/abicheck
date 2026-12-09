### Performance

- **Faster SDK comparisons.** Reuse graph labels across dependency paths, skip JSON re-encoding for numbered graph identities, and request header-order evidence only when a stored-to-live comparison can use it. Concurrent comparisons share cached header observations. Bundle archive loading releases raw bytes earlier and avoids extra copies of validated sections.
