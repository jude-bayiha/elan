# Roadmap

Élan aims to make the visible part of a page usable sooner on slow connections. Readers should be able to start an article while photos below the fold are still downloading.

## Measure where time goes

- [x] Separate HTML, CSS, scripts, fonts, images and data requests. Merge overlapping intervals within each family in the [rendering panel and logs](docs/firefox.md#local-logs).
- [x] Explain preload decisions by resource family for individual pages and across local sessions.
- [x] Test React hydration of server-rendered HTML and client-side mounting in Svelte.
- [x] Separate in-page transitions from initial loads. Count modules, data calls and visible controls without logging paths or interactions.
- [x] Verify button responses after hydration or mounting in the [test applications](docs/benchmarks.md#react-and-svelte).
- [ ] Test data requests that precede URL changes and views that retain the same URL. Measure false positives on continuously updating pages.
- [ ] Separate script transfer and execution time on a test page. Vary one delay at a time.
- [x] Capture provisional Largest Contentful Paint (LCP) when Firefox exposes it. Keep its timing and sample count separate from first paint.
- [ ] Finalize LCP on first interaction or when the page becomes hidden. Count missing observations separately.
- [x] Distinguish first visits, return visits and revalidations in benchmarks without logging addresses.
- [ ] Test an illustrated article, a gallery and an interface with late dependencies at several shared bandwidth limits and latencies.

Validate measurements against control mode. Publish aggregate synthetic results with sample sizes.

## Reduce the wait for visible content

- [ ] Test preconnections to useful public origins when connection setup is expensive.
- [x] Give HTML, styles, fonts and scripts bounded priority. Measure the cost of preloading late dependencies.
- [x] Preload simple versioned public modules and defer additional image ranges during internal navigation.
- [ ] Measure the trade-off between waiting for dependencies and loading the main image.
- [ ] Compare a fixed preload budget with one based on throughput and reuse. Simulate decisions before requesting extra bytes.

Keep an optimization when median latency improves on the intended scenarios. Check the 90th percentile, total load time and server bytes. Document regressions.

## Avoid unnecessary work

- [ ] Detect saturated connections earlier and reduce parallel requests.
- [ ] Test competing tabs, intermittent connections and warm caches.
- [ ] Automate fallback tests for changes in content, authorization or caching policy.

Every experiment must be easy to suspend. Keep private content out of segmentation and make published results reproducible without browsing history.
