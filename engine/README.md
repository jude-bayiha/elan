# Élan Engine for Firefox

This branch is a Linux research prototype. The Python harness builds a disposable copy of an installed Firefox, adds local Gecko modules and loads a native Rust library through Firefox's existing ctypes interface. The original browser, its profiles and its connection settings stay untouched. There is no proxy, speculative fetch, certificate installation or change to browser security preferences.

Use disposable profiles and controlled test pages only. This is an internal Firefox integration, not a supported WebExtension API. It has been tested with the Fedora Firefox 162.0 build on x86-64. Firefox retains connection management, TLS, caching, content decoding and rendering.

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
