// Keep the original image streaming. Only a fully validated, contiguous
// suffix can replace unread bytes. The observer never stalls the source.
import { clearTimeout, setTimeout } from "resource://gre/modules/Timer.sys.mjs";
import { ElanPolicy } from "resource://gre/modules/ElanPolicy.sys.mjs";

const Input = Components.Constructor(
  "@mozilla.org/io/arraybuffer-input-stream;1", "nsIArrayBufferInputStream", "setData");
const Binary = Components.Constructor(
  "@mozilla.org/binaryinputstream;1", "nsIBinaryInputStream", "setInputStream");
const qi = ChromeUtils.generateQI(["nsIStreamListener", "nsIRequestObserver"]);
const aborted = Cr.NS_BINDING_ABORTED;

function responseHeaders(channel) {
  const headers = Object.create(null);
  channel.visitResponseHeaders({visitHeader(name, value) {
    const key = name.toLowerCase();
    headers[key] = key in headers ? headers[key] + ", " + value : value;
  }});
  return headers;
}

function candidate(channel) {
  if (channel.responseStatus !== 200 || channel.requestMethod !== "GET" ||
      !channel.originalURI.equals(channel.URI)) return null;
  const info = channel.loadInfo;
  const bc = info.browsingContext;
  const principal = info.loadingPrincipal;
  if (!bc || bc !== bc.top || !bc.isActive || !principal?.isContentPrincipal ||
      !bc.currentWindowGlobal?.documentPrincipal.equals(principal) ||
      principal.originNoSuffix !== channel.URI.prePath) return null;
  // Keep the first native port narrower than the extension. Only same-origin
  // public representations with no query, credentials, negotiation or refresh.
  const url = new URL(channel.URI.spec);
  if ((url.protocol !== "https:" && url.hostname !== "127.0.0.1") ||
      url.search || url.hash || url.username || url.password) return null;
  const h = responseHeaders(channel);
  const total = Number(h["content-length"]);
  const mime = (h["content-type"] || "").split(";")[0].trim().toLowerCase();
  if (!/^image\/(jpeg|png|webp|avif|gif)$/.test(mime) ||
      !ElanPolicy.explicit(h) || ElanPolicy.cache(h) || ElanPolicy.varies(h) ||
      ElanPolicy.segmentation(total, h).length) return null;
  const request = [];
  channel.visitRequestHeaders({visitHeader(name, value) {
    request.push({name, value: name.toLowerCase() === "accept" ? value : ""});
  }});
  const policy = ElanPolicy.request(url, false, true, request);
  if (policy.reasons.length || policy.refresh || request.some(h =>
    h.name.toLowerCase() === "save-data")) return null;
  return {total, mime, etag: h.etag, accept: policy.accept, principal};
}

function fetchPart(job, start, end) {
  const {source, principal, total, etag, mime, accept} = job;
  const security = Ci.nsILoadInfo;
  const channel = Services.io.newChannelFromURI(source.URI, null, principal, principal,
    security.SEC_REQUIRE_SAME_ORIGIN_DATA_IS_BLOCKED | security.SEC_COOKIES_OMIT,
    Ci.nsIContentPolicy.TYPE_FETCH).QueryInterface(Ci.nsIHttpChannel);
  channel.loadFlags |= Ci.nsIRequest.LOAD_ANONYMOUS | Ci.nsIRequest.LOAD_BYPASS_CACHE |
    Ci.nsIRequest.INHIBIT_CACHING;
  channel.redirectionLimit = 0;
  channel.setRequestHeader("Range", "bytes=" + start + "-" + (end - 1), false);
  channel.setRequestHeader("If-Range", etag, false);
  if (accept) channel.setRequestHeader("Accept", accept, false);
  job.extra.add(channel);
  return new Promise((resolve, reject) => {
    let buffer = null, offset = 0;
    channel.asyncOpen({
      QueryInterface: qi,
      onStartRequest() {
        const h = responseHeaders(channel);
        if (channel.responseStatus !== 206 || !channel.URI.equals(source.URI) ||
            h.etag !== etag || h["content-range"] !== "bytes " + start + "-" + (end - 1) + "/" + total ||
            Number(h["content-length"]) !== end - start ||
            (h["content-encoding"] || "identity") !== "identity" ||
            (h["content-type"] || "").split(";")[0].trim().toLowerCase() !== mime ||
            ElanPolicy.cache(h, true) || ElanPolicy.varies(h)) {
          channel.cancel(aborted);
          return;
        }
        buffer = new ArrayBuffer(end - start);
      },
      onDataAvailable(request, input, _, count) {
        if (!buffer || offset + count > buffer.byteLength) throw Cr.NS_ERROR_UNEXPECTED;
        const stream = new Binary(input);
        const bytes = new Uint8Array(buffer, offset, count);
        bytes.set(stream.readByteArray(count));
        offset += count;
      },
      onStopRequest(request, status) {
        job.extra.delete(channel);
        if (Components.isSuccessCode(status) && buffer && offset === end - start) {
          resolve({start, end, buffer});
        } else reject(new Error("Invalid range response"));
      },
    });
  });
}

