# Standalone downloader

Open **Élan** from the application menu or run `./elan`. Paste a direct link, select a destination and connection limit, then click **Télécharger** (download). The window suggests a numbered name if the file already exists. Prefer the window for private or signed links because shells can retain URLs in history.

From the project root, this command downloads a Git archive using up to four connections.

```bash
./elan -j 4 -o git.tar.xz https://cdn.kernel.org/pub/software/scm/git/git-2.47.0.tar.xz
```

- Use `-j 1` for a single stream. The default limit is four. Values from 9 through 16 enable experimental scaling. These settings do not affect Firefox.
- Pass `--sha256 DIGEST` to check a trusted publisher's checksum before saving the file. Otherwise Élan prints the calculated digest, which alone cannot authenticate the source.
- Set the destination with `-o PATH`. The CLI refuses to overwrite a file.
- Click **Annuler** (cancel) or press Ctrl+C. Cancellation can take several seconds during network waits. Closing the app ends the transfer without resume support.

## Compare throughput

The following command downloads the file **twice** and discards both copies. Budget about 15 MiB plus retries for this example.

```bash
./elan --comparer https://cdn.kernel.org/pub/software/scm/git/git-2.47.0.tar.xz
```

Timing starts at connection setup and ends at the last write. It excludes final hashing and disk synchronization. Élan tries one stream first and compares speeds only if both SHA-256 digests match. Repeat runs to account for Wi-Fi, server and cache variation.

For an offline demonstration, the temporary server on `127.0.0.1` caps each connection at 1 MiB/s.

```bash
python3 -m tests.demo
python3 -m unittest discover
```

### When is a tenfold speedup possible?

The server and the entire network path must have at least ten times the throughput of one stream available. Parallel [HTTP range requests](https://developer.mozilla.org/en-US/docs/Web/HTTP/Guides/Range_requests) help when individual streams leave capacity unused. Extra requests can slow down an already saturated link.

The experimental mode tests 2, 4, 8 and 16 connections up to the selected limit. Each step uses a short batch of ranges. If throughput improves by less than 10%, the best count tested becomes the ceiling. If two streams already fail that test, Élan finishes with a single stream in blocks of up to 8 MiB. Small downloads may finish before reaching the ceiling.

Set **Connexions simultanées** (simultaneous connections) in the window, or compare with `./elan --comparer -j 16 URL`. A factor below 1 means the single stream was faster. Restore four connections for the usual behavior.

The [benchmark](../tests/debit.py) verifies SHA-256 and emits JSON. The first command stays local. The second downloads the same SQLite archive four times (about 11 MiB total). The third downloads the Git archive twice (about 15 MiB).

```bash
python3 -m tests.debit
python3 -m tests.debit --internet
./elan --comparer -j 16 https://cdn.kernel.org/pub/software/scm/git/git-2.47.0.tar.xz
```

In the [48 MiB local experiment](../mesures/debit-local.json), the experimental mode was 12.48 times as fast as one stream and 4.10 times as fast as the default limit of four with 3 MiB/s **per connection**. With 3 MiB/s **shared**, all three configurations took about 16 seconds. Each configuration ran once per scenario, without Wi-Fi.

The [0.10.1 repeat](../mesures/debit-010.json) checked the same file after moving range validation into the shared module. With a per-connection cap, the experimental mode reached 16 streams and 12.38× the throughput of one. With a shared cap, it stopped at two streams and achieved 1.00×. All six SHA-256 digests agreed. This compares the downloader's stream limits on loopback. The [navigation experiment](benchmarks.md#click-to-first-paint) measures a different quantity.

## Transfer and recovery

The first 128 KiB probe estimates speed and tests range support. If the server returns the entire file, Élan keeps that stream. Otherwise it tries two connections, adjusts concurrency and block size, and assigns the next range to available workers. It reuses connections when possible.

Élan validates each response boundary and uses a strong version identifier or a sufficiently old date with `If-Range`. Without either validator, segmentation requires an explicit expected digest. A version change or inconsistent range triggers a full single-stream restart. A transient failure on a later range allows up to two retries. HTTP 429 stops the transfer.

Workers write ranges at their final offsets in a private temporary file in the destination directory. After validation, Élan publishes the file without overwriting an existing target. The destination must support hard links, as ext4 and Btrfs do.

## Scope

Only direct links submitted to Élan use this downloader. The Firefox extension operates in profiles where it is loaded. Live streams, games and other applications are outside its scope. It leaves Wi-Fi, DNS, proxy and kernel settings alone and installs no startup service.
