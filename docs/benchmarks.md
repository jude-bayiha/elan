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

The `--zip` harness installs an instrumented copy through Marionette on a temporary loopback address. It avoids the dedicated launcher's debugging preferences and HTTP/1.1 connection increase. The ZIP for everyday use contains no test instrumentation.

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
