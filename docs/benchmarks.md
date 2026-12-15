# Reproducing browser benchmarks

Run these commands from the repository root with native Firefox. Tests use disposable profiles, a local server and a generated PNG. HTTPS requires OpenSSL and NSS `certutil`. The harness removes the temporary certificate and test trust authority with each profile. The test page requests twelve stylesheets delayed by 100 ms and a 1.32 MiB image. The first series caps image transfers at 768 KiB/s per request. The `fast` variants remove the cap. Each run verifies decoding through the last row.

```bash
python3 -m tests.firefox_demo --https direct parallel parallel direct direct parallel
python3 -m tests.firefox_demo --https direct-fast fast fast direct-fast direct-fast fast
python3 -m tests.firefox_demo --https changed wrong cookies private ignore no-host repeat paused archive large
python3 -m tests.firefox_demo --https --zip parallel paused cookies no-host repeat wrong
python3 -m unittest tests.test_policy tests.test_journal tests.test_browser_host
python3 -m tests.firefox_demo --https --zip medium medium-fast versioned cdn-transform cdn-vary cdn-late-query
python3 -m tests.firefox_demo --https --zip cookies-signed cdn-unknown cdn-implicit cdn-change-policy cdn-multiple
python3 -m tests.firefox_demo --https --zip cdn-refresh cdn-unchanged
python3 -m tests.firefox_demo --https --zip report control nolog blocked startup early-pause mid-pause
python3 -m tests.firefox_demo --https --zip cdn-parallel cdn-size cdn-signed cdn-private cdn-denied cdn-veto
python3 -m tests.firefox_demo --https --zip cdn-connect cdn-shared cdn-control cdn-late cdn-budget
python3 -m tests.firefox_demo --https --zip gallery-tabs gallery-small gallery-queue
python3 -m tests.firefox_demo --https --zip gallery-control gallery
python3 -m tests.latence
python3 -m tests.firefox_demo --https --zip shared-control shared shared shared-control shared shared-control
```

The `--zip` harness installs a temporary extension through Marionette on a loopback address. It avoids the dedicated launcher's debugging preferences. The dispatch cases ending in `8` explicitly test eight connections. Most scenarios add probes to their disposable copy. The ZIP for everyday use contains no test instrumentation. Historical hint experiments explicitly opt in for their session.

## Priority before sending

The [dispatch fixture](../tests/dispatch.py) asks how early the user can see or use content when the browser requests the same bytes in a different order. It uses an isolated HTTPS server and headless Firefox. A warm-up page clicks a link, then a new document requests eager images. All assets are private, require the page cookie and use a query string or an application URL. The server checks that each original GET arrives once with its cookie, without any byte ranges or prefetch markers. It checks the body count against the expected size. The page decodes every image, checks its dimensions and final row, and reports any hint elements. The harness also checks on-demand decisions and the absence of test addresses and cookie values from the journal.

Run the short checks separately. The first two use the same gallery with and without a grant. `route` uses a reserved test hostname reachable only through the configured local fixture. Its CONNECT handler serves the test TLS session itself and opens no upstream connection.

```bash
python3 -m tests.firefox_demo --https --zip dispatch-last-default dispatch-last-active
python3 -m tests.firefox_demo --https --zip dispatch-responsive8-active dispatch-responsive8-control responsive
python3 -m tests.firefox_demo --https --zip dispatch-cached8-active dispatch-revalidate8-active
python3 -m tests.firefox_demo --https --zip dispatch-front8-active dispatch-mixed8-active dispatch-back8-active
python3 -m tests.firefox_demo --https --zip dispatch-route-control dispatch-route-active
python3 -m tests.firefox_demo --https --zip dispatch-empty-active dispatch-unplaced-active dispatch-stall-active
python3 -m tests.firefox_demo --https --zip cdn-pages-demand cdn-pages-demand-repeat cdn-pages
python3 -m tests.permission_cycle
python3 -m tests.permission_cycle --stress
python3 -m tests.navigation_signal
```

[The permission check](../tests/permission_cycle.py) installs an unmodified ZIP, opens the extension's own panel and clicks its checkbox twice. Only this headless process enables Marionette access to extension pages. Only its disposable profile simulates acceptance of Firefox's permission prompt. A reload verifies the state, then a new gallery verifies the effect of granting and revoking. The optional `--stress` run repeats this sequence on the eight-slot gallery and all three large-file scenarios. Both visits use the same profile, so the times are functional checks and do not enter the matched series.

[The navigation check](../tests/navigation_signal.py) instruments a temporary copy. It compares the notice with the browser's document and image callbacks, checks an untrusted event, exercises a client-side transition, and runs with the Navigation API absent. An earlier callback establishes ordering. It does not measure time saved.

For the full series, use a quiet machine. The [HTTP/2 fixture](../tests/http2_fixture.py) needs the optional `h2` package. Run the article checks after installing this dependency. The HTTP/1.1 cases require only the usual project dependencies. Run one command at a time.

