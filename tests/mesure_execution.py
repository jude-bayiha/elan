"""Compare the installed helper to Élan 0.10.0 over the real native messaging pipes."""
import argparse
import io
import json
from math import ceil
import os
from pathlib import Path
from statistics import median
import subprocess
import sys
from tempfile import TemporaryDirectory
from time import perf_counter_ns
from zipfile import ZipFile

from elan_dl import APP_ID, journal
from elan_dl.browser_host import SIZE

ROOT = Path(__file__).resolve().parents[1]
BASE = "1e96069f2bb61d366070ddf993698d500b68ef34"
PAIRS = 10


def fixture(index):
    """A schema-8 record with visible transfers, partial cache hits and timing variation."""
    first_byte = 600 + index * 127 % 1400
    fcp = first_byte + 320 + index * 233 % 1600
    families = {k: dict(nombre=10, avant=6, inconnues=5, anticipes=0, octets=25000, fin_ms=fcp + 105,
                        actif_ms=195 + index % 120) for k in journal.FAMILIES}
    choices = {k: dict(examinees=10, retenues=0, nouvelles=0, proposees=0, lancees_nouvelles=0,
                       exclusions={"cache": 5, "cookie": 5}, non_lancees={}) for k in journal.DEPENDENCIES}
    return dict(dict.fromkeys(sorted(journal.PAGE_V8), 0), type="page", mode="actif", page=f"{index:032x}",
                ttfb_ms=first_byte, attente_ms=first_byte - 50, fcp_ms=fcp, charge_ms=fcp + 500,
                images_examinees=10, exclusions={"cookie": 8, "cache": 2}, motifs_secondaires={},
                ressources=60, tailles_nulles=30, octets_visibles=160000, decisions=choices,
                rendu=dict(familles=families, html_ms=80, html_octets=10000, interactif_ms=fcp,
                           dom_ms=fcp + 100, lcp_ms=fcp + 300, tronque=0),
                trafic=dict.fromkeys(journal.TRAFFIC, 10), anticipation=dict.fromkeys(sorted(journal.PREDICTION), 0),
                navigation=dict(mesuree=1, avant_requete_ms=50, redirections=0, redirections_ms=0,
                                tls_ms=0, autre_ms=50))


def logs(count):
    lines = []
    for i in range(count):
        row = fixture(i)
        assert journal.valid(row)
        lines.append(json.dumps(dict(schema=8, utc="2026-01-01T00:00:00.000+00:00", **row),
                                separators=(",", ":")).encode() + b"\n")
    split = count // 2 if sum(map(len, lines)) > journal.MAX_BYTES else 0
    parts = [b"".join(lines[:split]), b"".join(lines[split:])]
    assert max(map(len, parts)) < journal.MAX_BYTES - 8192
    return parts


def install(tmp, old):
    home = tmp / ("previous" if old else "candidate")
    home.mkdir(mode=0o700)
    env = dict(os.environ, HOME=str(home), XDG_DATA_HOME=str(home / "data"),
               XDG_CONFIG_HOME=str(home / "config"), XDG_STATE_HOME=str(home / "state"))
    root = ROOT
    if old:
        root = tmp / "baseline"
        archive = subprocess.check_output(["git", "archive", "--format=zip", BASE, "elan", "installer.py",
                                           "elan_dl", "firefox"], cwd=ROOT)
        with ZipFile(io.BytesIO(archive)) as package:
            package.extractall(root)
    subprocess.run([sys.executable, root / "installer.py"], cwd=root, env=env,
                   stdout=subprocess.DEVNULL, check=True)
    helper = home / "data" / APP_ID / "navigation"
    folder = home / "state" / APP_ID
    folder.mkdir(parents=True, mode=0o700)
    return helper, env, folder


def elapsed(start):
    return round((perf_counter_ns() - start) / 1e6, 4)


def messenger(proc):
    seq = 0

    def ask(op, **kw):
        nonlocal seq
        seq += 1
        packet = json.dumps(dict(id=seq, op=op, **kw)).encode()
        proc.stdin.write(SIZE.pack(len(packet)) + packet)
        proc.stdin.flush()
        size, = SIZE.unpack(proc.stdout.read(SIZE.size))
        answer = json.loads(proc.stdout.read(size))
        assert answer["id"] == seq and answer["value"]
        return answer["value"]

    return ask


