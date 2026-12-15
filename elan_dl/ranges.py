"""Shared HTTP range checks for the downloader and the network-free Firefox host."""
import re

KIB = 1024
STANDARD_MAX = 8
MAX_STREAMS = 16


class UseSingle(Exception):
    """The server can no longer guarantee consistent ranges."""


def _size(response):
    length = response.headers.get("content-length", "")
    if response.headers.get("content-encoding", "identity").lower() != "identity":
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
    # RFC 9110 §8.8.2.2. A recent timestamp may be ambiguous.
    try:
        from email.utils import parsedate_to_datetime
        modified = headers["Last-Modified"]
        age = parsedate_to_datetime(headers["Date"]) - parsedate_to_datetime(modified)
        if age.total_seconds() >= 60:
            return "Last-Modified", modified
    except (KeyError, TypeError, ValueError, OverflowError):
        pass
    return None


def _check_range(response, start, stop, total=None):
    """The stop offset is exclusive. HTTP end offsets are inclusive."""
    match = re.fullmatch(r"bytes (\d{1,19})-(\d{1,19})/(\d{1,19})",
                         response.headers.get("content-range", ""), re.I)
    if response.status_code != 206 or not match:
        raise UseSingle("Plages HTTP indisponibles.")
    first, last, length = map(int, match.groups())
    stop = min(length, stop)
    if (start >= stop or (first, last) != (start, stop - 1)
            or (total is not None and total != length)
            or _size(response) not in (None, stop - start)
            or response.headers.get("content-encoding", "identity").lower() != "identity"):
        raise UseSingle("Réponse partielle incohérente.")
    return length


def range_headers(start, stop, validator):
    headers = {"Range": f"bytes={start}-{stop-1}"}
    if validator:
        headers["If-Range"] = validator[1]
    return headers