```bash
python3 -m venv --system-site-packages .venv
.venv/bin/python -m pip install h2==4.3.0
.venv/bin/python -m tests.firefox_demo --https --zip dispatch-article8-active dispatch-articlefarh2-active
.venv/bin/python -m tests.mesure_dispatch > /tmp/elan-dispatch.json
.venv/bin/python -m tests.mesure_connexions > /tmp/elan-limits.json
```

[The main series](../tests/mesure_dispatch.py) runs 354 trials across 23 cases (six trials per arm) with fresh profiles and the same server clock in all arms. It alternates two arms or uses all six permutations of three arms. Seven additional group-zero functional checks bring the total to 361 runs. They are excluded from the medians. Standard error prints each sample. An optional `--work-dir` reuses results under a fingerprint of the Firefox and Python versions, extension package, native helper, HTTP/2 library and main fixture files. Omit this option for an independent run.

| Arm | Configuration |
| --- | --- |
| `plain` | Same Firefox binary without the extension |
| `active` | Optional permission granted in the disposable manifest, hints off |
| `control` | Same grant, active measurements with scheduling and acceleration suspended |
| `default` | Unmodified ZIP, no optional grant, hints off |

**Timing.** The clock starts at the scripted click. `selected_ms` ends after the target image's load event and successful decode. `ready_ms` measures the moment a script, JSON response or computed CSS property enables a button. `paint_ms` is first contentful paint. `largest_ms` is the provisional largest contentful paint reported 350 ms after all images decode. `load_ms` ends at the navigation load event and `all_ms` at the last decoded image. The dynamic case inserts its images 400 ms after a timer starts and changes the route with `pushState`, so the initial load event can precede every image. `first_ms` and `selected_start_ms` are server observations relative to receipt of the document request. In application cases `asset_sent_ms` is the end of the server's last application response and `first_image_ms` marks receipt of the first image request on the same clock. With six trials the nearest-rank p90 equals the maximum.

**Link model.** The HTML, images and app asset share a 500,000 B/s clock in 4,096-byte blocks. The server waits 60 ms before the document and each asset response. Only the two cache cases reuse a file from an earlier page. Header, TLS and warm-up bytes are outside the body count. The fast case uses 12,500,000 B/s with no image delay. The stall case delays visible headers by 1,800 ms. HTTP/2 uses one connection with equal treatment of active streams. Real CDNs, caches, congestion control, connection reuse, loss and browser priorities can change these outcomes.

**Placement.** The normal case places one visible 160 × 128 image after nineteen other images of the same size. Stress cases put six or eight much larger images (1,024 × 512, about 1.5 MiB each) ahead of that small image. The seven-image page is identical with both connection limits. The same fixture moves four visible boxes to the front, middle and end of 28 small GETs. It checks their positions and times the last visible decode. All three variants have equal body sizes.

**Cache.** In `cached8` and `revalidate8`, the preceding page displays the target image and waits for its decode. Both pages use a private session cookie. The server serves the image body exactly once across the two pages. It checks for no second request when the copy is fresh and for one matching `If-None-Match` request with a 304 response when validation is required. All image decodes and final pixels must still match. Request and byte counts cover only the measured page. In these tests Firefox 162 could send the validator without exposing it in the extension's request headers. A prioritized validation can hold other requests until the 304 arrives.

**Article.** Four cases combine a render-blocking stylesheet, a deferred script, a JSON fetch and twenty photos. The script checks the returned data and computed style, attaches a handler and enables a button. The center of the button must pass hit testing before the script clicks it. Only the handler can record `ready_ms`. Each sample records `both_ms` as the later of this event and the visible photo's decode. The median is calculated from those paired times. `asset_ends_ms` records server completion of CSS, script and JSON in that order. The first file index is −1 for the stylesheet, −2 for the script and −3 for JSON.

The same article uses eight HTTP/1.1 slots (`article8`, `articlefar8`) or a single HTTP/2 connection (`articleh2`, `articlefarh2`). The two `far` cases impose a 400 ms delay on the HTML and every response in place of 60 ms. These are controlled response delays. They do not emulate TLS setup, variable radio conditions or packet loss.

### Measured results in 0.11.1

[Download the summaries and all 361 samples](../mesures/priorite-011.json). These tests used Firefox 162.0 on Linux. Within each row, the server delivered the same number of requests and body bytes in every mode. No page requested a speculative resource or an additional byte range. The first three timing columns are medians in milliseconds from the click. A dash means that no control was run for that case.

- On the article, the target requires both a decoded photo and a successful button click.
- For the last three rows, the target is a working button. The thumbnail rows require all four visible images.
- Other targets are single visible images. The final column always ends at the last image decode. On a page with a late handler, that can precede the button click.

