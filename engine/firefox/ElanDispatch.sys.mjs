import { clearTimeout, setTimeout } from "resource://gre/modules/Timer.sys.mjs";

export class ElanViewportParent extends JSWindowActorParent {
  releases = new Set();

  receiveMessage({name}) {
    if (name === "Elan:Invalidate") this.invalidate();
  }

  didDestroy() {
    this.invalidate();
  }

  invalidate() {
    for (const release of this.releases) release();
  }
}

export function createDispatch(lib, ctypes, stats, work) {
  const u = ctypes.uint32_t, d = ctypes.double, abi = ctypes.default_abi;
  const rank = lib.declare("elan_rank", abi, u, d, d, d, d, d, d);
  const batch = lib.declare("elan_batch", abi, u, u, u, u, u);
  const overlap = lib.declare("elan_tail_delay", abi, u, u, u, u);
  ChromeUtils.registerWindowActor("ElanViewport", {
    parent: {esModuleURI: "resource://gre/modules/ElanDispatch.sys.mjs"},
    child: {esModuleURI: "resource://gre/modules/ElanViewportChild.sys.mjs"},
    allFrames: false, safeForUntrustedWebProcess: true, matches: ["https://*/*", "http://*/*"],
  });
  const groups = new Set(), collecting = new Map(), queued = new Map();
  const now = () => Date.now();

  function send(item, follow = false) {
    if (!item.channel) return;
    const channel = item.channel;
    item.channel = null;
    if (!follow) queued.delete(item.id);
    try { channel.resume(); } catch { stats.resumeErrors++; }
  }

  function create(tab, actor) {
    const g = {start: now(), actor, tab, items: [], ahead: new Set()};
    const release = () => {
      if (!groups.delete(g)) return;
      actor.releases.delete(release);
      if (collecting.get(tab) === g) collecting.delete(tab);
      clearTimeout(g.timer);
      for (const item of g.items) {
        queued.delete(item.id);
        send(item);
      }
    };
    g.release = release;
    actor.releases.add(release);
    groups.add(g);
    collecting.set(tab, g);
    g.timer = setTimeout(() => collect(g), 4);
    return g;
  }

  function admit(channel, item, context) {
    if (!item || item.kind !== 6 || context !== context.top || queued.size >= 192 ||
        queued.has(channel.channelId) || channel.URI.userPass || channel.URI.spec.length > 2048 ||
        (item.signals & 8)) return;
    const global = context.currentWindowGlobal;
    if (!global || !global.documentPrincipal?.equals(channel.loadInfo.loadingPrincipal)) return;
    if (channel.loadInfo.innerWindowID && channel.loadInfo.innerWindowID !== global.innerWindowId) return;
    const actor = global.getActor("ElanViewport");
    if (!actor || (item.signals & 2 && !collecting.has(item.tab))) return;
    let size = 0;
    for (const entry of queued.values()) if (entry.group.tab === item.tab) size++;
    if (size >= 64) return;
    let g = collecting.get(item.tab);
    if (g && g.actor !== actor) {
      g.release();
      g = null;
    }
    g ??= create(item.tab, actor);
    const entry = {id: channel.channelId, channel, item, group: g, url: channel.URI.specIgnoringRef};
    channel.suspend();
    g.last = now();
    g.items.push(entry);
    queued.set(entry.id, entry);
  }

  async function collect(g) {
    if (!groups.has(g)) return;
    const remain = Math.min(g.start + 16, g.last + 6) - now();
    if (g.items.length >= 3 && remain > 0) {
      g.timer = setTimeout(() => collect(g), remain);
      return;
    }
    collecting.delete(g.tab);
    const items = g.items.filter(x => x.channel);
    if (items.length < 3) return g.release();
    stats.batches++;
    g.timer = setTimeout(() => { stats.fallback++; g.release(); }, 35);
    try {
      const query = g.actor.sendQuery("Elan:Layout", items.map(i => i.url));
      for (const item of items) item.url = null;
      const reply = await query;
      if (!groups.has(g)) return;
      if (!reply || reply.boxes.length !== items.length) throw new Error("Missing layout");
      let compact = true;
      let remaining = 320;
      for (const [i, entry] of items.entries()) {
        const boxes = reply.boxes[i];
        if (!Array.isArray(boxes) || (remaining -= boxes.length) < 0) throw new Error("Invalid layout");
        let value = entry.item.signals & 2 ? 2 : boxes.length ? 0 : 1;
        for (const [x, y, w, h, high] of boxes) {
          const score = high ? 2 : rank(x, y, w, h, reply.width, reply.height);
          if (score === 2 && (high || w > 64 || h > 64)) compact = false;
          value = Math.max(value, score);
        }
        entry.item.rank = value;
      }
      const high = items.filter(e => e.channel && e.item.rank === 2);
      const low = items.filter(e => e.channel && e.item.rank === 0);
      const flags = work(g.tab) | Number(compact) |
        (items.indexOf(high.at(-1)) < items.indexOf(low[0]) ? 2 : 0);
      const plan = batch(items.length, high.length, low.length, flags);
      const limit = plan & 65535;
      if (!limit || now() - g.start >= limit) return g.release();
      if (plan & 65536) send(low.shift());
      g.guard = !high.length;
      g.mixed = limit === 750;
      g.compact = limit === 12;
      g.sent = now();
      stats.visible += high.length;
      stats.deferred += low.length;
      clearTimeout(g.timer);
      g.timer = setTimeout(g.release, Math.max(0, limit - (g.sent - g.start)));
      for (const entry of high) {
        g.ahead.add(entry.id);
        send(entry, true);
      }
      for (const entry of items) if (entry.item.rank === 1) send(entry);
    } catch {
      stats.fallback++;
      g.release();
    }
  }

  function headers(channel) {
    const g = queued.get(channel.channelId)?.group;
    if (!g?.ahead.has(channel.channelId) || g.mixed || g.compact) return;
    if (channel.responseStatus !== 200) return g.release();
    const length = channel.contentLength;
    const size = g.ahead.size === 1 && length > 0 && length <= 0xffffffff ? length : 0;
    const stamp = now();
    const delay = overlap(size, stamp - g.sent, stamp - g.start);
    clearTimeout(g.timer);
    g.timer = setTimeout(g.release, delay);
  }

  function finish(id, tab) {
    const entry = queued.get(id);
    if (entry) {
      const g = entry.group;
      queued.delete(id);
      send(entry);
      if (g.ahead.delete(id) && !g.ahead.size && (!g.mixed || !(work(tab) & 8))) g.release();
    }
    for (const g of groups) {
      if (g.tab !== tab) continue;
      if ((g.guard && !work(tab)) || (g.mixed && !g.ahead.size && !(work(tab) & 8))) g.release();
    }
  }

  return {admit, finish, headers, close() {
    for (const g of groups) g.release();
    ChromeUtils.unregisterWindowActor("ElanViewport");
  }};
}
