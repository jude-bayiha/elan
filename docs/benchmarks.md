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

The `--zip` harness installs a temporary extension through Marionette on a loopback address. It avoids the dedicated launcher's debugging preferences and HTTP/1.1 connection increase. Most scenarios add probes to their disposable copy. The ZIP for everyday use contains no test instrumentation.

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