| Target | Firefox | Control | Priority | Runs with deferrals (of 6) | All images, Firefox → priority |
| --- | ---: | ---: | ---: | ---: | ---: |
| Article, HTTP/1.1 at 60 ms | 2,374.5 | 1,941.5 | 561.5 | 6 | 2,950.5 → 2,985.5 |
| Article, HTTP/1.1 at 400 ms | 3,685 | 3,304.5 | 1,589 | 6 | 4,589.5 → 4,292 |
| Article, HTTP/2 at 60 ms | 2,848.5 | 2,865 | 521.5 | 6 | 2,846 → 2,948 |
| Article, HTTP/2 at 400 ms | 3,567.5 | 3,573.5 | 1,528.5 | 6 | 3,512.5 → 3,988 |
| 20 photos, last in markup, 8 HTTP/1.1 connections | 1,860 | 1,834 | 331 | 6 | 2,639 → 2,685.5 |
| 20 photos, last in markup, 6 connections | 1,434.5 | 1,424.5 | 340 | 6 | 2,650.5 → 2,707 |
| 20 photos, one HTTP/2 connection | 2,655.5 | 2,678.5 | 325 | 6 | 2,656 → 2,679 |
| 20 photos, first in markup | 831.5 | — | 325.5 | 6 | 2,648 → 2,700 |
| 20 photos added by the app after 400 ms | 1,794.5 | 1,826 | 724 | 6 | 3,037.5 → 3,111 |
| One photo | 292.5 | — | 306.5 | 0 | 292.5 → 306.5 |
| One fresh cached photo, 19 new photos | 93.5 | 104 | 105.5 | 0 | 2,521.5 → 2,556 |
| One revalidated photo, 19 new photos | 180 | 205.5 | 214.5 | 6 | 2,523 → 2,610.5 |
| Four of 28 thumbnails, visible set first | 265 | — | 290 | 0 | 569 → 592.5 |
| Four of 28 thumbnails, mixed order | 346 | — | 273 | 6 | 570.5 → 575.5 |
| Four of 28 thumbnails, visible set last | 376 | — | 276 | 6 | 581 → 581 |
| 20 photos at 100 Mbit/s | 192 | — | 140.5 | 6 | 306 → 341 |
| Visible response held for 1.8 s | 2,761.5 | — | 2,587 | 6 | 2,761.5 → 2,912.5 |
| Six large files, 8 connections | 1,125 | — | 318 | 6 | 19,180 → 19,215.5 |
| Same six large files, 6 connections | 19,179 | — | 325.5 | 6 | 19,179 → 19,223 |
| Eight large files, 8 connections | 25,474.5 | — | 331.5 | 6 | 25,474.5 → 25,523 |
| Button waiting for JavaScript | 492.5 | 502.5 | 265.5 | 6 | 2,734.5 → 2,783 |
| Button waiting for JSON | 516 | 507.5 | 258.5 | 6 | 2,739 → 2,776 |
| Button waiting for CSS | 249 | 261 | 255 | 6 | 2,775 → 2,782 |

**What improved.** Each article made 24 requests for 1,336,376 bytes. All 24 matched pairs reached the joint target earlier with priority. On HTTP/1.1 at 60 ms, the last of the six priority runs to reach it took 569 ms. The fastest Firefox-only run took 1,932 ms. First contentful paint barely moved (319.5 to 321 ms). With HTTP/2 and equal stream weights, a stylesheet competing with the gallery finished sooner. First paint moved from 1,481.5 to 379.5 ms. Stream priorities on a real server can differ.

**Where the large ratios come from.** With six large images occupying six HTTP/1.1 slots, the server received the small visible request 18,962 ms after the document request. With priority, it arrived after 123.5 ms. The same seven images with eight slots left room for that request after 147 ms even without Élan. With all eight slots occupied, priority moved visible decode forward by 25,143 ms. The last image finished 48.5 ms later by difference of medians, with paired delays of 33 to 62 ms. These savings describe a specific queue. The link still carried the same 12,653,861 bytes in the eight-slot stress case.

**Costs and exceptions.** The single photo, fresh cache hit and already leading thumbnails had no deferrals. Their median times increased by 14, 12 and 25 ms respectively. Priority added 34.5 ms for a revalidated target. The slow-response HTTP/2 article finished its images 475.5 ms later even though the joint target was ready 2,039 ms earlier. In the last-thumbnail case visible completion improved by 100 ms and total image time stayed the same. Small differences can include browser and test noise. A control run can have a different request order from plain Firefox. The sample count is too small to predict rare delays or a speedup for an arbitrary site.

### Firefox connection limits

[The limit experiment](../tests/mesure_connexions.py) uses the same server and ZIP. Only the disposable profile's `network.http.max-persistent-connections-per-server` preference changes within each case and mode. The case names retain the original fixture names. The recorded `limit` overrides the numeric suffix. Four blocks test 8, 9, 10 and 12 in a balanced order. Each limit occupies every position once and precedes each other limit once. Each pair compares Firefox alone with priority enabled. The pair order reverses in alternate blocks. This makes 128 fresh profiles across four scenarios, with four samples per limit and mode.

