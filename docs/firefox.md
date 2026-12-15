# Firefox with Élan

[Install the engine](../README.md#quick-start) · [Reproduce benchmarks](benchmarks.md)

## Use your usual profile

After `./installer.py`, optionally run `./installer.py --profil-principal` for your default native Firefox profile on Linux. It creates a ZIP in Downloads, an activation shortcut and a private removal record. It leaves windows open and preserves personal files.

1. Open `about:debugging#/runtime/this-firefox` in your usual Firefox window. The **Activer Élan dans Firefox** shortcut opens the same page.
2. Choose **Load Temporary Add-on…** and select **Elan-Firefox.zip** without extracting it. The extension can observe and modify HTTP and HTTPS resource loading. It is disabled in private browsing. Use public test pages without sensitive data.
3. Open **Élan**. **À la demande** is the default. To prioritize individual image requests, follow [Priority before sending](#priority-before-sending) and reload a page. The assembly count separately shows whether an image used parallel ranges.

To update a prepared ZIP, run `./installer.py` and then `./installer.py --actualiser-module`. Remove the old temporary extension on the debugging page, load the ZIP again and check for **0.11.1**. Replacing the ZIP on disk leaves the loaded copy unchanged.

Repeat [temporary installation](https://extensionworkshop.com/documentation/develop/temporary-installation-in-firefox/) after restarting stable Firefox because this prototype is unsigned. The usual profile opens no external debugging endpoint.

A separate setting sets the ordinary HTTP/1.1 connection limit to eight per server at the next normal startup. Setup creates a single-setting `user.js` only if that file and any customization of this preference are absent. Firefox manages `prefs.js`. The setting leaves HTTP/2, HTTP/3 and Wi-Fi capacity unchanged.

Raising [Firefox's per-server limit](https://github.com/mozilla-firefox/firefox/blob/main/modules/libpref/init/all.js#L1031-L1038) can help if a useful request would otherwise be queued. All slots may still go to lower-priority images. Additional transfers share the available bandwidth. [HTTP/2 and HTTP/3](https://developer.mozilla.org/en-US/docs/Web/HTTP/Guides/Evolution_of_HTTP) multiplex requests. See the [controlled comparison](benchmarks.md#firefox-connection-limits). Élan's checkbox leaves this preference alone. If setup created `user.js`, Firefox [reads it again on startup](https://firefox-source-docs.mozilla.org/modules/libpref/index.html).

To stop, remove the temporary add-on or quit Firefox. To remove the ZIP, shortcut and startup setting, run `./installer.py --retirer-profil-principal`. Files changed since setup are preserved. If Firefox has already saved the value 8, reset `network.http.max-persistent-connections-per-server` in `about:config` after removal. The dedicated profile and downloader remain available.

## Use an isolated profile

Open **Firefox avec Élan** from the application menu or run `./elan --firefox` after installation. This profile has separate history and cookies. The launcher leaves your usual profile untouched.

## Priority before sending

Check **Priorité aux images visibles** on the first panel, accept Firefox's **proxy** permission and reload the page. Clear the checkbox to revoke permission. A new temporary installation may need a new grant. **Suspendre** and **Mode témoin** release waiting requests and stop scheduling without revoking the permission. Reload after switching modes to start a comparable measurement.

Firefox groups some [webRequest callbacks](https://github.com/mozilla-firefox/firefox/blob/main/toolkit/components/extensions/ConduitsParent.sys.mjs) and [awaits all results in a batch](https://github.com/mozilla-firefox/firefox/blob/main/toolkit/components/extensions/ConduitsChild.sys.mjs). Holding one member of such a batch can stall its neighbors. The optional [proxy.onRequest](https://developer.mozilla.org/en-US/docs/Mozilla/Add-ons/WebExtensions/API/proxy/onRequest) API exposes an earlier callback per channel. This is a broad permission. Élan registers only for HTTP(S) images, leaves unhandled requests alone and resolves scheduled ones with an empty list. [Firefox keeps its original proxy chain](https://github.com/mozilla-firefox/firefox/blob/main/toolkit/components/extensions/ProxyChannelFilter.sys.mjs). Élan never provides a proxy, changes proxy settings, installs a certificate, or decrypts traffic. A [loopback routing test](../tests/dispatch.py) requires a preconfigured route to reach the test site.

1. When the browser exposes the [navigate event](https://developer.mozilla.org/en-US/docs/Web/API/Navigation/navigate_event), a newly initiated navigation can hold new supplemental ranges for up to 200 ms. The event carries no destination into the background message. Élan leaves navigation and in-flight transfers alone. The main document's network event also protects it when no early signal is available.
2. After Firefox decides to fetch an image, the [scheduler](../firefox/dispatch.js) collects the top frame's HTTP(S) GETs for roughly 4 ms. A burst of at least three can collect for up to 16 ms. The scheduler tracks up to 64 channels per tab and 192 overall. It skips private browsing, known cache hits, URLs with embedded credentials and URLs longer than 2,048 characters.
3. The top-frame content script matches requested addresses to existing image elements inside the extension. It returns ranks and a thumbnail flag. A `<picture>` or `srcset` contributes only the candidate Firefox has selected (`currentSrc`, [request type `imageset`](https://developer.mozilla.org/en-US/docs/Mozilla/Add-ons/WebExtensions/API/webRequest/ResourceType#imageset)). The scheduler never requests the alternatives. Only a box at least one quarter of a viewport below the fold can yield. Visible or explicitly high-priority uses take precedence over lower uses of the same URL. Unknown sizes pass. Missing or stale replies, a hidden page, data-saving mode, over 320 image elements or a 35 ms layout timeout release the group.
4. An offscreen-only burst can yield to recent GETs for scripts, fonts and data during page or view startup. The scheduler looks back 400 ms and releases the group when these dependencies [start receiving a response](https://developer.mozilla.org/en-US/docs/Mozilla/Add-ons/WebExtensions/API/webRequest/onResponseStarted). If only stylesheets are pending, Firefox keeps one image in its own queue while the rest wait for completion or the deadline. These signals can include unrelated work. Élan never replays a dependency. Scrolling, resizing, leaving the page, switching modes or losing the native host releases waiting requests.
5. The usual initial deadline is 220 ms from the first request in a burst. In an image-only burst, visible response headers allow up to 450 ms total. For a single visible image of known length, the scheduler uses a 500,000 byte/s starting estimate and observed setup time to overlap subsequent setup with the visible transfer. Completion, cache hits and failures can end the wait sooner. These are timer targets. A busy browser may deliver timers later. Check the observed maximum and full page load, particularly on fast links.
6. When at least two priority images are at most 64 × 64 CSS pixels, all priority images are small, none has explicit high priority and no dependency is waiting, the scheduler uses a shorter lead. It releases the whole group if the thumbnails already precede the offscreen ones. Otherwise, it gives them a 12 ms lead. Dimensions are a layout signal. They do not establish the number of bytes.
7. When a visible request competes with a script or application GET in progress, Firefox can keep the photo queued behind the script. The scheduler checks for active work started within 850 ms. It gives this combination one shared 750 ms deadline from the start of the burst. It releases the offscreen group once both the priority images and application work have finished. Errors, redirects, cache hits and 304 responses for the last priority image also release the group. Long waits and unrelated scripts can increase total load time.

This approach changes the order of existing work. It cannot obtain unknown bytes before navigation, make a slow server answer sooner or increase Wi-Fi capacity. It leaves site-provided hints and Firefox's own speculation settings untouched.

## Read the panel

Select the green double-chevron icon in the toolbar or extensions menu. The panel lists the version, time to first byte, first contentful paint (FCP), initial load, ranges and successful assemblies. The badge counts successful assemblies. With priority enabled, **Prioritaires / décalées** counts original requests that went first and images that waited. **Décalage maximal hors écran** shows the longest observed wait of a deferred group. With only hints enabled, the two rows show preconnections and preloads. Reported bytes exclude hidden sizes and additional Élan requests.

**Rendu** (rendering) separates document response, FCP, HTML parsing and DOMContentLoaded completion. [Largest Contentful Paint](https://developer.mozilla.org/en-US/docs/Web/API/LargestContentfulPaint) is provisional at reporting time. A dash indicates missing or indistinguishably short timings.

| Column | Meaning |
| --- | --- |
| Total | Observed resource entries |
| Avant | Requests started before FCP |
| Durée | Time with at least one request in that family active before FCP |
| Anticipé | Preloads requested by Élan |

Two scripts active from 100–400 and 300–700 ms with FCP at 600 ms contribute 500 ms together. Other families may overlap the same interval. Hover over a row for visible bytes and missing sizes.

**Réseau** (network) displays HTTP(S) request starts seen by Firefox in this tab, including subframes. Select the current tab or an aggregate from the active or control logs. **Au bilan** covers requests up to the initial report, **Après** covers later activity. **Total** combines the two. The main document has its own timings. A redirect can count as multiple starts and a cache lookup can have a start without any bytes on the wire. **Rendu** uses completed resource timing entries, so totals can differ.

**Avant l’envoi** includes the time from navigation start to sending the final document request. **Attente de la réponse** ends when the first byte arrives. The log shows medians of each duration separately. Adding two medians rarely reproduces the median total. **Sans correspondance** estimates the size of predicted files without a matching eligible page element at reporting time. Firefox may use a cached response or the page may use the file later.

**Décisions** (decisions) includes the separate **Préchargements et préconnexions · session** switch. It starts off. Enabling it allows learning and issuing hints for the current extension session. Reload to start learning. Choose **Cette page** for this tab, even with logging disabled, or **Journal local** for recorded active pages. Control mode measures rendering without selecting files.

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

Observation starts after the initial report scheduled 120 ms after load. Élan tracks path, query and `#/` or `#!/` changes using [navigation entry events](https://developer.mozilla.org/en-US/docs/Web/API/Navigation/currententrychange_event) where available, history events and [tab updates](https://developer.mozilla.org/en-US/docs/Mozilla/Add-ons/WebExtensions/API/tabs/onUpdated). Simple anchors and unchanged URLs do not trigger views. No site functions are patched. The [React and Svelte examples](benchmarks.md#react-and-svelte) cover hydration and client-side mounting.

**Déjà terminés** counts up to 128 recent Fetch/XHR completions during the 500 ms preceding a transition. **En cours au début** counts data requests started up to 750 ms earlier that finish during the view. These are separate signals. A poll or background refresh can coincide with a transition. Earlier requests, requests still in progress when the view ends and resources Firefox hides can go undetected.

## Local logs

Logging starts by default. Reload existing tabs to include them. Clear **Journal local** to stop recording while keeping acceleration active. The preference lasts as long as Firefox retains extension storage. **Bilan** summarizes local records across profiles using the same engine. Select a strategy to compare its foreground medians with foreground control pages. The panel starts with the active configuration. Each metric shows its own sample count in parentheses. A dash means there were no usable values. Older records remain available through the all-transfers view.

For comparisons, visit one path twice or follow the same three-page route in one tab per mode. Alternate mode order across several pairs. Switching modes clears predictions. **Mode témoin** records timings without adding ranges, preloads or preconnections. The summary groups visits without identifying sites, so use comparable workloads.

Run `./elan --stats` for the path, medians, 90th percentiles, sample sizes, bytes and fallback reasons. Disable logging before running `./elan --effacer-journal` to delete both files and keep them absent.

### How much can faster rendering help?

The CLI shows **plafond théorique médian** separately for each mode. For each foreground page, it divides first contentful paint (FCP) by the time to the first byte (TTFB). The result is the upper bound on the speedup from eliminating every millisecond *after* the first byte while keeping the start of the response fixed. The CLI takes the median of the individual ratios. It also counts pages where that bound reaches 10×. Only pairs with `0 < ttfb_ms <= fcp_ms` and a known foreground state qualify. The line is absent without usable pairs.

A page with 1,200 ms to the first byte and a 2,400 ms FCP has a 2× ceiling under that assumption. For a 10× target, first paint would have to occur by 240 ms. Work before the first byte would have to change too. This calculation estimates headroom. Use paired trials to measure actual gains.

### How reports stay up to date

The first **Bilan** on a native connection reads and validates both log files. The helper keeps aggregate counts, numeric samples for exact quantiles, random document keys for distinct view counts and SHA-256 digests in memory. Each later request checks permissions, rereads both files under the existing lock and verifies the previous file and the known prefix of the current one. With an unchanged prefix ending on a complete line, it parses only appended records. Rotation, edits, truncation and partial final lines trigger a rebuild when needed. No additional file is written. The state lasts for the connection. Each `./elan --stats` invocation starts fresh.

### Stored records

The engine writes one JSON object per line to `~/.local/state/io.elan.Download/navigation.jsonl`, using `$XDG_STATE_HOME/io.elan.Download/` instead when the variable is absolute. Directory permissions are 0700 and file permissions 0600. Before a new line would exceed 2 MiB, the current file replaces `navigation.1.jsonl`. Files persist after Firefox exits and stay local.

Each line includes a schema version, UTC timestamp and event type. A random `page` key connects views and attempts to one document load. Records omit URLs, domains, titles, tab IDs, cookies, ETags and content. Timing and volume data are still personal. Keep raw logs private.

| Event | Contents |
| --- | --- |
| `demarrage` | Host connection or logging reactivation |
| `page` | Mode, strategy, request ordering, first byte (`ttfb_ms`), FCP (`fcp_ms`), load (`charge_ms`), DNS, connection, response wait, bytes and counts |
| `image` | Outcome, origin category, elapsed time, expected size, initial bytes, probe, ranges, bytes read and inserted, cooldown |
| `vue` | Mode, outcome, timings, volumes, scripts, identifiable modules, styles, data calls, delayed image ranges and truncation |
| `activite` | Request counts and completed scheduling groups after the initial report or for interrupted loads |

Schema 9 covers pages, images, views and activity. Once newer data exists, the summary separates older records and leaves them on disk. Startup retains the original format. Up to 64 events can wait in memory for the host. Network requests never wait for disk writes.

### Scheduling since schema 9

- `strategie` identifies demand only (`demande`), original request priority (`priorite`), hints (`anticipation`), both (`mixte`) or control (`temoin`). The panel and local CLI separate foreground timings by strategy. A priority page can have zero deferred requests. General active totals can pool several strategies. Compare like pages and look at the sample count for each metric.
- `ordonnancement` reports completed groups (`rafales`), original requests examined (`examinees`), requests given priority (`prioritaires`), requests held (`differees`) and the subset held for a non-image dependency alone (`avec_dependance`). Since 0.11.1, a separate subset (`avec_application`) counts those held for a priority image alongside active application work. A missing value in 0.11.0 contributes zero. The two subsets do not overlap. These are independent of segmentation eligibility and supplemental range counts.
- `expirees` counts requests released at the safety deadline. `replis` counts requests released because classification failed or was unavailable. `attente_max_ms` is the maximum elapsed time from the first member's arrival to release of the deferred group. Group timers can include classification. A wait is never a measurement of time saved.
- The page report closes its initial interval. A later group appears in exactly one `activite` record, including a group that settled in a different interval from the corresponding HTTP start. Only aggregate counters go to the native host. The CLI computes the median and p90 of nonzero per-record maxima. Each reporting interval with a positive maximum contributes one sample.

### Coverage since schema 8

- `trafic` groups observed HTTP(S) starts by script, stylesheet, font, image, data, media, subframe or other. The family comes from Firefox's [request type](https://developer.mozilla.org/en-US/docs/Mozilla/Add-ons/WebExtensions/API/webRequest/ResourceType). Subframe documents count under `cadres`, their resources under their own types. No individual identifiers or headers are stored. Fetch, XHR, pings and beacons can contribute to the data group.
- `activite` records after the initial report use `phase=suite`. One timer per document batches starts over two seconds. Navigation or tab closure requests a final flush. Interrupted loads use `phase=interrompue` and stay out of page medians. Mode changes, shutdown, host failure or disabling logging can discard pending batches. `apres_bilan` identifies image attempts that started after the initial report.
- `navigation` uses [Navigation Timing](https://developer.mozilla.org/en-US/docs/Web/API/PerformanceNavigationTiming). `mesuree` distinguishes unavailable request timing from a real zero. `avant_requete_ms` includes visible redirects, DNS and connection setup. TLS is part of connection setup. `autre_ms` is the remainder after subtracting the other phases and can include queuing, cache work, service workers and rounding. Some cross-origin redirects can be hidden. `./elan --stats` separates foreground-only page timings.
- `anticipation` counts shared files requested and matched, previously observed sizes, public redirects, selected external origins, origins learned without a matching element and origins seen again. `avant_html` counts confirmed early hint insertions before the first HTML byte. These counters cannot prove Firefox reused a connection, avoided a transfer or saved time.
- `tronque_dom` and `tronque_reseau` identify separate limits. `tronque` covers either. The mutation queue holds 512 changed elements, inspects up to 2,048 entries per callback and checks up to 32 targets per animation frame with a soft 3 ms work budget. Explicitly hidden subtrees are skipped until their attributes change. Network measurements retain up to 512 entries per view. The CLI also reports stability for complete views alone.
- `donnees_recentes` and `donnees_chevauchees` count requests around a transition. `chevauchement_ms` measures the union of the overlapping intervals clipped to the view. These requests add no bytes or starts to the view's own resource totals.

### Views and controls since schema 7

`controle_ms` is zero when no control was detected. `modules` counts modules identified by script elements or a `.mjs` suffix. `modules_anticipes` counts hints. Dynamic JavaScript may appear as an ordinary script.

Only `stable` views contribute transition medians. Replaced, hidden, abandoned and expired views retain available counts. URL changes without visible changes or measured resources leave no record. Each view lasts up to eight seconds and tracks up to 512 resource entries and 32 changed elements per frame. `tronque` flags partial results. Image records mark transition delays with `attente_vue`. Views count them in `attentes_images`.

### Decisions since schema 6

The `decisions` groups are `js`, `css` and `polices`. The panel and CLI share [reason labels](../elan_dl/journal.py). Filenames and headers stay in Firefox.

- `examinees` counts examined requests, `retenues` counts selections for a later visit and `exclusions` explains rejections.
- `proposees` counts prior predictions. Compare `anticipes` with `non_lancees` for sent and skipped hints. Early discovery, data saving or hidden tabs can prevent a hint.
- `nouvelles` and `lancees_nouvelles` are subsets of retained and issued hints. The engine verifies these relationships and rejects unknown reason codes.
- Élan retains up to 128 qualifying dependency responses. It scans up to 320 stylesheet and script elements separately from 320 images, so galleries cannot exhaust the dependency scan. `limite_reponses` and `limite_dom` identify limits. Predictions expire after ten minutes in the tab.
- Firefox can expose a completed resource in the document before the extension receives the final network event. For otherwise eligible late files, Élan allows up to 180 ms for confirmation. The request counts freeze at the initial report and view tracking starts immediately. A failed, interrupted or unconfirmed file stays out of predictions. Leaving the page closes any pending report.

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

Firefox manages connections, encryption, HTML parsing and JavaScript execution. HTTP/2 and HTTP/3 may multiplex requests. The following learning, redirect and preload rules apply only when the session switch in **Décisions** is enabled. In that experiment Élan can [preconnect](https://developer.mozilla.org/en-US/docs/Web/HTML/Reference/Attributes/rel/preconnect) to up to two eligible external HTTPS origins previously seen on that site in the tab. Firefox may ignore hints. Linked pages are never prefetched by Élan. [Image segmentation](#image-segmentation) works independently.

### Moving between pages

The extension can ask the outgoing document to prepare anonymous external connections once Firefox has started a same-origin HTTPS GET. This can overlap connection setup with the HTML wait. It cannot shorten server work on the document already requested. A late public dependency without a matching element can qualify for an origin hint alone. Élan does not guess whether a detached script was a classic script or a module.

Two consecutive complete loads on different paths must both select a matching public, anonymous external stylesheet or versioned script. A third path in that tab can receive up to two confirmed files totaling 128 KiB **within** the existing 384 KiB limit. The exact HTTPS document origin, file URL, type, size, module mode and any approved redirect target must match. Navigating to a different origin, interrupting a load or switching mode discards evidence.

The planning step excludes parameterized pages, hidden tabs and data saving. Each document in the sequence must be a successful HTTPS GET. Responses marked private, no-store, setting cookies or varying on cookies, authorization or a wildcard prevent cross-path preloading. Firefox can deliver the document policy after the content script starts. When a confirmed file fits the budget, Élan allows up to 500 ms for that policy while Firefox continues loading. Missing policy, a completed page or a cancelled navigation prevents a cross-path preload. An anonymous connection hint from the previous document may already have been issued during the HTML wait. A reload of the same path can still benefit from a known late stylesheet after the load event.

One miss breaks confirmation for that file. The next page has to earn it again. At 4 Mbit/s, a 128 KiB miss could occupy the entire link for about 260 ms. The estimate uses previously observed sizes. Actual bytes depend on the cache and the next response. A public resource request can still contact its host and reveal the client's address.

### Public redirects

Élan distinguishes [redirect events](https://developer.mozilla.org/en-US/docs/Mozilla/Add-ons/WebExtensions/API/webRequest/onBeforeRedirect) with HTTP status 301, 302, 303, 307 or 308 from cached redirects, internal events, other 3xx responses and URL mismatches. Previous log versions cannot distinguish those cases. Counts refer to individual request hops.

A single redirect can qualify when the original and target are static URLs on the same external HTTPS origin. Both requests must pass session checks. Both responses must be explicitly public and allow anonymous cross-origin sharing. The final response must also satisfy the usual type and size rules. Only the original element URL can be preloaded. Firefox follows the redirect. The target is never requested separately by Élan. Multi-hop chains, signed destinations, cookie-setting responses and policy changes fail validation. At most 64 pending redirects stay in tab memory.

For dependencies, `Vary: Origin` is eligible only with explicit public caching, wildcard CORS and anonymous reuse in the same document origin. A supported `Accept` value is required for `Vary: Accept`. Image byte ranges keep their separate policy.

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
