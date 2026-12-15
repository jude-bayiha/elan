# Roadmap

Élan aims to make the visible part of a page usable sooner on slow connections. Readers should be able to start an article while photos below the fold are still downloading.

## Measure where time goes

- [x] Separate HTML, CSS, scripts, fonts, images and data requests. Merge overlapping intervals within each family in the [rendering panel and logs](docs/firefox.md#local-logs).
- [x] Explain preload decisions by resource family for individual pages and across local sessions.
- [x] Test React hydration of server-rendered HTML and client-side mounting in Svelte.
- [x] Separate in-page transitions from initial loads. Count modules, data calls and visible controls without logging paths or interactions.
- [x] Verify button responses after hydration or mounting in the [test applications](docs/benchmarks.md#react-and-svelte).
- [x] Count HTTP(S) starts throughout a document's lifetime, distinguish redirect outcomes and separate DOM and network truncation.
- [x] Estimate the upper bound on first paint gains at fixed TTFB using [paired foreground measurements](docs/firefox.md#how-much-can-faster-rendering-help).
- [x] Test data calls that start before a URL change, including responses that overlap the transition.
- [ ] Study views that retain the same URL and false positives on continuously updating pages.
- [ ] Separate script transfer and execution time on a test page. Vary one delay at a time.
- [x] Capture provisional Largest Contentful Paint (LCP) when Firefox exposes it. Keep its timing and sample count separate from first paint.
- [ ] Finalize LCP on first interaction or when the page becomes hidden. Count missing observations separately.
- [x] Distinguish first visits, return visits and revalidations in benchmarks without logging addresses.
- [ ] Test an illustrated article, a gallery and an interface with late dependencies at several shared bandwidth limits and latencies.

Validate measurements against control mode. Publish aggregate synthetic results with sample sizes.

## Reduce the wait for visible content

- [x] Make learning, predictive preloads and preconnections opt-in. Give users an independent [on-demand policy](docs/firefox.md#priority-before-sending).
- [x] Prioritize original image requests while preserving the browser's route, request headers and body. Exercise opt-in, revocation and a fixed proxy.
- [x] Distinguish a blocked image from a saturated connection with equal-byte HTTP/1.1 and multiplexed HTTP/2 tests.
- [x] [Vary the HTTP/1.1 connection ceiling](docs/benchmarks.md#firefox-connection-limits) independently of request priority, including an HTTP/2 control.
- [ ] Reproduce bursts split across two groups and measure whether sharing a deadline improves the slowest runs without delaying a single image.
- [ ] Estimate how often priority changes request order during real foreground visits. Check impacts on visible content, full page loads and application transitions separately.

- [x] Break down time before sending the main request and try anonymous preconnections while awaiting HTML.
- [x] Verify bounded cross-path reuse of public stylesheets and versioned scripts, including the cost of a miss.
- [x] Isolate [next-document preparation](docs/benchmarks.md#click-to-first-paint) on a local site. Measure the full session, unused bytes, credential handling and early clicks.
- [ ] Isolate the effect of preconnections with cold TLS connections, realistic latency and a warm-cache control.
- [x] Give HTML, styles, fonts and scripts bounded priority. Measure the cost of preloading late dependencies.
- [x] Preload simple versioned public modules and defer additional image ranges during internal navigation.
- [x] Measure when a button becomes usable and its main photo finishes decoding on the [same page](docs/benchmarks.md#priority-before-sending) with two response delays.
- [ ] Compare a fixed preload budget with one based on throughput and reuse. Simulate decisions before requesting extra bytes.

Keep an optimization when median latency improves on the intended scenarios. Check the 90th percentile, total load time and server bytes. Document regressions.

## Avoid unnecessary work

- [ ] Detect saturated connections earlier and reduce parallel requests.
- [ ] Test competing tabs, intermittent connections and warm caches.
- [ ] Automate fallback tests for changes in content, authorization or caching policy.

Every experiment must be easy to suspend. Keep private content out of segmentation and make published results reproducible without browsing history.