`peak_images` counts image responses in progress together on the server, including time waiting to send headers. It can include multiple streams of one HTTP/2 connection. The runner checks that all limits and both modes received the same files and byte counts within each scenario. `selected_start_ms` measures when the server received the target request relative to the document request. The user-facing times still start at the scripted click.

[All 128 limit samples](../mesures/connexions-011.json) come from a separate run on the same Firefox 162.0 build as the main series. Each cell reads **Firefox alone → priority**. Timings are medians in milliseconds. The target is the visible photo, plus a working button on the article. The first three scenarios use HTTP/1.1. The final case uses a single HTTP/2 connection.

| Scenario | Limit | Peak images | Request reached server | Target ready | Last image |
| --- | ---: | ---: | ---: | ---: | ---: |
| Eight large photos + target | 8 | 8 → 8 | 25,166 → 119.5 | 25,488 → 322 | 25,488 → 25,512 |
| Eight large photos + target | 9 | 9 → 9 | 165 → 117.5 | 1,400 → 319 | 25,477.5 → 25,504 |
| Eight large photos + target | 10 | 9 → 9 | 164.5 → 120 | 1,407 → 323 | 25,482.5 → 25,512 |
| Eight large photos + target | 12 | 9 → 9 | 164.5 → 121.5 | 1,406.5 → 325 | 25,478 → 25,508 |
| 20 similar photos | 8 | 8 → 8 | 986 → 125.5 | 1,896.5 → 328 | 2,645 → 2,684.5 |
| 20 similar photos | 9 | 9 → 9 | 1,114.5 → 126.5 | 2,123 → 328 | 2,651 → 2,686.5 |
| 20 similar photos | 10 | 10 → 10 | 1,200.5 → 127 | 2,337 → 329 | 2,646 → 2,687 |
| 20 similar photos | 12 | 12 → 12 | 241 → 126.5 | 1,714.5 → 328 | 2,643.5 → 2,687 |
| Article, 400 ms delay | 8 | 8 → 8 | 2,358.5 → 984 | 3,702 → 1,589.5 | 4,601.5 → 4,289 |
| Article, 400 ms delay | 9 | 9 → 9 | 979 → 982 | 3,492 → 1,591 | 4,601 → 4,128 |
| Article, 400 ms delay | 10 | 10 → 10 | 1,786 → 983.5 | 3,928.5 → 1,589 | 4,317 → 4,128.5 |
| Article, 400 ms delay | 12 | 12 → 12 | 975 → 982 | 2,810.5 → 1,588 | 4,179.5 → 4,099 |
| 20 similar photos, HTTP/2 | 8 | 20 → 20 | 131 → 127 | 2,653.5 → 330 | 2,654 → 2,692.5 |
| 20 similar photos, HTTP/2 | 9 | 20 → 20 | 137 → 129.5 | 2,663 → 336.5 | 2,663 → 2,692 |
| 20 similar photos, HTTP/2 | 10 | 20 → 20 | 132.5 → 135.5 | 2,657 → 341.5 | 2,658.5 → 2,701 |
| 20 similar photos, HTTP/2 | 12 | 20 → 20 | 129.5 → 128 | 2,650 → 334 | 2,651 → 2,693 |

**Interpreting the ceiling.** Without priority, a ninth slot let the small visible request start alongside eight large images. After that, adding more slots did little on this nine-image page. With 20 similar photos, increasing the limit from eight to ten actually added 440.5 ms to median visible completion. The result at twelve varied from 1,706 to 2,458 ms. All four settings allowed twenty simultaneous responses on the multiplexed fixture.

**Trade-offs.** With priority, the median time to the article's joint target differed by just 3 ms across these settings. Its last image finished 190 ms earlier at twelve than at eight. The small sample includes two slower priority runs. At twelve slots the stress case took 1,053 ms for the target when the scheduler examined seven of nine images. At ten slots the article took 3,045 ms when the browser delivered two groups and the deferred images reached their deadlines. The data support trying priority before raising the ceiling. They do not establish a universal best limit.

## Execution inside the native helper

