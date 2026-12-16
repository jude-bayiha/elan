# Élan Engine for Firefox

This branch is a Linux research prototype. The Python harness builds a disposable copy of an installed Firefox, adds local Gecko modules and loads a native Rust library through Firefox's existing ctypes interface. The original browser, its profiles and its connection settings stay untouched. There is no proxy, speculative fetch, certificate installation or change to browser security preferences.

Use disposable profiles for the fixtures and the optional public-page check. Keep everyday browsing and signed-in sessions out of this experiment. This internal Firefox integration has been tested with the Fedora Firefox 162.0 build on x86-64. Firefox retains connection management, TLS, caching, content decoding and rendering.

## Reproduce

Use a trusted checkout, a recent stable Rust toolchain, Python 3.10+ and a desktop Firefox installation with a readable application directory. The crate has no third-party dependencies. From the repository root run

```sh
cargo test --locked --offline --manifest-path engine/Cargo.toml
cargo build --locked --offline --release --manifest-path engine/Cargo.toml
python3 -I engine/check_abi.py engine/target/release/libelan_engine.so
python3 engine/check_firefox.py --runs 3 --report /tmp/elan-queue.json
python3 engine/check_features.py
```

The harness copies the browser into a temporary directory and starts a fresh headless profile per visit. The fixture uses HTTP/1.1 on loopback. Firefox startup and machine load can influence the timings. The test checks dispatch order and response integrity rather than enforcing a time threshold.

## Optional Internet comparison

[The public-page check](check_web.py) runs stock Firefox and the full engine in alternating order. Each visit uses a new profile with an empty browser cache. The HTTP/1.1 per-server preference stays at six. The browser can negotiate HTTP/2 or HTTP/3 normally. No scripts click links or sign in. Real sites and their embedded services receive normal requests, which consume data and can vary between visits.

After the release build, run the following from the repository root. The first command makes four visits per page. The second command only reads local reports.

```sh
python3 engine/check_web.py --internet --pages wikipedia python github --rounds 2 --report mesures/web-a.jsonl
python3 engine/check_web.py --summarize mesures/web-a.jsonl
```

The pages are the French Wikipedia article about Yaoundé, the Python homepage and the project's benchmark document on GitHub. Use a new report name for each run. To combine runs, keep page order fixed, continue with `--first-round 3` and pass all report paths to `--summarize`. The summary rejects duplicate visits. Keep the JSONL files local.

For a standalone Linux build, add `--firefox-dir /path/to/firefox`. Both arms use that build. Point `TMPDIR` at a private directory that allows execution when the system temporary volume is mounted with `noexec`. Report each machine's results separately.

- A pair requires both browsers to reach the expected page and text, report a visible document with matching viewport dimensions, paint content, finish loading and load all images intersecting the viewport at sampling time. An exposed HTTP status must be 200. Failed or missing visits exclude the pair. Check `excluded` and individual failures before interpreting medians.
- Times in milliseconds start at navigation. `ttfb_ms` ends at the first response byte, `fcp_ms` at the first contentful paint and `load_ms` at the end of the load event. The first paint may show only the page shell. Neither paint nor load establishes application readiness.
- `lcp_ms` records the latest largest contentful paint available 1.5 seconds after navigation completes. `image_end_ms` records the transfer end of the image covering the largest viewport area at that sample when a single resource entry matches it. The image can differ between visits. This metric does not measure decoding.
- `initiators` groups Resource Timing entries that completed by the load event. The last end time and longest duration are clues for further testing. A late transfer may be unrelated to rendering. Browser timing buffers and cross-origin restrictions can limit coverage.
- `paired_delta` is the median of engine minus stock within each pair. Negative values favor the engine. Each optional metric uses only pairs with both readings. `faster` counts strictly faster engine visits out of `n` usable pairs for that metric.

The reports include counts and timing data. They omit visited addresses, headers, cookies and page text. Host caches, changing page content, protocol negotiation, server delays and competing traffic remain uncontrolled. Use the loopback test to isolate the queue mechanism.

### Time to the linked GitHub section

Run this comparison separately. It attaches a read-only observer before the load event, which changes the measurement workload.

```sh
python3 engine/check_web.py --internet --pages github --track-heading --timeout 240 --rounds 2 --report mesures/web-heading.jsonl
python3 engine/check_web.py --summarize mesures/web-heading.jsonl
```

