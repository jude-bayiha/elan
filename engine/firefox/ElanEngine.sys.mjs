// Loaded once in the parent process of the dedicated Élan runtime.
import { ctypes } from "resource://gre/modules/ctypes.sys.mjs";

// Necko snapshots UrgentStart in BeginConnect, before http-on-before-connect.
const before = "http-on-opening-request";
const stop = "http-on-stop-request";
const failed = "http-on-failed-opening-request";
const classes = Ci.nsIClassOfService;
const types = Ci.nsIContentPolicy;
// Kind codes and reasons are part of elan_abi() version 1.
const names = ["other", "document", "style", "script", "font", "data", "image", "media"];
const kinds = new Map([
  [types.TYPE_DOCUMENT, 1], [types.TYPE_STYLESHEET, 2], [types.TYPE_SCRIPT, 3],
  [types.TYPE_FONT, 4], [types.TYPE_FETCH, 5], [types.TYPE_XMLHTTPREQUEST, 5],
  [types.TYPE_IMAGE, 6], [types.TYPE_IMAGESET, 6], [types.TYPE_MEDIA, 7],
]);
const reasons = ["default", "protected", "document", "blocking", "explicit", "font"];
const maxChannels = 1024;
const expiryMs = 30000;

function counters() {
  return {seen: 0, changed: 0, promoted: 0, urgent: 0, already: 0};
}

export function start() {
  const file = Services.dirsvc.get("GreD", Ci.nsIFile);
  file.append("libelan_engine.so");
  const lib = ctypes.open(file.path);
  const u32 = ctypes.uint32_t;
  const abi = lib.declare("elan_abi", ctypes.default_abi, u32);
  const decide = lib.declare("elan_plan", ctypes.default_abi, u32,
    u32, u32, ctypes.int32_t, u32, u32, u32);
  if (abi() !== 1 || classes.Leader !== 1 || classes.UrgentStart !== 64 ||
      Ci.nsISupportsPriority.PRIORITY_HIGHEST !== -20) {
    throw new Error("Unsupported Élan or Firefox scheduling ABI");
  }
  const control = Services.env.get("ELAN_ENGINE_CONTROL") === "1";
  const record = Services.env.get("ELAN_ENGINE_NO_STATS") !== "1";
  const report = {
    schema: 1, firefox: Services.appinfo.version, mode: control ? "control" : "engine",
    types: Object.fromEntries(names.map(name => [name, counters()])),
    reasons: Object.fromEntries(reasons.map(name => [name, 0])),
    skips: {method: 0, inactive: 0, capacity: 0}, expired: 0, errors: 0,
  };
  // Keep origin keys in memory only. Never retain a channel, tab or URI object.
  const active = new Map();
  const pending = new Map();
  let lease = null;
  let nextSweep = 0;
  let dirty = false;
  let timer = null;
  let writing = Promise.resolve();
  const statsPath = PathUtils.join(PathUtils.profileDir, "elan-engine.json");

  function flush() {
    timer?.cancel();
    timer = null;
    if (record && dirty) {
      dirty = false;
      const snapshot = JSON.stringify(report);
      writing = writing.then(() => IOUtils.writeUTF8(statsPath, snapshot, {
        tmpPath: statsPath + ".tmp",
      })).catch(() => console.error("Élan could not save anonymous counters"));
    }
    return writing;
  }
  function changed() {
    if (!record) return;
    dirty = true;
    if (!timer) {
      timer = Cc["@mozilla.org/timer;1"].createInstance(Ci.nsITimer);
      timer.initWithCallback(flush, 1000, Ci.nsITimer.TYPE_ONE_SHOT);
    }
  }
  function release(id) {
    const item = active.get(id);
    if (!item) return;
    active.delete(id);
    if (id === lease) lease = null;
    const count = pending.get(item.key);
    if (count === 1) pending.delete(item.key);
    else pending.set(item.key, count - 1);
  }

  const observer = {
    observe(subject, topic) {
      try {
        if (!(subject instanceof Ci.nsIHttpChannel)) return;
        const channel = subject;
        const id = channel.channelId;
        if (topic !== before) {
          release(id);
          return;
        }
        const info = channel.loadInfo;
        const context = info.browsingContext;
        if (!context?.isContent || info.originAttributes.privateBrowsingId !== 0 ||
            context.top.usePrivateBrowsing || active.has(id)) return;
        if (!channel.URI.schemeIs("https") && !channel.URI.schemeIs("http")) return;
        changed();
        if (channel.requestMethod !== "GET") {
          report.skips.method++;
          return;
        }
        if (!context.top.isActive) {
          report.skips.inactive++;
          return;
        }
        const now = Date.now();
        if (now >= nextSweep) {
          nextSweep = now + 1000;
          for (const [key, item] of active) {
            if (now - item.start >= expiryMs) {
              release(key);
              report.expired++;
            }
          }
        }
        if (active.size >= maxChannels) {
          report.skips.capacity++;
          return;
        }
        const key = context.top.id + "|" + channel.URI.scheme + "|" + channel.URI.hostPort;
        const count = pending.get(key) || 0;
        const kind = kinds.get(info.externalContentPolicyType) ?? 0;
        const priority = channel.QueryInterface(Ci.nsISupportsPriority);
        const service = channel.QueryInterface(classes);
        const flags = service.classFlags;
        const hint = service.fetchPriority;
        const signals = (flags & classes.Leader ? 1 : 0) |
          (hint === classes.FETCHPRIORITY_HIGH ? 2 : 0) |
          (hint === classes.FETCHPRIORITY_LOW ? 4 : 0) |
          (flags & (classes.Background | classes.Speculative | classes.Tail) ? 8 : 0) |
          (flags & classes.UrgentStart ? 16 : 0);
        const limit = Services.prefs.getIntPref("network.http.max-persistent-connections-per-server", 6);
        const current = priority.priority;
        const plan = decide(kind, signals, current, count, Math.max(0, limit), Number(lease === null));
        const target = (plan << 16) >> 16;
        const urgent = !!(plan & 0x10000);
        const reason = reasons[plan >>> 17];
        if (!reason || target > current || (target < -20 && target !== current)) {
          report.errors++;
          return;
        }
        const row = report.types[names[kind]];
        row.seen++;
        report.reasons[reason]++;
        active.set(id, {key, start: now});
        pending.set(key, count + 1);
        if (target === current && !urgent && (plan >>> 17) >= 2) row.already++;
        if (control) return;
        if (target !== current) {
          priority.priority = target;
          if (priority.priority === target) {
            row.promoted++;
            row.changed++;
          } else report.errors++;
        }
        if (urgent) {
          service.addClassFlags(classes.UrgentStart);
          if (service.classFlags & classes.UrgentStart) {
            lease = id;
            row.urgent++;
            if (target === current) row.changed++;
          } else report.errors++;
        }
      } catch {
        // An unsupported or disappearing channel must never interrupt navigation.
        report.errors++;
        changed();
      }
    },
  };
  const { AsyncShutdown } = ChromeUtils.importESModule("resource://gre/modules/AsyncShutdown.sys.mjs");
  AsyncShutdown.profileBeforeChange.addBlocker("Élan: finish local counters", () => {
    for (const topic of [before, stop, failed]) Services.obs.removeObserver(observer, topic);
    lib.close();
    return flush();
  });
  for (const topic of [before, stop, failed]) Services.obs.addObserver(observer, topic);
  changed();
}