def read_local(install_info):
    # Only the read-only path points at the user's actual state directory.
    helper, env, _ = install_info
    local = dict(env, XDG_STATE_HOME=str(journal.path().parent.parent))
    start = perf_counter_ns()
    with subprocess.Popen([helper], env=local, stdin=subprocess.PIPE, stdout=subprocess.PIPE) as proc:
        ask = messenger(proc)
        ask("ping")
        first = ask("bilan")
        cold = elapsed(start)
        tick = perf_counter_ns()
        again = ask("bilan")
        warm = elapsed(tick)
        if first != again:
            raise RuntimeError("Journal changed between reads. Repeat with browsing paused.")
        proc.stdin.close()
        assert proc.wait(timeout=5) == 0
    return dict(launch_to_report_ms=cold, repeated_summary_ms=warm), first


def run(install_info, count, parts):
    helper, env, folder = install_info
    for part, name in zip(parts, (journal.PREVIOUS, journal.CURRENT)):
        path = folder / name
        path.write_bytes(part)
        path.chmod(0o600)
    start = perf_counter_ns()
    with subprocess.Popen([helper], env=env, stdin=subprocess.PIPE, stdout=subprocess.PIPE) as proc:
        ask = messenger(proc)
        ask("ping")
        ready = elapsed(start)
        ask("journal", event={"type": "demarrage"})
        args = dict(total=1048576, etag='"version1"')
        plan, = ask("plan", **args)
        assert plan["start"] == 524288 and plan["stop"] == 1048576
        part = dict(status=206, length=524288, headers={"ETag": args["etag"], "Content-Length": "524288",
                    "Content-Range": "bytes 524288-1048575/1048576"})
        ask("verify", results=[part], **args)
        verified = elapsed(start)
        tick = perf_counter_ns()
        first = ask("bilan")
        cold = elapsed(tick)
        tick = perf_counter_ns()
        again = ask("bilan")
        warm = elapsed(tick)
        assert first == again
        assert first["modes"]["actif"]["pages"] == count and not first["lignes_ignorees"]
        next_page = fixture(count)
        tick = perf_counter_ns()
        ask("journal", event=next_page)
        added = ask("bilan")
        append = elapsed(tick)
        assert added["modes"]["actif"]["pages"] == count + 1 and not added["lignes_ignorees"]
        proc.stdin.close()
        assert proc.wait(timeout=5) == 0
    return dict(ping_ms=ready, startup_verify_ms=verified, first_summary_ms=cold,
                repeated_summary_ms=warm, write_and_summary_ms=append), (first, added)


def measure(installs, count, pairs=PAIRS):
    parts = logs(count) if count is not None else None
    rows = []
    reference = None
    for pair in range(1, pairs + 1):
        for name in list(installs)[::1 if pair % 2 else -1]:
            if parts is None:
                sample, results = read_local(installs[name])
            else:
                sample, results = run(installs[name], count, parts)
            if reference is None:
                reference = results
            if reference != results:
                raise RuntimeError("Reports differ or the journal changed during the test.")
            row = dict(pair=pair, version=name, **sample)
            print(json.dumps(row), file=sys.stderr, flush=True)
            rows.append(row)
    metrics = {}
    for key in sample:
        values = {}
        for name in installs:
            times = sorted(r[key] for r in rows if r["version"] == name)
            values[name] = {"median_ms": round(median(times), 4), "p90_ms": times[ceil(pairs * .9) - 1]}
        values["ratio"] = round(values["previous"]["median_ms"] / values["candidate"]["median_ms"], 2)
        metrics[key] = values
    if parts is None:
        return dict(metrics=metrics, samples=rows)
    return dict(pages=count, input_bytes=sum(map(len, parts)), metrics=metrics, samples=rows)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--local", action="store_true", help="time read-only reports on the existing local journal")
    args = parser.parse_args()
    if args.local and not journal.path().is_file():
        parser.error("No current local journal.")
    with TemporaryDirectory() as root:
        installs = {key: install(Path(root), key == "previous") for key in ("previous", "candidate")}
        if args.local:
            print(json.dumps(dict(baseline=BASE, pairs=PAIRS, local=measure(installs, None)), indent=2))
            return
        print(json.dumps(dict(baseline=BASE, python=subprocess.check_output(
            ["/usr/bin/python3", "--version"], text=True).strip(), pairs=PAIRS,
            protocol="Fresh processes, alternating order, synthetic local files. All times include the native "
                     "protocol and response decoding. Startup through verification includes ping, writing the "
                     "startup event, planning and verifying a range. Compare every field before and after adding a page.",
            series=[measure(installs, count) for count in (100, 1000)]), indent=2))


if __name__ == "__main__":
    main()
