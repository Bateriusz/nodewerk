# Process-local production catalog reuse

Repeated production-target queries with an empty built-in path list reuse a process-local snapshot of the same literal Git tree and normalized repository. Every call freshly checks replacement-reference eligibility and resolves the revision. Nonempty or other path inputs, colon-form tree expressions, custom replacement namespaces, uncertain or replacement-enabled views, and unsupported object-ID formats use the original uncached route.

Eligible cold reads explicitly ignore replacement objects, so a replacement introduced after the eligibility query cannot enter the snapshot. Returned targets, input sets and Cube records have independent ownership. At most four snapshots are retained, each with a combined encoded key and result of at most 1 MiB; larger valid results bypass the cache.

Live PLAN, source/ref, ancestry, checked-out bytes, prepared assets, tools and pre/post-link checks still run, and the independent receiver has its own process. This reduces repeated immutable registry work without extending any execution allowance.
