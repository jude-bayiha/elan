"""Test local sans privilèges. Deux passages par mode, environ 16 Mio au total."""
from concurrent.futures import ThreadPoolExecutor
import hashlib
import re
import statistics
import subprocess
import sys
import time

URL = "https://cdn.kernel.org/pub/linux/kernel/v6.x/linux-6.12.tar.xz"
SIZE = 4 * 1024 * 1024


def segment(start, end):
    length = end - start + 1
    result = subprocess.run([
        "curl", "--silent", "--show-error", "--fail", "--ipv4", "--http1.1",
        "--connect-timeout", "10", "--max-time", "180", "--max-filesize", str(length),
        "--range", f"{start}-{end}", "--dump-header", "-", URL,
    ], capture_output=True)
    if result.returncode:
        raise RuntimeError(result.stderr.decode(errors="replace").strip())
    headers, _, data = result.stdout.partition(b"\r\n\r\n")
    if not re.match(rb"HTTP/1\.[01] 206\b", headers) or not re.search(
        rf"^content-range: bytes {start}-{end}/\d+\r?$".encode(), headers, re.I | re.M
    ) or len(data) != length:
        raise RuntimeError("Le serveur n’a pas renvoyé la plage demandée.")
    return data


def run(count):
    size = SIZE // count
    start = time.monotonic()
    with ThreadPoolExecutor(max_workers=count) as pool:
        jobs = [pool.submit(segment, pos, pos + size - 1) for pos in range(0, SIZE, size)]
        data = b"".join(job.result() for job in jobs)
    duration = time.monotonic() - start
    rate = SIZE * 8 / duration / 1_000_000
    print(f"{count} flux — {duration:.2f} s — {rate:.2f} Mbit/s", flush=True)
    return rate, hashlib.sha256(data).digest()


def main():
    rates = {1: [], 4: []}
    hashes = set()
    for count in (1, 4, 4, 1):
        rate, digest = run(count)
        hashes.add(digest)
        if len(hashes) > 1:
            raise RuntimeError("Contenus différents, comparaison invalide.")
        rates[count].append(rate)
    print("Contenus identiques (SHA-256).")
    print(f"Rapport des débits moyens (4 flux / 1 flux) = {statistics.mean(rates[4])/statistics.mean(rates[1]):.2f}")


if __name__ == "__main__":
    try:
        main()
    except RuntimeError as err:
        sys.exit(str(err))
