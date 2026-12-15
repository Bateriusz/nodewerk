# Process-local production catalog reuse

Repeated production-target queries with an empty built-in path list reuse a process-local snapshot of the same literal Git tree and normalized repository. Every call freshly checks replacement-reference eligibility and resolves the revision. Nonempty or other path inputs, colon-form tree expressions, custom replacement namespaces, uncertain or replacement-enabled views, and unsupported object-ID formats use the original uncached route.

Eligible cold reads explicitly ignore replacement objects, so a replacement introduced after the eligibility query cannot enter the snapshot. Returned targets, input sets and Cube records have independent ownership. At most four snapshots are retained, each with a combined encoded key and result of at most 1 MiB; larger valid results bypass the cache.

Eligible cold production and release-sample catalogs read their required blobs in the existing validation order through one short-lived literal Git batch process each. Exact object identity, type, byte count, payload digest, delimiter, EOF and successful child retirement are required before caching. Reads use bounded chunks, stderr stays live, and a failure never retries through a different route. The release-sample cache separates its literal view from the existing replacement-aware path within the same twelve-entry capacity. That legacy path retains its earlier cache behavior; it does not gain a new promise about replacement-enabled view changes.

Live PLAN, source/ref, ancestry, checked-out bytes, prepared assets, tools and pre/post-link checks still run, and the independent receiver has its own process. No catalog result replaces those checks or crosses a process boundary. The shared input inventory includes the batch helper itself. The common native proof gate also binds its loaded path and raw checkout bytes to the exact source tree; its checkout policy preserves LF. Historical delivery continues to run its own source-bound resolver.

## First cold candidate link allowance

This section amends the link/reception allowance in [the candidate film-local contract](../film-local.md). Exactly the first acquired lease for the fresh shared Release tree permits up to 240 seconds. The next three leases keep their 180-second allowance. Parent-owned state is consumed under the exclusive lock after admission, independent of which film becomes ready first. A cancelled wait consumes no allowance. A failed acquired lease closes the family before unlocking and cannot grant another cold allowance.

Every lease includes the native worker, post-build checks, retirement, independent receiver and final parent comparison. Each deadline remains clipped to the original global work end. The candidate's unchanged 1,180-second hard limit includes a 20-second retirement reserve, allowing at most 1,160 seconds of work. Authority, shared helper and preparation/reception allowances remain 30, 120 and 900 seconds respectively. Nothing moves outside ownership or receives a reset deadline. Logs identify the granted cold/warm allowance and actual clipped endpoint.

The allowance distinguishes the one full cold native build from later shared-tree reuse. It does not assert that four individual maximum durations fit the remaining global window. The actual complete four-film candidate and independent reception must succeed before qualification.