Use a full checkout containing [the 0.10.0 baseline](https://github.com/jude-bayiha/elan/commit/1e96069f2bb61d366070ddf993698d500b68ef34). Run the [helper benchmark](../tests/mesure_execution.py) on an idle machine.

```bash
python3 -m tests.mesure_execution
```

The runner installs each revision under its own temporary home directory. It uses ten alternating pairs per log size. Every run starts a new process, checks readiness, writes a startup record, plans and verifies a range, requests the first report, repeats it, then records one page and requests another report. The runs use synthetic schema 8 data with 100 pages in one file or 1,000 across two files. Each request includes both native messaging pipes and decoding the response. All fields must agree before and after the append. The test excludes panel rendering, network traffic and time inside a website.

[Packaged helper results](../mesures/execution-010.json) with system Python 3.15.2. Each timing cell gives the median and nearest-rank p90 in milliseconds. The factor divides the baseline median by the updated median before rounding.

| Pages | Operation | 0.10.0 | Updated | Factor |
| ---: | --- | ---: | ---: | ---: |
| 100 | Process launch through verification | 176.56 / 186.22 | 48.87 / 50.71 | 3.61× |
| 100 | First report | 17.98 / 21.15 | 21.36 / 27.70 | 0.84× |
| 100 | Repeat report | 16.30 / 17.65 | 1.37 / 1.50 | 11.86× |
| 100 | Write one page and report | 20.27 / 21.85 | 1.89 / 2.31 | 10.72× |
| 1,000 | Process launch through verification | 169.86 / 187.52 | 52.27 / 60.10 | 3.25× |
| 1,000 | First report | 188.71 / 201.72 | 161.10 / 173.20 | 1.17× |
| 1,000 | Repeat report | 181.49 / 191.29 | 4.94 / 5.40 | 36.70× |
| 1,000 | Write one page and report | 179.14 / 185.41 | 5.65 / 6.19 | 31.68× |

The network-free helper can start without importing the downloader or site packages. [Incremental reporting](firefox.md#how-reports-stay-up-to-date) reuses validated totals across requests on one connection. On 100 pages, building the first report took 3.38 ms longer in this run. The repeat gains apply to **Bilan** requests on the same connection. Page rendering is asynchronous with respect to logging.

To measure your own log, pause browsing and run `python3 -m tests.mesure_execution --local` from a trusted checkout. Both helpers read the existing files directly. This variant sends only a ping and two report requests per process. It measures launch through the first report and then the second request alone. It outputs timings and experimental metadata locally and aborts if the reports differ. Keep personal results out of the repository.

## Finding a visible control

Run `python3 -m tests.controles` from the same checkout. The [fixture](../tests/controles.py) exposes the two versions of the private detector to the same disposable Firefox page. It uses real DOM queries and the extension's visibility predicate, with ten alternating pairs per layout. Batches are calibrated separately for clock resolution. Sixteen additional markup cases check the expected answers on both a subtree and the document. The benchmark isolates the function in the page context. It excludes extension messaging, browser isolation overhead, page rendering and application startup.

[Firefox 162 results](../mesures/controles-010.json) in microseconds per call. Each cell gives the median and p90 of the ten batch averages.

| Layout | Elements | 0.10.0 | Updated |
| --- | ---: | ---: | ---: |
| Small group | 40 | 8 / 14.5 | 3.38 / 5 |
| First link visible | 5,600 | 742.5 / 810 | 3.44 / 3.44 |
| Disabled button before the links | 5,601 | 822.5 / 1,005 | 6.17 / 6.56 |
| First 40 links hidden | 5,601 | 850 / 960 | 162.5 / 165 |
| First two controls far apart | 5,701 | 840 / 1,005 | 697.5 / 855 |
| Only link at the end | 5,601 | 705 / 835 | 625 / 695 |
| No controls | 6,300 | 837.5 / 895 | 742.5 / 810 |

The detector can now finish at the first eligible element and walk nearby controls without allocating every match. It still checks at most 40 controls. A gap of twelve unrelated elements returns the search to the selector engine. The large ratio for a visible first link saves about 0.74 ms per call on this layout.

## Click to first paint

The [local site](../tests/document.py) explores how early work changes the time a reader waits *after* a click. **The test site supplies the hints.** The ordinary extension runs unchanged in every arm. Élan does not predict or request the next HTML document on real sites.

```bash
python3 -m tests.mesure_document
python3 -m tests.firefox_demo --https --zip html-early-direct html-early html-miss html-no-store
python3 -m tests.firefox_demo --https --zip html-cookie html-omit html-disabled
```

The [runner](../tests/mesure_document.py) starts a fresh Firefox profile for each of 50 HTTPS visits and seven separate checks. The five main scenarios each occupy every position twice. They share the same simulated 4 Mbit/s body limit per session. The site delays a 24 KiB article by 1,200 ms and an optional 96 KiB blocking script by 200 ms. A [prefetch hint](https://developer.mozilla.org/en-US/docs/Web/HTML/Reference/Attributes/rel/prefetch) is inserted 250 ms after the landing page loads in the relevant arms. A scripted click follows at 2,400 ms in all five arms. A second scripted click at article load checks that the button responds. The runner validates content, script execution, foreground state, timing agreement with the journal and zero extension preloads.

Click timings use a shared clock across navigations. Session timings include the landing page and reading delay. Body counts are successful server writes for destination files, including abandoned and unused requests. They exclude TLS, headers, the fixed landing page and the test harness. A cancelled request can send only part of a body. Treat each separate check as a behavior probe.

[Firefox 162 samples](../mesures/document-010.json) with Élan 0.10.0. Durations are in milliseconds. Each cell is a median across ten fresh profiles unless marked p90.

| Target | Site prepares | Click to FCP | p90 | Click to button response | Landing to target FCP | Target bodies |
| --- | --- | ---: | ---: | ---: | ---: | ---: |
| Article | Nothing | 1,258 | 1,273 | 1,272 | 3,736 | 24 KiB |
| Article | HTML | 48.5 | 70 | 45 | 2,523.5 | 24 KiB |
| Article with script | Nothing | 1,684 | 1,694 | 1,679 | 4,161 | 120 KiB |
| Article with script | HTML | 483.5 | 497 | 476.5 | 2,959.5 | 120 KiB |
| Article with script | HTML and script | 84.5 | 97 | 82 | 2,561.5 | 120 KiB |

Preparing both resources cut the median post-click wait by a factor of 19.9. The median elapsed time from the landing navigation fell by 38.4%. The correct prediction moved transfers into reading time. Every main visit fetched each file exactly once. These cases assume a known destination, cacheable responses, enough time before the click and no competing work. The script sets a flag and has minimal execution cost.

The separate cases illustrate why speculative document requests remain confined to this fixture.

- A wrong prediction transferred 48 KiB for a 24 KiB article. With `no-store`, Firefox abandoned the hinted response after 8 KiB of server writes and fetched the 24 KiB again.
- A click at 500 ms started a second request. The server completed only one body. Click to paint took 1,256 ms against 1,245 ms without hints. Disabling Firefox prefetch yielded one ordinary request.
- A same-origin hint marked `crossorigin="anonymous"` still carried a synthetic HTTP-only cookie. A [fetch with omitted credentials](https://developer.mozilla.org/en-US/docs/Web/API/RequestInit#credentials) withheld the cookie, then navigation sent it and needed a second full transfer. Treat a speculative request as a real visit to the server. Browser behavior may vary.

## Private gallery coverage

The [traffic test](../tests/traffic.py) installs the unmodified ZIP and waits for the native host before navigating. A private HTTPS page sets a test cookie and loads 20 images, a script through a redirect, a frame with its own script and styles, and an initial data request. The page starts more downloads and sends two POST requests after the initial report.

```bash
python3 -m tests.firefox_demo --https --zip traffic
```

The server must see the main document, 27 initial resource requests and 14 later requests. Every expected path must occur exactly once. The journal must count all 41 resource starts, exclude all 20 initial images from segmentation and omit the fixture's private strings. No additional range requests, preloads or preconnections are allowed. This test measures coverage on a known page. Third-party restrictions, private windows and requests outside Firefox's extension APIs limit visibility elsewhere.

## Three-page navigation

Version 0.10 tests whether the same late stylesheet and script can be discovered sooner on a new path. The [fixture](../tests/navigation.py) uses two loopback HTTPS origins. It transfers response bodies at a combined 500,000 bytes/s (4 Mbit/s). It delays HTML by 120 ms, the script that discovers dependencies by 550 ms, and each external response by 65 ms. The dependencies are a 16 KiB stylesheet and a 96 KiB versioned script. Both allow anonymous public reuse and have a zero freshness lifetime. A gallery of 350 hidden image elements with no sources precedes the dependencies.

Run the [timing series](../tests/mesure_navigation.py) on an idle machine. Each of the six pairs alternates which mode runs first. Each run uses a clean profile and visits three different paths in the same tab. The first two visits establish whether files recur. The third tests reuse. The two modes use the same extension. Control mode disables hints and image acceleration. The timing series keeps valid loads even if predictions fail to launch.

```bash
python3 -m tests.mesure_navigation
```

The harness checks script order, the final computed color, request counts and per-origin body sizes. Body counts exclude headers, TLS and harness traffic. Session load time sums the three navigation load times, excluding pauses between pages. A blank test page prepares the extension before each session. It stays out of measurements.

The [raw measurements](../mesures/navigation-010.json) come from Mozilla Firefox 162.0 on Linux. Values are medians in milliseconds. The final column gives the relative change in the median with Élan enabled.

| Metric | Control | Active | Change |
| --- | ---: | ---: | ---: |
| Third page, first byte | 127 | 125 | -1.6% |
| Third page, first contentful paint | 1,120 | 793.5 | -29.2% |
| Third page, load event | 1,101 | 784.5 | -28.7% |
| Sum of three loads | 3,288 | 2,981.5 | -9.3% |

First contentful paint improved in all six pairs. Paired savings ranged from 278 to 363 ms. Each third page transferred 5,206 bytes from the document origin and 114,688 bytes over two requests to the external origin. Each full session transferred 359,744 bytes. On every active third page, Élan inserted a connection hint before the first HTML byte and both predicted files matched. The first-byte difference was small and changed sign between pairs.

The separate miss case omits both dependencies on the third page. The server still sent 114,688 bytes (112 KiB) over two unused requests. The fourth page received no preloads. This test demonstrates the cost of one miss. It cannot estimate the frequency of misses during everyday browsing.

A preliminary invocation stopped after one complete pair. Its third-page FCP was 1,112 ms in control mode and 920 ms in active mode. Load times were 1,111 and 913 ms. The process exited before producing session totals. The table uses the complete six-pair run.

The fixture deliberately hides necessary resources until late in parsing. A page that declares its files early, serves them from a fresh cache or uses different assets on every route can see little benefit. Browser load can precede the next paint. Preparing an external connection while waiting for the document does not change the time the document server spends producing HTML. The experiment combines preconnection and preload. It cannot isolate how much either contributed.

Run the integration scenarios separately. They require the expected hints and check both the browser and the server. The delayed event tests change the test extension's event delivery in a disposable profile. The timing series uses the normal event handlers.

```bash
python3 -m tests.firefox_demo --https --zip cdn-pages cdn-pages-control cdn-pages-miss cdn-pages-repeat cdn-pages-change
python3 -m tests.firefox_demo --https --zip cdn-pages-private cdn-pages-query cdn-pages-vary cdn-pages-unknown cdn-pages-fast
python3 -m tests.firefox_demo --https --zip cdn-pages-delayed cdn-pages-settle cdn-pages-timeout
python3 -m tests.firefox_demo --https --zip cdn-alias cdn-alias-chain cdn-alias-private cdn-alias-cookie cdn-alias-token cdn-alias-final
python3 -m tests.firefox_demo --https --zip cdn-detached cdn-render-burst cdn-render-rapid
```

`cdn-pages-delayed` delays document policy by 250 ms. `cdn-pages-fast` finishes loading before the policy arrives. `cdn-pages-settle` and `cdn-pages-timeout` deliver completion events 60 and 270 ms after the report. Only the first can confirm pending files. The redirect cases allow a single eligible public alias and reject longer chains or sensitive endpoints. `cdn-detached` removes the script element after execution and checks that Firefox receives only an origin hint on the next visit.

`cdn-render-burst` inserts 350 hidden nodes, finishes one Fetch call immediately before a route change and keeps a second call active across it. Both visits must record the two timing windows separately, count the view's own data calls once, and report neither DOM nor network truncation.

## React and Svelte

These optional [test apps](../tests/frameworks/) require the HTTPS tools above and the font described under [rendering](#rendering). Initial setup uses Node.js, npm and the package registry. Dependencies and generated files stay in a temporary directory outside the extension.

```bash
workdir=$(mktemp -d)
cp tests/frameworks/* "$workdir/"
(
  set -e
  cd "$workdir"
  npm install --ignore-scripts --no-audit --no-fund react@19.1.1 react-dom@19.1.1 svelte@5.38.10 esbuild@0.25.10
  node compile.mjs
  ./node_modules/.bin/esbuild react.jsx svelte.js --bundle --minify --format=esm --jsx=automatic --outdir=dist
)
ELAN_FRAMEWORKS="$workdir/dist" python3 -m tests.firefox_demo --https --zip cdn-render-react cdn-render-svelte
```

React must hydrate the server-rendered button without replacing it. Svelte must create it in an empty container. A test click after hydration or mounting records the time from navigation start until the handler acknowledges it. This verifies responsiveness at that instant. It cannot establish the earliest possible response time. The extension never clicks controls during ordinary browsing.

After the initial report, another click changes the path, imports a module and requests data. The server delays those responses by 80 and 340 ms respectively. The harness checks every 20 ms for the button to display **Vue 2**. Each visit must request each file only once. Élan must associate a separate `vue` record with each document, identify both requests and avoid treating the loading indicator as the final view.

### Version 0.9

Run the commands sequentially on an idle machine. Each alternates mode order across three pairs of fresh profiles. Each profile visits the same path twice.

```bash
ELAN_FRAMEWORKS="$workdir/dist" python3 -m tests.mesure_rendu --application react
ELAN_FRAMEWORKS="$workdir/dist" python3 -m tests.mesure_rendu --application svelte
```

The local server deliberately delays discovery of the stylesheet and public versioned module by 550 ms. The external origin shares 500,000 bytes/s across response bodies. Values are medians in milliseconds from Firefox 162.0, with three observations per mode.

| Application | Mode | First visit, button | Return, first paint | Return, button | Return, click to second view |
| --- | --- | ---: | ---: | ---: | ---: |
| [React 19](../mesures/react-09.json) | Control | 1,342 | 87 | 1,210 | 577 |
| React 19 | Active | 1,326 | 63 | 656 | 532 |
| [Svelte 5](../mesures/svelte-09.json) | Control | 869 | 696 | 864 | 574 |
| Svelte 5 | Active | 903 | 699 | 686 | 514 |

Both modes transferred the same external response body bytes on return visits, 203,419 for React and 48,765 for Svelte. Élan requested CSS and the module earlier. Svelte first paint differed by 3 ms and its initial button response took 34 ms longer in active mode. Three pairs cannot establish whether these small differences or the transition timing changes are reproducible. The test does not model Wi-Fi loss or real sites.

These scenarios run without Node.js. They cover the views panel, control mode, exclusion of modules with additional imports, rapid view replacement and deferring an image range during a data request.

```bash
python3 -m tests.firefox_demo --https --zip cdn-render-app cdn-render-app-control cdn-render-graph cdn-render-rapid priority-view
```

## Rendering

Install `fc-list` and a TrueType font of at most 260,000 bytes containing the letter A, such as Caladea. The local server reads the font from `/usr/share/fonts`. The repository ships no font files.

```bash
python3 -m tests.firefox_demo --https --zip priority-html priority-script
python3 -m tests.firefox_demo --https --zip cdn-render cdn-render-control cdn-render-private cdn-render-guard
python3 -m tests.mesure_rendu
```

For each priority test, the server waits for the image request and holds the end of the HTML or the script body for 320 ms. The image must decode and no extra range may start before release.

The [rendering fixture](../tests/rendu.py) uses two local HTTPS origins sharing 500,000 bytes/s. A script delays discovery of CSS and a public script by 550 ms. Each request to the second origin waits another 65 ms. The page checks the applied color, font, Fetch response and script execution order. The server counts requests by file. The `private` and `guard` variants exercise private responses, a script with integrity metadata and a font URL with a sensitive parameter.

### Versioned files in 0.8

```bash
python3 -m tests.firefox_demo --https --zip cdn-render-build cdn-render-build-control cdn-render-query
python3 -m tests.firefox_demo --https --zip cdn-render-connect cdn-render-referrer
python3 -m tests.firefox_demo --https --zip cdn-render-chunked cdn-render-cors cdn-render-blind
python3 -m tests.mesure_rendu --versions
```

The `build` scenario uses CSS with `?version=3.8.1`, a classic script with `?v=0a4c17bf` and a TrueType font served with a legacy MIME type. The [0.8 results](../mesures/rendu-08.json) and [0.7 results](../mesures/rendu-07.json) each cover three alternating pairs on Firefox 162. Each run starts a fresh profile and visits twice. Control mode uses the same extension with acceleration disabled. All times below are medians in milliseconds.

| Metric | 0.8 control | 0.8 active | 0.7 control | 0.7 active |
| --- | ---: | ---: | ---: | ---: |
| First visit, load | 1,203 | 1,188 | 1,228 | 1,253 |
| Return, first contentful paint | 941 | 696 | 959 | 681 |
| Return, DOMContentLoaded end | 935 | 689 | 956 | 675 |
| Return, load | 939 | 692 | 958 | 679 |

Return visits showed content 245 ms earlier in 0.8 (26%) and 278 ms earlier in 0.7 (29%). The second origin served one stylesheet and one script per return visit, totaling 112,108 bytes excluding headers and TLS. The font was already available. The load event can precede paint. Neither experiment establishes a first-visit benefit. The artificial delay favors anticipation. Early discovery, caching or changed dependencies can remove that benefit.

The `query` variant adds a parameter on return. In `connect`, the stylesheet and script lack public sharing. In `referrer`, the server verifies that the stylesheet request omits `Referer`. The `chunked` and `cors` variants omit `Content-Length` with and without `Timing-Allow-Origin`. The extension may see sizes hidden from the site. The `blind` test hides that measurement from the extension to verify that it skips preloading.

## Historical local results

These experiments illustrate trade-offs under controlled conditions. They cannot predict performance on a particular website.

- [Version 0.5](../mesures/firefox-05.json) requested twenty 1.32 MiB images immediately at a shared 500,000 bytes/s. Only images 5 and 6 were visible. All three active runs prioritized them. Across six runs, median visible-image time fell from 17.185 to 12.039 s. Full load rose from 55.642 to 56.000 s with 107,732 extra server bytes at the median.
- [Version 0.4](../mesures/firefox-04.json) alternated four pairs of fresh profiles with two visits each. A script revealed a 295,389-byte image on a second HTTPS origin after 520 ms at 500,000 bytes/s. On return, median load fell from 1,296 to 701.5 ms (45.9%) and first paint from 795 to 654.5 ms. Each visit fetched one image and checked decoding. Overlapping waits explain the gain. The `cdn-budget` test excludes a 492,268-byte image but counts it in the 768 KiB simulation.
- Six `shared-control` and `shared` runs excluded warm-up pages. Original and extra ranges shared 500,000 bytes/s. All three assemblies succeeded with 29,290 unused bytes per run. Median load was 3,180 ms in control and 3,203 ms in active mode. Three pairs cannot establish a reproducible difference.
- [Firefox 162 over HTTPS](../mesures/firefox-https.json) ran three trials per configuration. At 768 KiB/s per request, median load fell from 2,174 to 1,331 ms and first paint from 406 to 386 ms. The server sent about 5.7% more image bytes. Without the cap, load rose from 401 to 427 ms.

Use `gallery-small` to verify that twenty small images keep their original streams, `gallery-queue` for two slower images waiting for capacity, and `gallery-tabs` for competition between visible and hidden tabs. The `early-pause` and `mid-pause` scenarios verify decoding after suspension before the first bytes and during a range. Run `python3 -m unittest tests.test_scheduler` with GJS for controlled-clock scheduling tests.