export function createRanges(lib, ctypes, stats, work, changed) {
  const u = ctypes.uint32_t;
  const slots = lib.declare("elan_ranges", ctypes.default_abi, u, u, u, u, u, u, u, u);
  const cut = lib.declare("elan_cut", ctypes.default_abi, u, u, u, u, u);
  const jobs = new Set();
  let cooldown = 0;

  function finish(job, failed = false) {
    if (!jobs.delete(job)) return;
    clearTimeout(job.timer);
    for (const channel of job.extra) channel.cancel(aborted);
    job.extra.clear();
    job.parts = null;
    if (failed) {
      stats.fallback++;
      cooldown = Date.now() + 15000;
    }
    changed();
  }

  function splice(job) {
    if (!job.parts || job.cursor < job.parts[0].start || job.cursor >= job.total) return;
    const start = job.cursor;
    for (const part of job.parts) {
      if (job.cursor >= part.end) continue;
      const count = part.end - job.cursor;
      const stream = new Input(part.buffer, job.cursor - part.start, count);
      job.original.onDataAvailable(job.source, stream, job.cursor, count);
      job.cursor += count;
    }
    job.complete = true;
    stats.assembled++;
    stats.inserted += job.cursor - start;
    finish(job);
    job.source.cancel(aborted);
  }

  async function start(job) {
    const offset = job.cursor;
    const parts = [];
    for (let index = 1; index <= job.slots; index++) {
      const a = cut(job.total, offset, job.slots, index);
      const b = cut(job.total, offset, job.slots, index + 1);
      if (a < offset || b <= a || b > job.total) throw new Error("Invalid range plan");
      stats.requested++;
      parts.push(fetchPart(job, a, b));
    }
    const buffers = await Promise.all(parts);
    if (!jobs.has(job)) return;
    job.parts = buffers;
    splice(job);
  }

  function probe(job) {
    const now = Date.now();
    const age = Math.max(1, now - job.since);
    if (age > 30000) return finish(job, true);
    if (job.cursor < 32768 || age < 96 || (job.total < 1048576 && age < 160)) return;
    if (!job.ready) job.ready = now;
    let rate = 0, used = 0;
    let flags = (job.entry.rank === 0 ? 1 : 0) | (work(job.entry.tab) ? 2 : 0) |
      (cooldown > now ? 4 : 0) | (jobs.size === 1 ? 8 : 0);
    for (const other of jobs) {
      if (now - other.since >= 96) rate += other.cursor / (now - other.since);
      used += other.slots;
      if (other !== job && other.entry.rank > job.entry.rank) flags |= 16;
    }
    const count = slots(job.total, job.cursor, age, now - job.ready, Math.floor(rate), used, flags);
    if (!count) return finish(job);
    if (count === 3) return;
    job.slots = count;
    start(job).catch(() => finish(job, true));
  }

  function inspect(source, entry) {
    const spec = candidate(source);
    if (!spec || jobs.size >= 32 || cooldown > Date.now() ||
        [...jobs].filter(x => x.entry.tab === entry.tab).length >= 12) {
      stats.skipped++;
      return;
    }
    const job = {...spec, entry, source, since: Date.now(), slots: 0, cursor: 0, extra: new Set()};
    const listener = {
      QueryInterface: qi,
      onStartRequest(request) {
        job.original.onStartRequest(request);
      },
      onDataAvailable(request, stream, offset, count) {
        job.original.onDataAvailable(request, stream, offset, count);
        if (!jobs.has(job)) return;
        if (offset !== job.cursor) return finish(job);
        job.cursor += count;
        try {
          if (!job.slots) probe(job);
          else if (job.parts) splice(job);
          else if (job.cursor >= job.total * 0.9) finish(job);
        } catch { finish(job, true); }
      },
      onStopRequest(request, status) {
        finish(job);
        job.original.onStopRequest(request, job.complete ? Cr.NS_OK : status);
      },
    };
    job.original = source.QueryInterface(Ci.nsITraceableChannel).setNewListener(listener);
    jobs.add(job);
    stats.probes++;
    job.timer = setTimeout(() => finish(job, true), 30000);
  }

  return {inspect, close() {
    for (const job of jobs) finish(job);
  }};
}
