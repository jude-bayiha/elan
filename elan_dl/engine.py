"""Téléchargement HTTP(S) en plages parallèles, sans privilèges sous Linux."""
from __future__ import annotations

import hashlib
import os
import re
import time
from concurrent.futures import FIRST_COMPLETED, ThreadPoolExecutor, wait
from contextlib import ExitStack, contextmanager
from dataclasses import dataclass
from email.utils import parsedate_to_datetime
from pathlib import Path
from tempfile import NamedTemporaryFile
from threading import Event, Lock
from urllib.parse import unquote, urljoin, urlsplit

import requests

KIB = 1024
INITIAL = 128 * KIB
MAX_BLOCK = 8 * 1024 * KIB
STANDARD_MAX = 8
MAX_STREAMS = 16
TIMEOUT = (8, 15)


class DownloadError(Exception):
    """Erreur à afficher sans exposer l’URL ou ses paramètres."""


class Cancelled(DownloadError):
    pass


class UseSingle(Exception):
    """Le serveur ne permet plus de combiner les plages en toute sécurité."""


@dataclass(frozen=True)
class Progress:
    done: int
    total: int | None
    active: int
    peak: int
    rate: float
    phase: str


@dataclass(frozen=True)
class Result:
    path: Path
    size: int
    seconds: float
    sha256: str
    peak: int
    fallback: str

    @property
    def mbps(self):
        return self.size * 8 / self.seconds / 1e6


def validate_url(url):
    try:
        parts = urlsplit(url)
        if parts.scheme not in ("http", "https") or not parts.hostname or not parts.netloc:
            raise ValueError()
        if parts.username is not None or parts.password is not None:
            raise ValueError()
        _ = parts.port
    except ValueError:
        raise DownloadError("Utilise une URL HTTP ou HTTPS valide, sans identifiants.") from None
    return parts


def filename(url):
    name = unquote(validate_url(url).path.rsplit("/", 1)[-1])
    name = re.sub(r"[/\\\x00-\x1f\x7f]", "_", name).strip().lstrip(".")
    return name.encode("utf-8")[:210].decode("utf-8", "ignore") or "telechargement"


def _session():
    s = requests.Session()
    s.headers.update({"Accept-Encoding": "identity", "User-Agent": "Elan/0.1"})
    # Un lien externe ne doit pas récupérer d’identifiants dans ~/.netrc.
    s.auth = lambda request: request
    return s


@contextmanager
def _get(session, url, headers=None):
    """Suivre les redirections avec une limite, sans rétrograder HTTPS."""
    for _ in range(8):
        validate_url(url)
        with session.get(url, headers=headers, stream=True, allow_redirects=False,
                         timeout=TIMEOUT) as r:
            if not r.is_redirect:
                if r.status_code == 429 or (r.status_code == 503 and "Retry-After" in r.headers):
                    raise DownloadError("Le serveur demande de réessayer plus tard.")
                yield r
                return
            target = urljoin(r.url, r.headers["Location"])
            if urlsplit(r.url).scheme == "https" and validate_url(target).scheme != "https":
                raise DownloadError("Redirection de HTTPS vers HTTP refusée.")
            url = target
    raise DownloadError("Trop de redirections.")


def _size(response):
    length = response.headers.get("Content-Length", "")
    if response.headers.get("Content-Encoding", "identity").lower() != "identity":
        return None
    if length.isascii() and length.isdigit() and len(length) < 20:
        return int(length)
    return None


def _validator(headers):
    tag = headers.get("ETag")
    if tag is not None:
        if re.fullmatch(r'"[^"\x00-\x20\x7f]*"', tag):
            return "ETag", tag
        return None
    # RFC 9110 §8.8.2.2. Un horodatage trop récent est ambigu.
    try:
        modified = headers["Last-Modified"]
        age = parsedate_to_datetime(headers["Date"]) - parsedate_to_datetime(modified)
        if age.total_seconds() >= 60:
            return "Last-Modified", modified
    except (KeyError, TypeError, ValueError, OverflowError):
        pass
    return None


