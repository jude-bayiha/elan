"use strict";

// The scheduler reserves only extra ranges. The original response
// continues while a candidate waits for a slot.
class ImageScheduler {
  constructor({blocked, documentBusy = () => false, busyView = () => null, now = () => performance.now(),
               delay = (fn, ms) => setTimeout(fn, ms), clear = id => clearTimeout(id)}) {
    this.blocked = blocked;
    this.documentBusy = documentBusy;
    this.busyView = busyView;
    this.now = now;
    this.delay = delay;
    this.clear = clear;
    this.jobs = new Set();
    this.turn = 0;
    this.timer = null;
    this.backoff = 0;
  }

  forTab(id) {
    return [...this.jobs].filter(j => j.tabId === id);
  }

  available(id) {
    return this.jobs.size < 32 && this.forTab(id).length < 12;
  }

  add(job) {
    Object.assign(job, {slots: 0, rank: 1, readyAt: null, queued: false});
    this.jobs.add(job);
  }

  ready(job) {
    if (!this.jobs.has(job) || job.readyAt !== null) return;
    job.readyAt = this.now();
    // Batch nearby probes to compare priorities.
    this.wake();
  }

  wake(ms = 40) {
    if (this.timer !== null || !this.jobs.size) return;
    this.timer = this.delay(() => {
      this.timer = null;
      this.run();
    }, ms);
  }

  remove(job, slow = false) {
    if (!this.jobs.delete(job)) return;
    if (slow) this.backoff = this.now() + 15000;
    if (this.jobs.size) this.wake();
    else if (this.timer !== null) {
      this.clear(this.timer);
      this.timer = null;
    }
  }

  cancel(id, reason) {
    const all = id === null;
    for (const job of all ? [...this.jobs] : this.forTab(id)) job.cancel(reason);
    if (all) this.backoff = 0;
  }

  run() {
    const now = this.now();
    const waiting = [], active = [];
    let rate = 0, used = 0;
    for (const j of [...this.jobs]) {
      const age = now - j.since;
      if (j.slots) {
        used += j.slots;
        active.push(j);
      } else {
        if (j.stats.saveData) { j.cancel("economie"); continue; }
        if (this.blocked(j.key)) { j.cancel("attente"); continue; }
        if (j.readyAt !== null) {
          if (now - j.readyAt >= 2500) { j.cancel("file_expiree"); continue; }
          waiting.push(j);
        }
      }
      // Aggregate original stream throughput in bytes per millisecond.
      if (age >= 96) rate += j.position / age;
    }
    if (!waiting.length) return;
    const capacity = rate < 375 || this.backoff > now ? 1 : 2;
    const priority = j => {
      if (j.stats.hidden) return 0;
      if (j.rank === 0) return 1;
      return j.rank + 1;
    };
    // Give the main document and dependencies a head start. A slow request
    // cannot block another tab's ranges indefinitely.
    const documentBusy = this.documentBusy();
    const view = this.busyView();
    const delayFor = j => {
      const normal = j.stats.hidden ? 700 : j.rank === 0 ? 400 : 0;
      if (!view && !documentBusy && !j.stats.critical) return normal;
      const age = now - j.readyAt;
      if (!j.renderWait && normal <= age && age < 450) {
        j.renderWait = true;
        j.stats.renderWaits = (j.stats.renderWaits || 0) + 1;
        if (view && !documentBusy && !j.stats.critical) {
          j.viewWait = true;
          view.waits++;
        }
      }
      return Math.max(normal, 450);
    };
    const defer = j => {
      if (!j.queued) {
        j.stats.queued++;
        j.queued = true;
      }
    };
    const eligible = [];
    for (const j of waiting) {
      if (now - j.readyAt < delayFor(j)) defer(j);
      else eligible.push(j);
    }
    // Break priority ties by serving another tab first. Aging prevents
    // a series of small files from starving a large one.
    const order = (a, b) => {
      const occupied = j => Number(active.some(x => x.tabId === j.tabId));
      const cost = j => (j.total - j.position) / 1024 - (now - j.readyAt) * 8;
      return priority(b) - priority(a) || occupied(a) - occupied(b) ||
        a.stats.served - b.stats.served || cost(a) - cost(b);
    };
    while (eligible.length && used < capacity) {
      eligible.sort(order);
      const j = eligible[0];
      // Avoid starting offscreen work during a visible transfer.
      if (priority(j) < 2 && (active.length || waiting.some(x => priority(x) >= 2))) break;
      eligible.shift();
      const alone = this.jobs.size === 1 && !j.stats.hidden && j.rank !== 0;
      j.slots = alone && capacity === 2 && rate >= 1200 && j.total >= 6 * 1048576 ? 2 : 1;
      j.stats.served = ++this.turn;
      if (j.queued) j.stats.resumed++;
      j.priority = !j.stats.hidden && j.rank >= 2;
      if (j.priority) j.stats.prioritized++;
      j.wait = Math.round(now - j.readyAt);
      used += j.slots;
      active.push(j);
      j.start();
    }
    for (const j of eligible) defer(j);
    if (waiting.some(j => !j.slots)) this.wake(80);
  }
}
