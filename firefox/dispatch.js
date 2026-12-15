"use strict";

// Order Firefox's own GETs before they reach the network. A batch can
// yield to a visible image or page dependency only after Firefox asks for it.
// No request is replayed, edited or cancelled.
class ImageDispatch {
  static counters() {
    return {rafales: 0, examinees: 0, prioritaires: 0, differees: 0, avec_dependance: 0, avec_application: 0,
      expirees: 0, replis: 0, attente_max_ms: 0};
  }

  static merge(target, source) {
    for (const key of Object.keys(target)) {
      target[key] = key === "attente_max_ms" ? Math.max(target[key], source[key]) : target[key] + source[key];
    }
  }

  constructor({layout, now = () => performance.now(), delay = (f, ms) => setTimeout(f, ms),
               clear = id => clearTimeout(id)}) {
    this.layout = layout;
    this.now = now;
    this.delay = delay;
    this.clear = clear;
    this.groups = new Set();
    this.pending = new Map();
  }

  admit(tab, id, url) {
    if (!tab || this.pending.has(id) || url.length > 2048 || /^https?:\/\/[^/?#]*@/i.test(url) ||
        this.pending.size >= 192 ||
        tab.size >= 64) return;
    if (!tab.batch) {
      const batch = {tab, items: [], started: this.now(), open: true};
      this.groups.add(batch);
      tab.batch = batch;
      batch.timer = this.delay(() => this.collect(batch), 4);
    }
    const batch = tab.batch;
    batch.last = this.now();
    const item = {id, url, batch};
    tab.size++;
    batch.items.push(item);
    this.pending.set(id, item);
    return new Promise(resolve => { item.send = resolve; });
  }

  collect(batch) {
    if (!batch.open) return;
    // Browser IPC sometimes delivers the same gallery in several runs.
    // Keep small groups cheap and allow at most one frame for a burst.
    const now = this.now();
    const quiet = Math.min(batch.started + 16, batch.last + 6) - now;
    if (batch.items.length >= 3 && quiet > 0) {
      batch.timer = this.delay(() => this.collect(batch), quiet);
      return;
    }
    this.inspect(batch);
  }

  inspect(batch) {
    const {tab, items} = batch;
    tab.batch = null;
    const live = items.filter(i => i.send);
    if (live.length < 3) return this.release(batch);
    const counts = batch.counts = ImageDispatch.counters();
    counts.rafales++;
    counts.examinees += live.length;
    const fail = () => {
      if (!batch.open) return;
      counts.replis += live.length;
      this.release(batch);
    };
    batch.timer = this.delay(fail, 35);
    const urls = live.map(i => i.url);
    for (const item of live) item.url = null;
    Promise.resolve().then(() => this.layout(tab, urls)).then(reply => {
      if (!batch.open) return;
      if (reply?.page !== tab.page || reply.hidden || reply.saveData ||
          !Array.isArray(reply.ranks) || reply.ranks.length !== live.length ||
          !reply.ranks.every(rank => rank === 0 || rank === 1 || rank === 2)) return fail();
      // Unknown geometry and explicit priority must never be demoted.
      const high = live.filter((item, i) => item.send && reply.ranks[i] === 2);
      const low = live.filter((item, i) => item.send && reply.ranks[i] === 0);
      if (!low.length) return this.release(batch);
      // A strip of small icons rarely warrants a full round trip of
      // head start. Respect existing order if the visible set leads it.
      // Screen size is only a hint, and no resource size is predicted.
      const work = tab.busy?.();
      batch.compact = reply.thumbnails === true && high.length > 1 && !work;
      if (batch.compact && live.indexOf(high[high.length - 1]) < live.indexOf(low[0])) {
        return this.release(batch);
      }
      batch.guarded = !high.length && !!work;
      if (!high.length && !batch.guarded) return this.release(batch);
      // Firefox already queues images behind a blocking stylesheet.
      // Leave one in its queue to avoid synchronized waves of idle slots.
      if (batch.guarded && work === "stylesheet") {
        this.send(low.shift());
        if (!low.length) return this.release(batch);
      }
      // Firefox may keep the visible request queued behind a script.
      // Both the visible body and actual startup work need the link.
      batch.mixed = high.length > 0 && !batch.compact && !!tab.working?.();
      if (batch.guarded) counts.avec_dependance += low.length;
      if (batch.mixed) counts.avec_application += low.length;
      counts.prioritaires += high.length;
      counts.differees += low.length;
      batch.ahead = new Set(high);
      batch.sentAt = this.now();
      if (batch.compact) {
        this.clear(batch.timer);
        batch.timer = this.delay(() => this.release(batch), 12);
      } else this.deadline(batch, batch.mixed ? 750 : 220);
      for (const item of high) this.send(item, true);
      for (let i = 0; i < live.length; i++) {
        if (reply.ranks[i] !== 0) this.send(live[i]);
      }
    }).catch(fail);
  }

  deadline(batch, ms) {
    this.clear(batch.timer);
    batch.timer = this.delay(() => this.release(batch, true), Math.max(0, ms - (this.now() - batch.started)));
  }

  dependencyDone(tab) {
    if (!tab?.size) return;
    for (const batch of this.groups) {
      if (batch.tab !== tab) continue;
      if (batch.guarded && !tab.busy()) this.release(batch);
      else if (batch.mixed && !batch.ahead.size && !tab.working()) this.release(batch);
    }
  }

  send(item, track = false) {
    if (!item.send) return;
    // An empty proxy chain preserves the browser's existing decision.
    // Never return null (override), a server, credentials or a direct route.
    item.send([]);
    item.send = null;
    item.url = null;
    if (!track) this.remove(item);
  }

  remove(item) {
    if (this.pending.delete(item.id)) item.batch.tab.size--;
  }

  // Do not leave a full round trip idle at the tail. Overlap the next
  // request setup with the visible response, using only its declared
  // length and time to headers. The initial target is a shared 4 Mbit/s.
  headers(id, response) {
    const item = this.pending.get(id);
    if (!item?.batch.ahead?.has(item)) return;
    const {batch} = item;
    if (response.statusCode !== 200 || response.fromCache) return this.finish(id, true);
    if (batch.compact || batch.mixed) return;
    this.deadline(batch, 450);
    const length = Number(response.responseHeaders?.find(h => h.name.toLowerCase() === "content-length")?.value);
    if (!Number.isSafeInteger(length) || length <= 0 || batch.ahead.size !== 1) return;
    const now = this.now();
    const setup = now - batch.sentAt;
    const ms = Math.max(0, length / 500 - setup);
    if (ms >= 450 - (now - batch.started)) return;
    this.clear(batch.timer);
    batch.timer = this.delay(() => this.release(batch), ms);
  }

  finish(id, unavailable = false) {
    const item = this.pending.get(id);
    if (!item) return;
    const {batch} = item;
    if (item.send) this.send(item);
    else this.remove(item);
    if (batch.ahead?.delete(item) && !batch.ahead.size &&
        (unavailable || !batch.mixed || !batch.tab.working())) this.release(batch);
  }

  release(batch, expired = false) {
    if (!this.groups.delete(batch)) return;
    batch.open = false;
    this.clear(batch.timer);
    const {tab, ahead} = batch;
    if (tab.batch === batch) tab.batch = null;
    if (ahead) {
      const ms = Math.round(this.now() - batch.started);
      batch.counts.attente_max_ms = ms;
      if (expired) batch.counts.expirees = batch.items.filter(i => i.send).length;
      for (const item of ahead) this.remove(item);
    }
    for (const item of batch.items) this.send(item);
    if (batch.counts) {
      ImageDispatch.merge(tab.counts, batch.counts);
      tab.onBatch?.(batch.counts);
    }
  }

  releaseAll(tab = null) {
    for (const batch of this.groups) if (!tab || tab === batch.tab) this.release(batch);
  }
}