def _check_range(response, start, stop, total=None):
    """stop est exclusif, contrairement à la borne de fin dans HTTP."""
    match = re.fullmatch(r"bytes (\d{1,19})-(\d{1,19})/(\d{1,19})",
                         response.headers.get("Content-Range", ""), re.I)
    if response.status_code != 206 or not match:
        raise UseSingle("Plages HTTP indisponibles.")
    first, last, length = map(int, match.groups())
    stop = min(length, stop)
    if (start >= stop or (first, last) != (start, stop - 1)
            or (total is not None and total != length)
            or _size(response) not in (None, stop - start)
            or response.headers.get("Content-Encoding", "identity").lower() != "identity"):
        raise UseSingle("Réponse partielle incohérente.")
    return length


def range_headers(start, stop, validator):
    headers = {"Range": f"bytes={start}-{stop-1}"}
    if validator:
        headers["If-Range"] = validator[1]
    return headers


class Planner:
    """Ajuste la concurrence et la taille du prochain bloc d’après le débit utile."""

    def __init__(self, limit, initial_rate):
        self.limit = limit
        self.target = min(2, limit)
        self.best = 1
        self.best_rate = initial_rate
        # Au-delà de huit flux, mesurer le gain sur de courtes séries de plages
        # de taille égale avant de répartir les gros blocs.
        self.probing = limit > STANDARD_MAX
        if self.probing:
            # Environ 100 ms de données par flux, entre 256 et 512 Kio.
            units = min(4, round(0.1 * initial_rate / INITIAL))
        else:
            units = min(8, round(initial_rate / INITIAL))
        self.block = max(2, units) * INITIAL
        self.since = time.monotonic()
        self.samples = self.volume = 0
        self.hold = 0

    def finished(self, length, now):
        self.samples += 1
        self.volume += length
        elapsed = now - self.since
        if self.probing:
            if self.samples < self.target:
                return
        elif self.samples < 2 * self.target or (elapsed < 0.8 and self.samples < 6 * self.target):
            return
        rate = self.volume / max(elapsed, 0.001)
        per_stream = rate / self.target
        measured = self.target
        if self.target == self.best and self.target > 1 and rate < self.best_rate * 0.7:
            self.target = self.best = max(1, self.target // 2)
            self.best_rate = rate
            self.hold = 1
        elif self.target == self.best:
            self.best_rate = (self.best_rate + rate) / 2
            if self.hold:
                self.hold -= 1
            else:
                self.target = min(self.limit, self.target * 2)
        elif rate >= self.best_rate * 1.1:
            self.best, self.best_rate = self.target, rate
            self.target = min(self.limit, self.target * 2)
        else:
            self.target = self.best
            self.hold = 2
        if self.probing and self.target <= measured:
            self.probing = False
            # Un palier sans gain fixe le plafond pour le reste de ce fichier.
            self.limit = self.target
        if self.limit == 1:
            # Si deux connexions n’aident pas, éviter de payer un aller-retour
            # par petit bloc. Conserver la borne de reprise de 8 Mio.
            self.block = MAX_BLOCK
        elif not self.probing:
            # Viser deux secondes par requête une fois la montée en charge terminée.
            self.block = min(MAX_BLOCK, max(INITIAL, round(2 * per_stream / INITIAL) * INITIAL))
        self.samples = self.volume = 0
        self.since = now


class _Transfer:
    def __init__(self, fd, progress, cancel):
        self.fd = fd
        self.cancel = cancel
        self.abort = Event()
        self.callback = progress
        self.lock = Lock()
        self.done = self.active = self.peak = 0
        self.total = None
        self.fallback = ""
        self.phase = "Connexion"
        self.last = self.started = time.monotonic()
        self.previous = 0
        self.speed = 0

    def check(self):
        if self.cancel.is_set() or self.abort.is_set():
            raise Cancelled("Transfert annulé.")

    def report(self, *, delta=0, active=None, phase=None):
        with self.lock:
            self.done += delta
            if active is not None:
                self.active = active
                self.peak = max(self.peak, active)
            if phase is not None:
                self.phase = phase
            now = time.monotonic()
            if now - self.last >= 0.25:
                self.speed = max(0, self.done - self.previous) / (now - self.last)
                self.previous, self.last = self.done, now
            elif phase is None:
                return
            if self.callback:
                self.callback(Progress(self.done, self.total, self.active,
                                       self.peak, self.speed, self.phase))

    def write(self, response, start, end):
        pos = start
        try:
            for chunk in response.iter_content(16 * KIB):
                self.check()
                if end is not None and pos + len(chunk) > end:
                    raise UseSingle("Le contenu dépasse la taille annoncée.")
                view = memoryview(chunk)
                while view:
                    count = os.pwrite(self.fd, view, pos)
                    if count <= 0:
                        raise DownloadError("Écriture interrompue.")
                    view = view[count:]
                    pos += count
                self.report(delta=len(chunk))
            if end is not None and pos != end:
                raise requests.ConnectionError("Réponse incomplète")
        except requests.RequestException:
            # Une nouvelle tentative réécrira la plage depuis son début.
            self.report(delta=start - pos)
            raise

    def single(self, response):
        if response.status_code != 200 or "Content-Range" in response.headers:
            raise DownloadError(f"Téléchargement complet refusé (HTTP {response.status_code}).")
        self.total = _size(response)
        self.report(active=1, phase="Flux unique")
        try:
            self.write(response, 0, self.total)
        except UseSingle as err:
            raise DownloadError(str(err)) from None

    def part(self, session, url, start, stop, validator):
        headers = range_headers(start, stop, validator)
        for attempt in range(3):
            self.check()
            try:
                with _get(session, url, headers) as r:
                    if r.status_code in (500, 502, 503, 504):
                        raise requests.ConnectionError("Erreur serveur temporaire")
                    _check_range(r, start, stop, self.total)
                    if r.url != url or (validator and r.headers.get(validator[0]) != validator[1]):
                        raise UseSingle("La version du fichier a changé.")
                    self.write(r, start, stop)
                return
            except requests.RequestException as err:
                if attempt == 2:
                    raise UseSingle("Segment indisponible après trois essais.") from err
                if self.cancel.wait(0.3 * 2**attempt):
                    self.check()

    def parallel(self, session, url, validator, limit, rate):
        plan = Planner(limit, rate)
        pos = INITIAL
        pending = {}
        idle = [session]
        cookies = session.cookies.copy()
        self.report(phase="Téléchargement parallèle")
        with ExitStack() as stack, ThreadPoolExecutor(max_workers=limit) as pool:
            try:
                while pending or pos < self.total:
                    self.check()
                    # Pendant la mesure, les flux d’une série doivent finir avant
                    # d’en ouvrir d’autres. Ensuite, réaffecter chaque flux libéré.
                    schedule = not (plan.probing and pending)
                    while schedule and pos < self.total and len(pending) < plan.target:
                        if not idle:
                            s = stack.enter_context(_session())
                            s.cookies.update(cookies)
                            idle.append(s)
                        s = idle.pop()
                        # Sur la fin, garder assez de plages pour les flux libres.
                        remaining = self.total - pos
                        slots = plan.target - len(pending)
                        block = min(plan.block, max(INITIAL, (remaining + slots - 1) // slots))
                        end = min(pos + block, self.total)
                        if self.total - end < INITIAL // 2:
                            end = self.total
                        task = pool.submit(self.part, s, url, pos, end, validator)
                        pending[task] = (s, end - pos)
                        pos = end
                    self.report(active=len(pending))
                    complete, _ = wait(pending, timeout=0.2, return_when=FIRST_COMPLETED)
                    for task in complete:
                        task.result()
                        s, length = pending.pop(task)
                        idle.append(s)
                        plan.finished(length, time.monotonic())
            finally:
                self.abort.set()
                for task in pending:
                    task.cancel()

    def run(self, session, url, limit, expected):
        self.check()
        self.report(active=1, phase="Connexion")
        if limit > 1:
            try:
                with _get(session, url, {"Range": f"bytes=0-{INITIAL-1}"}) as r:
                    if r.status_code == 200:
                        self.fallback = "Le serveur a fourni le fichier entier."
                        return self.single(r)
                    if r.status_code >= 400 and r.status_code not in (400, 403, 405, 416, 501):
                        raise DownloadError(f"Requête refusée (HTTP {r.status_code}).")
                    self.total = _check_range(r, 0, INITIAL)
                    validator = _validator(r.headers)
                    if self.total > INITIAL and not validator and not expected:
                        raise UseSingle("Aucun identifiant de version fiable.")
                    self.report(phase="Premier segment")
                    first_byte = time.monotonic()
                    try:
                        self.write(r, 0, min(INITIAL, self.total))
                    except requests.ConnectionError as err:
                        raise UseSingle("Premier segment interrompu.") from err
                    except requests.exceptions.ChunkedEncodingError as err:
                        raise UseSingle("Premier segment incomplet.") from err
                    final_url = r.url
                if self.total > INITIAL:
                    # Les négociations DNS et TLS ne mesurent pas le débit des données.
                    rate = INITIAL / max(0.001, time.monotonic() - first_byte)
                    self.parallel(session, final_url, validator, limit, rate)
                return
            except UseSingle as err:
                self.fallback = str(err)
                self.abort.clear()
                self.check()
                os.ftruncate(self.fd, 0)
                self.total = None
                self.done = self.previous = self.speed = 0
                self.last = time.monotonic()
                self.report(active=1, phase="Reprise en flux unique")
        with _get(session, url) as r:
            self.single(r)


def download(url, path, *, limit=4, sha256=None, progress=None, cancel=None):
    """Créer un nouveau fichier vérifié. Ne jamais remplacer un fichier existant."""
    validate_url(url)
    if type(limit) is not int or not 1 <= limit <= MAX_STREAMS:
        raise DownloadError(f"Choisis entre 1 et {MAX_STREAMS} connexions.")
    if sha256 is not None and not re.fullmatch("[0-9a-fA-F]{64}", sha256):
        raise DownloadError("L’empreinte SHA-256 doit contenir 64 chiffres hexadécimaux.")
    path = Path(path)
    if os.path.lexists(path):
        raise DownloadError(f"Ce fichier existe déjà — {path}")
    cancel = cancel or Event()
    with NamedTemporaryFile(dir=path.parent, prefix=".elan-", suffix=".part") as out, _session() as s:
        t = _Transfer(out.fileno(), progress, cancel)
        try:
            t.run(s, url, limit, sha256)
        except requests.RequestException as err:
            if cancel.is_set():
                raise Cancelled("Transfert annulé.") from None
            raise DownloadError(f"Échec réseau ({type(err).__name__}).") from None
        t.abort.clear()
        t.check()
        elapsed = max(0.000001, time.monotonic() - t.started)
        if t.done != os.fstat(out.fileno()).st_size or (t.total is not None and t.done != t.total):
            raise DownloadError("Taille du fichier incohérente.")
        t.report(active=0, phase="Vérification SHA-256")
        digest = hashlib.sha256()
        out.seek(0)
        for data in iter(lambda: out.read(1024 * KIB), b""):
            t.check()
            digest.update(data)
        actual = digest.hexdigest()
        if sha256 and actual != sha256.lower():
            raise DownloadError("Empreinte SHA-256 incorrecte. Le fichier a été rejeté.")
        os.fsync(out.fileno())
        t.check()
        # Un lien atomique ne peut pas écraser un fichier créé pendant le transfert.
        os.link(out.name, path)
        return Result(path, t.done, elapsed, actual, t.peak, t.fallback)
