# Élan

Élan is an experimental Firefox extension for Linux that helps pages become usable sooner on slow connections. It measures the time to visible content and can give a page's existing requests priority before they leave Firefox. It runs on demand, with no speculative downloads or preconnections by default. A separate downloader handles direct HTTP links.

[Firefox guide](docs/firefox.md) · [Benchmarks](docs/benchmarks.md) · [Downloader](docs/downloads.md) · [Roadmap](ROADMAP.md)

The [experimental Rust engine](engine/README.md) runs inside a disposable Firefox copy. Its HTTP/1.1 scheduling results apply to the local test fixture. The regular extension below runs independently.

## Quick start

Use Linux, Python 3.10 or newer, and Requests. Firefox integration requires a native installation of Firefox 128 or later and system Python at `/usr/bin/python3`. The desktop downloader also needs PyGObject, GTK 4.10 or later, and libadwaita 1.4 or later.

```bash
git clone https://github.com/jude-bayiha/elan.git
cd elan
./elan --help
./installer.py
./elan --firefox
```

The installer adds per-user launchers and a native messaging host. The last command opens an isolated Firefox profile. To use your usual profile, follow the [temporary installation instructions](docs/firefox.md#use-your-usual-profile). The interface currently uses French. This guide includes the labels you will see.

## Try it on a page

1. Open **Élan** in Firefox. To try request ordering, check **Priorité aux images visibles** and grant the optional **proxy** permission. This [per-request API](docs/firefox.md#priority-before-sending) lets Élan stagger individual departures. Élan provides no proxy server and preserves the route Firefox selected. Leave the box unchecked to use measurements and public image segmentation alone.
2. Reload a public page with several images. Compare **Prioritaires / décalées** (prioritized / deferred) with **Images visibles chargées** (visible image load), first paint and full page load. A page that has no competing images can legitimately show two zeros.
3. Open **Rendu** (rendering) for HTML, styles, scripts, fonts, images and data before first paint. **Réseau** (network) separates time before the document request from the wait for its response.
4. Navigate within an application. **Vues** (views) shows the first visible change, estimated stability and network activity.
5. Enable **Mode témoin** (control mode), reload and repeat. Alternate modes over several runs. In **Bilan**, choose **Priorité sans préchargement** to compare foreground medians and sample counts. The local log omits addresses, so use the same set of pages in both modes. You can also run `./elan --stats` for a breakdown by strategy. Leave the optional hints in **Décisions** unchecked for an on-demand comparison.

The [first paint diagnostic](docs/firefox.md#how-much-can-faster-rendering-help) in `./elan --stats` estimates how much faster each visible page could paint if the time to its first byte stayed the same. Run it locally without sharing your logs.

## Results on a shared connection

In a [local HTTPS test](docs/benchmarks.md#measured-results-in-0111), Firefox loaded an article with 20 photos, CSS, JavaScript and JSON at a shared 4 Mbit/s. The page needed 24 requests in every mode. On HTTP/1.1 with eight connections and a 60 ms delay per response, the visible photo and a working button were ready in **562 ms with priority** and **2,375 ms with Firefox alone**. First paint stayed near 320 ms. The last photo finished 35 ms later with priority.

These are medians of six trials per mode. Priority can cost time on a single image, a cache hit or an already well-ordered page. On the slow HTTP/2 article it added 476 ms to the last photo while the visible photo and button were ready about two seconds sooner. See the [raw synthetic measurements](mesures/priorite-011.json) for all scenarios.

## How it works

On a page with twenty photos, only two may be visible. If Firefox asks for many at once, the optional [request scheduler](firefox/dispatch.js) can let the visible photos leave first. It briefly holds only images confirmed well below the viewport. A burst of offscreen images can also yield to a pending stylesheet, script, font or data request. The original requests keep their cookies, headers, URLs and response bodies. The scheduler never needs to fetch a second copy.

The [range scheduler](firefox/scheduler.js) is independent. Firefox continues a suitable public image download while the [local engine](elan_dl/browser_host.py) checks the byte ranges. A successful assembly tells you that Firefox used some parallel data. A visible image can gain priority even if it is too small or private for segmentation.

**Optional experiment.** Enabling preloads and preconnections in **Décisions** for the current session lets Élan learn eligible public files on repeat visits and [reuse evidence across paths](docs/firefox.md#moving-between-pages). The [three-page benchmark](docs/benchmarks.md#three-page-navigation) measures the potential gain and the cost of a miss.

During an in-page transition, Élan can delay extra image requests while the app imports code or fetches data. Élan never replays API calls.

The [React and Svelte tests](docs/benchmarks.md#react-and-svelte) use a synthetic click to verify that a button responds. During everyday browsing, Élan relies on visual and network signals. A visible button may still be waiting for its event handler.

The [standalone downloader](docs/downloads.md) accepts direct links from the command line or GTK window and can verify SHA-256 checksums. Neither tool increases the physical capacity of your internet connection.

## Privacy

The extension can observe HTTP and HTTPS requests and modify selected responses. It is disabled in private browsing. With the optional [proxy permission](https://developer.mozilla.org/en-US/docs/Mozilla/Add-ons/WebExtensions/API/proxy/onRequest), Élan may briefly hold original image requests, including requests with cookies. Matching to image elements stays in the extension. Requests carrying cookies or authorization headers are ineligible for segmentation. Start with public pages that contain no sensitive data.

Local logging is enabled by default. The log records timestamps, byte counts and decision codes without URLs, domains or cookies. Clear **Journal local** to stop writing new records. See [local logs](docs/firefox.md#local-logs) for retention and deletion. Keep raw logs out of public issues and pull requests.

## Development

Run `python3 -m unittest discover -v` from the repository root. GJS runs the JavaScript tests. The GUI test needs a graphical session and the GTK dependencies. See [Contributing](CONTRIBUTING.md) for testing and commit guidelines.
