# Élan

Élan is an experimental Firefox extension for Linux that helps pages become usable sooner on slow connections. It prioritizes visible images, learns which public resources Firefox discovers late, and measures how long a page takes to respond. A separate downloader handles direct HTTP links.

[Firefox guide](docs/firefox.md) · [Benchmarks](docs/benchmarks.md) · [Downloader](docs/downloads.md) · [Roadmap](ROADMAP.md)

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

1. Open a public page and select **Élan**. Check first paint and when visible images finish loading.
2. Open **Rendu** (rendering) to inspect HTML timing and requests for styles, scripts, fonts, images and data before first paint.
3. In **Réseau** (network), watch HTTP request counts before and after the initial report. Compare the time before sending the HTML request with the wait for the first byte of its response.
4. In **Décisions** (decisions), inspect which resources qualified for preloading and why others were excluded. Reload the same path or visit three different public pages of the same site in one tab.
5. Navigate within an application without reloading the document. **Vues** (views) shows the first visible change, estimated stability and network activity.
6. Enable **Mode témoin** (control mode), reload and repeat. Alternate modes over several runs. Use **Bilan** (summary) or `./elan --stats` to compare timings and unused bytes.

The [first paint diagnostic](docs/firefox.md#how-much-can-faster-rendering-help) in `./elan --stats` estimates how much faster each visible page could paint if the time to its first byte stayed the same. Run it locally without sharing your logs.

## How it works

On a page with twenty photos, only two may be visible. The [scheduler](firefox/scheduler.js) gives those two priority when another request might help. Firefox continues the original download while the [local engine](elan_dl/browser_host.py) checks the byte ranges. A successful assembly tells you that Firefox used some parallel data. Compare elapsed times to see whether that helped.

On repeat visits, Élan can preload a public stylesheet, font, script, versioned module or image. Version 0.10 can also [reuse evidence across paths](docs/firefox.md#moving-between-pages) and recognize a single public redirect within one CDN origin. After two different pages both use the same eligible late stylesheet or versioned script, Élan can ask Firefox to fetch it earlier on the next page. The cross-path budget is 128 KiB in estimated file sizes. **Réseau** reports unmatched predictions. The [three-page benchmark](docs/benchmarks.md#three-page-navigation) measures the potential gain and the cost of a miss.

During an in-page transition, Élan can delay extra image requests while the app imports code or fetches data. Élan never replays API calls.

The [React and Svelte tests](docs/benchmarks.md#react-and-svelte) use a synthetic click to verify that a button responds. During everyday browsing, Élan relies on visual and network signals. A visible button may still be waiting for its event handler.

The [standalone downloader](docs/downloads.md) accepts direct links from the command line or GTK window and can verify SHA-256 checksums. Neither tool increases the physical capacity of your internet connection.

## Privacy

The extension can observe HTTP and HTTPS requests and modify selected responses. It is disabled in private browsing. Requests carrying cookies or authorization headers are ineligible for segmentation. Start with public pages that contain no sensitive data.

Local logging is enabled by default. The log records timestamps, byte counts and decision codes without URLs, domains or cookies. Clear **Journal local** to stop writing new records. See [local logs](docs/firefox.md#local-logs) for retention and deletion. Keep raw logs out of public issues and pull requests.

## Development

Run `python3 -m unittest discover -v` from the repository root. GJS runs the JavaScript tests. The GUI test needs a graphical session and the GTK dependencies. See [Contributing](CONTRIBUTING.md) for testing and commit guidelines.
