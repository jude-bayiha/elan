# Firefox with Élan

[Install the engine](../README.md#quick-start) · [Reproduce benchmarks](benchmarks.md)

## Use your usual profile

After `./installer.py`, optionally run `./installer.py --profil-principal` for your default native Firefox profile on Linux. It creates a ZIP in Downloads, an activation shortcut and a private removal record. It leaves windows open and preserves personal files.

1. Open `about:debugging#/runtime/this-firefox` in your usual Firefox window. The **Activer Élan dans Firefox** shortcut opens the same page.
2. Choose **Load Temporary Add-on…** and select **Elan-Firefox.zip** without extracting it. The extension can observe and modify HTTP and HTTPS resource loading. It is disabled in private browsing. Use public test pages without sensitive data.
3. Reload a page and open **Élan**. **Actif** means the local engine responded. The assembly count shows whether an image used parallel data.

To update a prepared ZIP, run `./installer.py` and then `./installer.py --actualiser-module`. Remove the old temporary extension on the debugging page, load the ZIP again and check for **0.9.0**. Replacing the ZIP on disk leaves the loaded copy unchanged.

Repeat [temporary installation](https://extensionworkshop.com/documentation/develop/temporary-installation-in-firefox/) after restarting stable Firefox because this prototype is unsigned. The usual profile opens no external debugging endpoint.

A separate setting allows up to eight persistent connections per HTTP/1.1 server at the next normal startup. Setup creates a single-setting `user.js` only if that file and any customization of this preference are absent. Firefox manages `prefs.js`. The setting leaves HTTP/2, HTTP/3 and Wi-Fi capacity unchanged.

To stop, remove the temporary add-on or quit Firefox. To remove the ZIP, shortcut and startup setting, run `./installer.py --retirer-profil-principal`. Files changed since setup are preserved. If Firefox has already saved the value 8, reset `network.http.max-persistent-connections-per-server` in `about:config` after removal. The dedicated profile and downloader remain available.

## Use an isolated profile

Open **Firefox avec Élan** from the application menu or run `./elan --firefox` after installation. This profile has separate history and cookies. The launcher leaves your usual profile untouched.

## Read the panel

Select the green double-chevron icon in the toolbar or extensions menu. The panel lists the version, time to first byte, first contentful paint (FCP), initial load, preconnections, preloads, ranges and successful assemblies. The badge counts successful assemblies. Reported bytes exclude hidden sizes and additional Élan requests.

**Rendu** (rendering) separates document response, FCP, HTML parsing and DOMContentLoaded completion. [Largest Contentful Paint](https://developer.mozilla.org/en-US/docs/Web/API/LargestContentfulPaint) is provisional at reporting time. A dash indicates missing or indistinguishably short timings.

| Column | Meaning |
| --- | --- |
| Total | Observed resource entries |
| Avant | Requests started before FCP |
| Durée | Time with at least one request in that family active before FCP |
| Anticipé | Preloads requested by Élan |

Two scripts active from 100–400 and 300–700 ms with FCP at 600 ms contribute 500 ms together. Other families may overlap the same interval. Hover over a row for visible bytes and missing sizes.

**Décisions** (decisions) explains selection for JavaScript, CSS and fonts. Choose **Cette page** for this tab, even with logging disabled, or **Journal local** for recorded active pages. Control mode measures rendering without selecting files.

- On the first visit, inspect retained files. Early discoveries have little room for improvement. Private responses and requests carrying cookies are excluded.
- Reload in the same tab. **Préchargements lancés / prévus** compares issued hints with prior predictions. Firefox may already have discovered a file. Issuing a hint cannot establish a transfer or a gain.
- Rows for rules introduced since 0.8 cover versioned files, measured sizes and eligible modules.
- **En cours / en file** shows active and queued images for the tab. **Reprises / mises en file** shows how many queued images eventually received a slot.
- **Suspendre** stops preconnections, preloads, additional ranges and logging across the profile. Reload after switching modes. The HTTP/1.1 preference remains in effect.

## In-page navigation

Load the app, wait for the initial report, then open another section without reloading. **Vues** shows the latest transition or aggregate active and control results. **Chargement initial** separates identified modules from preload requests. Aggregate counts are totals and timings are medians.

- **Premier changement** marks the first observed visible change. This may be a loading indicator.
- **Contrôle visible** means a link, button or field appears visible and enabled. Élan checks at initial loading milestones and examines changed elements during navigation. It never clicks or reads input. An event handler might still be missing.
- **Stabilité estimée** records the last relevant activity before at least 200 ms of quiet, excluding the confirmation delay. An outstanding import or data request can postpone confirmation. Unrelated requests can also inflate the estimate.
- **Réseau** merges overlapping intervals within each resource family. Scripts and data may overlap each other. Élan observes requests without replaying API calls.
- **Découpages différés** counts images whose additional requests were deferred, including in other tabs. A transition gets priority for 100 ms, extended for pending transfers up to 900 ms from the change. This priority ends at most 450 ms after the image becomes ready. Original transfers continue.

Observation starts after the initial report scheduled 120 ms after load. Élan tracks path, query and `#/` or `#!/` changes using [navigation entry events](https://developer.mozilla.org/en-US/docs/Web/API/Navigation/currententrychange_event) where available, history events and [tab updates](https://developer.mozilla.org/en-US/docs/Mozilla/Add-ons/WebExtensions/API/tabs/onUpdated). Simple anchors and unchanged URLs do not trigger views. Requests started before notification may be missed. No site functions are patched. The [React and Svelte examples](benchmarks.md#react-and-svelte) cover hydration and client-side mounting.

## Local logs

Logging starts by default. Reload existing tabs to include them. Clear **Journal local** to stop recording while keeping acceleration active. The preference lasts as long as Firefox retains extension storage. **Bilan** summarizes local records across profiles using the same engine. Each mode lists its sample size.

For comparisons, visit each path twice in the same tab per mode. Alternate mode order across several pairs. Switching modes clears predictions. **Mode témoin** records timings without adding ranges, preloads or preconnections. The summary groups visits without identifying sites, so use comparable workloads.

Run `./elan --stats` for the path, medians, 90th percentiles, sample sizes, bytes and fallback reasons. Disable logging before running `./elan --effacer-journal` to delete both files and keep them absent.

The engine writes one JSON object per line to `~/.local/state/io.elan.Download/navigation.jsonl`, using `$XDG_STATE_HOME/io.elan.Download/` instead when the variable is absolute. Directory permissions are 0700 and file permissions 0600. Before a new line would exceed 2 MiB, the current file replaces `navigation.1.jsonl`. Files persist after Firefox exits and stay local.

Each line includes a schema version, UTC timestamp and event type. A random `page` key connects views and attempts to one document load. Records omit URLs, domains, titles, tab IDs, cookies, ETags and content. Timing and volume data are still personal. Keep raw logs private.

| Event | Contents |
| --- | --- |
| `demarrage` | Host connection or logging reactivation |
| `page` | Mode, first byte (`ttfb_ms`), FCP (`fcp_ms`), load (`charge_ms`), DNS, connection, response wait, bytes and counts |
| `image` | Outcome, origin category, elapsed time, expected size, initial bytes, probe, ranges, bytes read and inserted, cooldown |
| `vue` | Mode, outcome, timings, volumes, scripts, identifiable modules, styles, data calls, delayed image ranges and truncation |

Schema 7 covers pages, images and views. Once newer data exists, the summary separates older records and leaves them on disk. Startup retains the original format. Up to 64 events can wait in memory for the host. Network requests never wait for disk writes.

### Views and controls since schema 7

`controle_ms` is zero when no control was detected. `modules` counts modules identified by script elements or a `.mjs` suffix. `modules_anticipes` counts hints. Dynamic JavaScript may appear as an ordinary script.

Only `stable` views contribute transition medians. Replaced, hidden, abandoned and expired views retain available counts. URL changes without visible changes or measured resources leave no record. Each view lasts up to eight seconds and tracks up to 512 resource entries and 32 changed elements per frame. `tronque` flags partial results. Image records mark transition delays with `attente_vue`. Views count them in `attentes_images`.

### Decisions since schema 6

The `decisions` groups are `js`, `css` and `polices`. The panel and CLI share [reason labels](../elan_dl/journal.py). Filenames and headers stay in Firefox.

- `examinees` counts examined requests, `retenues` counts selections for a later visit and `exclusions` explains rejections.
- `proposees` counts prior predictions. Compare `anticipes` with `non_lancees` for sent and skipped hints. Early discovery, data saving or hidden tabs can prevent a hint.
- `nouvelles` and `lancees_nouvelles` are subsets of retained and issued hints. The engine verifies these relationships and rejects unknown reason codes.
- Élan retains up to 128 qualifying responses and inspects up to 320 relevant HTML elements. `limite_reponses` and `limite_dom` identify those limits. Predictions expire after ten minutes in the tab.

### Rendering since schema 5

The `rendu` group contains main document duration (`html_ms`) and visible bytes (`html_octets`). When navigation timestamps coincide, Élan estimates duration between [response start](https://developer.mozilla.org/en-US/docs/Mozilla/Add-ons/WebExtensions/API/webRequest/onResponseStarted) and [completion](https://developer.mozilla.org/en-US/docs/Mozilla/Add-ons/WebExtensions/API/webRequest/onCompleted). Browser notification delays can affect this estimate.

`interactif_ms`, `dom_ms` and `lcp_ms` are relative to navigation start. Content arriving after the initial report may be missed. Paints after the tab first becomes hidden are ignored.

`familles` separates CSS, JavaScript, fonts, images, data and other resources. Each reports `nombre`, `avant`, `actif_ms`, last completion (`fin_ms`), `octets`, `inconnues` and `anticipes`. Classification uses the [initiator](https://developer.mozilla.org/en-US/docs/Web/API/PerformanceResourceTiming/initiatorType), page elements, MIME type and filename suffix. Up to 2,048 entries are retained without clearing the page buffer. `tronque` indicates overflow. Firefox may omit entries.

`actif_ms` includes queues and server waits. Activity before FCP does not prove that a request blocked rendering. Script downloads exclude execution. Inline scripts have no transfer entry. Medians require FCP and a request in that family. `attentes_rendu` counts images deferred for rendering, with `attente_rendu` on individual attempts.

### Image coverage and earlier records

**Admissibles / examinées** compares technically eligible requests with observed main-frame HTTP and HTTPS image GETs in active mode through the initial report. Requests can repeat. Exact `/favicon.ico` requests use `icones`. `nouvelles_admissions` and `nouvelle_admission` identify requests outside the 0.5 criteria. Fast transfers, full queues and cooldowns can prevent segmentation. Late attempts can follow the page report.

`exclusions` counts one primary reason per rejection. `motifs_secondaires` counts other obstacles at the same stage. These overlap. A cookie and signature can yield one primary and one secondary reason. Élan stops inspecting a request when outbound headers rule it out. Older records cannot recover missing details.

Schema 3 added queue, resumed and priority counts (`mises_en_file`, `reprises`, `prioritaires`). Visible-image timing uses observed image loads in the viewport at reporting time. Scrolling affects the set. CSS backgrounds and subframes are excluded. Loading and painting are separate events.

Zero first-byte, FCP and load timings are excluded from medians. DNS, connection and wait can genuinely be zero. `onglet_masque` marks hidden tabs. `preconnexions` and `prechargements` count hints. `retrouves` counts matches at reporting time, excluding fonts whose use cannot be inferred from timing alone. Matches do not prove reuse.

A zero [transfer size](https://developer.mozilla.org/en-US/docs/Web/API/PerformanceResourceTiming/transferSize) can indicate caching or restricted visibility. Unused bytes equal `octets_lus` minus `octets_inseres`, excluding headers and unread bytes in transit.

## Resource selection

Firefox manages connections, encryption, HTML parsing and JavaScript execution. HTTP/2 and HTTP/3 may multiplex requests. Élan can [preconnect](https://developer.mozilla.org/en-US/docs/Web/HTML/Reference/Attributes/rel/preconnect) to up to two eligible external HTTPS origins previously seen on that site in the tab. Firefox may ignore hints. Linked pages are never prefetched.

### Preloading

For the same path without query parameters, Élan can suggest up to three files totaling an estimated 384 KiB. Styles come first, then at most one font and one script, then images. It favors resources discovered at least 80 ms after the first byte and retains matching predictions. Offscreen, lazy and responsive images are excluded. Hidden starts and data-saving mode disable anticipation.

- Fonts and scripts require an external HTTPS origin, known size, explicit public caching and anonymous sharing with all origins. Cookies and recognized session headers disqualify requests. A font must require network transfers on two consecutive visits. After preloading it, Élan waits for new observations.
- Since 0.8, eligible external files can use a single version parameter such as `?version=3.8.1` or 8–12 mixed hexadecimal digits and letters such as `?v=0a4c17bf` with keys `v`, `ver` or `version`. Legacy font types `application/font-woff` and `application/x-font-ttf` require matching suffixes.
- Without `Content-Length`, Élan may use a previous [encoded body size](https://developer.mozilla.org/en-US/docs/Web/API/PerformanceResourceTiming/encodedBodySize) from a unique completed entry with positive visible transfer and size. Ambiguous, hidden or truncated measurements are excluded.
- Styles with inactive media conditions, low priority, explicit referrer policy, integrity metadata or a nonce are excluded. Classic scripts must be requested before DOMContentLoaded ends. Async scripts and scripts with similar restrictions are excluded. A [preload](https://developer.mozilla.org/en-US/docs/Web/HTML/Reference/Attributes/rel/preload) requests earlier discovery without rewriting scripts or HTML.
- For modules, Élan uses [modulepreload](https://developer.mozilla.org/en-US/docs/Web/HTML/Reference/Attributes/rel/modulepreload) only when supported. The previous visit must show a single explicit, public, anonymous, versioned external module such as `app.0123abcd.mjs`. Known import maps, unmatched scripts or incomplete inventories rule it out. Dynamic imports observed in views never become predictions. The module uses the one script slot. Firefox may also fetch dependencies, so total bytes can exceed estimates.

### Image segmentation

External resources require HTTPS on both sides. External image preloads and ranges require `Access-Control-Allow-Origin: *` without credential permission. External preload elements must use [anonymous mode](https://developer.mozilla.org/en-US/docs/Web/HTML/Reference/Attributes/crossorigin). Otherwise only preconnection may qualify.

Élan considers JPEG, PNG, WebP, AVIF and GIF images from 512 KiB to 16 MiB with range support, a strong ETag, known size and compatible caching. Requests with cookies, authorization, session headers or existing ranges keep their original stream. Private responses, attachments and responses setting cookies are excluded.

Newer [selection rules](../firefox/policy.js) require public caching and allow limited HTTPS transformations such as `?w=720&fit=cover&auto=format,compress` or `?v=1.2.3`. Unknown, signed, encoded, repeated or malformed parameters disqualify candidates. Parameterized preloads require external public anonymous sharing.

HTTPS revalidation may return a fresh public 200 response. Confirmed cache hits need no ranges. Firefox may add validators too late for Élan to observe them. For `Vary: Accept`, Élan forwards the same supported image format list to range requests. Other variations except `Accept-Encoding` are excluded.

Firefox delivers the beginning immediately. Élan observes at least 32 KiB and 96 ms, skipping ranges once over a quarter has arrived. Below 1 MiB, the minimum is 160 ms and projected total time must reach 1.2 s. The native host checks range boundaries without receiving URLs, cookies or body data. Firefox sends extra requests without credentials, referrers or redirects. Élan checks fragment types, cache directives and external sharing.

Failed validation keeps the original stream and suspends attempts for that site/server pair for two minutes. Estimated improvement below 12% or duplicate reads above 15% trigger a five-minute pause after assembly. These estimates guide backoff. They cannot establish actual time saved. HTML, scripts, attachments and streaming video are never segmented.

## Scheduling extra transfers

The [response filter](https://developer.mozilla.org/en-US/docs/Mozilla/Add-ons/WebExtensions/API/webRequest/filterResponseData) forwards original bytes. The [scheduler](../firefox/scheduler.js) tracks up to 12 images per tab and 32 overall, including probes and active jobs. Further images continue normally.

- Ranking uses viewport position, document visibility and site priority. Pending positions refresh roughly every 240 ms. Ties favor tabs without active jobs, then those served least recently. Within a tab, remaining bytes and waiting time matter.
- Offscreen images wait at least 400 ms and hidden tabs 700 ms. Foreground HTML or same-tab CSS, fonts and scripts can defer assistance for up to 450 ms after probing. Cross-tab HTML protection lasts up to 1,800 ms from request start.
- Waiting ends after 2.5 s, after a quarter of the original file arrives, or on server backoff. Closing a tab or navigating cancels its jobs. Control mode and suspension clear the queue.
- The shared limit is one extra range below roughly 3 Mbit/s observed throughput and two above it. A single image of at least 6 MiB can receive both at 9.6 Mbit/s. Under contention each new job receives at most one. Existing reservations remain. Poor assembly efficiency limits new admissions to one range for 15 seconds in addition to server cooldown.

Prioritizing a visible image may delay full load. Compare both timings.

## Evaluate the preload budget

At 4 Mbit/s, 384 KiB takes at least 0.79 s with the whole link available. The cap applies only to predicted files. **Bilan** simulates 768 KiB while keeping existing selections and the three-file limit. This simulation sends no requests. Compare selected bytes (`octets_retenus`), excluded count and size (`hors_budget`, `octets_hors_budget`) and possible additions (`supplement_768`). They describe current candidates without predicting future savings.

## Installation and removal

The installer adds **Firefox avec Élan** when Firefox is available. Tested with native Firefox 162 on Linux, the launcher temporarily loads the unsigned extension through a Unix socket in a private directory. The socket is removed during startup. No TCP debugging port is opened. Restart through the launcher if an internal Firefox restart removes the extension.

The native host manifest at `~/.mozilla/native-messaging-hosts/io.elan.navigation.json` allows only Élan's extension ID. The launcher and profile live in the user's Élan data directory. Setup installs no system certificate, proxy or startup service.

Run `./installer.py --retirer-firefox` to remove Firefox integration including usual-profile preparation. The downloader and dedicated profile contents are preserved.