The observer samples the heading “Measured results in 0.11.1” every 150 ms without scrolling. It records the first sample (`observer_start_ms`), the first matching heading (`heading_dom_ms`) and the first time the visible heading passes a hit test at the center of its text (`heading_view_ms`). The first and last observations of a laid-out heading below the viewport appear in `first_below_ms` and `last_below_ms`. A missing reading stays null. A busy main thread can delay a sample. These times indicate when the observer detected each state. Inspect the first sample time to detect late attachment.

## How scheduling works

- [Rust](src/lib.rs) receives only integer signals and viewport coordinates. A single shared urgent grant lets Necko consider extra capacity for a blocking or explicitly high-priority request under contention. Firefox decides whether it can start another connection.
- The [channel observer](firefox/ElanEngine.sys.mjs) applies those signals at `http-on-opening-request`. In this Firefox build, `BeginConnect` snapshots urgency before the later `http-on-before-connect` notification. Only active, non-private HTTP(S) GETs with a content browsing context enter the policy.
- [Image scheduling](src/dispatch.rs) uses the later notification to briefly suspend a burst of original image channels. The [viewport actor](firefox/ElanViewportChild.sys.mjs) returns geometry for matching elements in the current top-level document. Unresolved positions do not justify a hold. The [dispatcher](firefox/ElanDispatch.sys.mjs) times out the layout lookup after 35 ms, resumes on a viewport change and bounds head starts by 12, 220, 450 or 750 ms depending on active work.
- [Range admission](src/ranges.rs) samples progress on the original stream. The [response listener](firefox/ElanRanges.sys.mjs) reuses the extension's eligibility checks and accepts only same-origin, explicitly public, uncompressed images of 512 KiB to 16 MiB with byte-range support and a strong ETag. The first port excludes queries, cookies, authorization, revalidation, negotiated content and cross-origin images. Transport requires HTTPS except for the IPv4 loopback fixture.
- One or two anonymous supplemental requests use `Range` and `If-Range`. The original response keeps streaming. Before inserting any bytes the listener checks all partial response statuses, ranges, sizes, content types and validators. Errors revert to the original. A failed attempt triggers a short cooldown.

The optional per-session counters in the disposable profile contain no URLs, host names, tokens or page titles. Parent-side origin keys and viewport candidates are used transiently. A channel can be observed before it reaches the network. A changed priority alone does not prove a speedup.

## Interpreting the checks

The [queue test](check_firefox.py) keeps six fetch responses open for 1.2 seconds after their first 64 bytes. After all six headers arrive the page creates a high-priority SVG and waits for it to decode. The server independently records whether the image arrived before it released the first response. The final callback waits for the six original bodies too. No segmentation or viewport batch applies to this page.

The five modes use the same page, payloads and six-connection preference. `stock` runs the installed Firefox. `control` observes without applying decisions. `late` runs the original priority policy at the former hook. `opening` moves that policy earlier. `engine` adds the adapted image scheduler and range listener. The benchmark reverses and rotates the order across trials.

The [feature fixtures](check_features.py) separately verify DOM-based order, decoded RGBA hashes, contiguous partial reads, fallback on changed ETags and exclusion of cookie-bearing requests. These fixtures test functionality, not Internet throughput.

## First results on Firefox 162.0

[Raw observations](../mesures/engine-queue-01.json) include three fresh profiles per mode on the same Linux machine. The SVG timer starts after all six headers arrive. The final callback interval starts when the server receives the HTML request. These are separate measurements.

| Mode | SVG decoded, median (range) | Image arrived before first slot freed | Entire fixture, median |
| --- | ---: | ---: | ---: |
| Stock Firefox | 1,168 ms (1,154–1,227) | 0/3 | 1,641 ms |
| Observation only | 1,212 ms (1,212–1,365) | 0/3 | 1,704 ms |
| Former hook | 1,233 ms (1,232–1,238) | 0/3 | 1,690 ms |
| Opening hook alone | 60 ms (26–63) | 3/3 | 1,662 ms |
| Opening hook and ported policies | 70 ms (60–96) | 3/3 | 1,562 ms |

The active engine cut the median image wait by 1,098 ms versus stock Firefox. The opening hook alone also dispatched the image early in every trial. None of the six fetch bodies could finish before the server released them. These samples demonstrate earlier service for the image in a saturated HTTP/1.1 queue. They do not establish a bandwidth increase, a general page-speed gain or a detectable benefit of the extra algorithms in this specific case.

The separate gallery test delivered the last of seven images first and deferred six offscreen images. The two PNG fixtures used one and two additional ranges. In both cases the SHA-256 hash of all decoded pixels matched the source. A changed ETag resulted in zero bytes inserted, and a cookie-bearing request triggered no range. No production site or daily browsing profile was involved.
