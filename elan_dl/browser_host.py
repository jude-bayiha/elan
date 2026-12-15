"""Firefox native messaging host. Receives no URLs and never accesses the network."""
import json
import struct
import sys
from types import SimpleNamespace

from .ranges import KIB, UseSingle, _check_range, _validator, range_headers

MIN_SIZE = 512 * KIB
THREE_STREAMS = 6 * 1024 * KIB
MAX_SIZE = 16 * 1024 * KIB
SIZE = struct.Struct("=I")


def plan(total, tag, offset=0, slots=2):
    if type(total) is not int or not MIN_SIZE <= total <= MAX_SIZE:
        return None
    if type(offset) is not int or not 0 <= offset <= total // 4:
        return None
    if type(slots) is not int or slots not in (1, 2):
        return None
    if not isinstance(tag, str) or len(tag) > 256 or not tag.isascii():
        return None
    validator = _validator({"ETag": tag})
    if not validator:
        return None
    # Let the original response deliver the first bytes immediately.
    # Reserve the last extra third for the largest resources.
    streams = 3 if slots == 2 and total >= THREE_STREAMS else 2
    remaining = total - offset
    return [{"start": start, "stop": stop, "headers": range_headers(start, stop, validator)}
            for i in range(1, streams)
            for start, stop in [(offset + remaining * i // streams,
                                 offset + remaining * (i + 1) // streams)]]


def handle(message, reader=None):
    op = message["op"]
    if op == "ping":
        return True
    if op in ("journal", "bilan"):
        from . import journal
        if op == "journal":
            return journal.record(message["event"])
        report = journal.summary() if reader is None else reader.read()
        return {**report, "libelles": {"exclusions": journal.DEPENDENCY_SKIPS,
                                       "non_lancees": journal.NOT_SENT}}
    total, tag = message.get("total"), message.get("etag")
    parts = plan(total, tag, message.get("offset", 0), message.get("slots", 2))
    if not parts or op == "plan":
        return parts
    if op != "verify" or len(message["results"]) != len(parts):
        return False
    for part, result in zip(parts, message["results"]):
        raw = result["headers"]
        headers = {name.lower(): value for name, value in raw.items()}
        if len(headers) != len(raw):
            return False
        response = SimpleNamespace(headers=headers, status_code=result["status"])
        if headers.get("etag") != tag or result["length"] != part["stop"] - part["start"]:
            return False
        _check_range(response, part["start"], part["stop"], total)
    return True


def serve(source=None, sink=None):
    source = source or sys.stdin.buffer
    sink = sink or sys.stdout.buffer
    reader = None
    while len(prefix := source.read(SIZE.size)) == SIZE.size:
        length, = SIZE.unpack(prefix)
        if length == 0 or length > 16384:
            return
        raw = source.read(length)
        if len(raw) != length:
            return
        try:
            request = json.loads(raw)
            seq = request["id"]
            if type(seq) is not int:
                return
        except (ValueError, KeyError, TypeError, RecursionError):
            return
        try:
            if reader is None and request.get("op") == "bilan":
                from .journal import SummaryReader
                reader = SummaryReader()
            answer = handle(request, reader)
        except (UseSingle, KeyError, ValueError, TypeError, AttributeError, OSError):
            answer = False
        data = json.dumps({"id": seq, "value": answer}).encode()
        sink.write(SIZE.pack(len(data)) + data)
        sink.flush()
