"use strict";

// Count request starts, including cache lookups and individual redirect
// hops. Never retain request objects or try to identify a user's actions.
const ElanTraffic = (() => {
  const families = new Map([["script", "js"], ["stylesheet", "css"], ["font", "polices"],
    ["image", "images"], ["imageset", "images"], ["media", "medias"], ["sub_frame", "cadres"],
    ["xmlhttprequest", "donnees"], ["beacon", "donnees"], ["ping", "donnees"]]);
  const empty = () => ({js: 0, css: 0, polices: 0, images: 0, donnees: 0, medias: 0, cadres: 0, autres: 0});

  class Log {
    constructor(page, mode, write, strategy) {
      this.page = page;
      this.mode = mode;
      this.write = write;
      this.strategy = strategy;
      this.after = false;
      this.total = empty();
      this.reset();
    }
    reset() {
      clearTimeout(this.timer);
      this.timer = null;
      this.counts = empty();
      this.order = ImageDispatch.counters();
      this.length = 0;
    }
    add(type) {
      if (type === "main_frame") return;
      const key = families.get(type) || "autres";
      this.counts[key]++;
      this.total[key]++;
      this.length++;
      this.schedule();
    }
    addBatch(counts) {
      ImageDispatch.merge(this.order, counts);
      this.schedule();
    }
    schedule() {
      if (!this.after) return;
      // At most one timer per document. A busy app generates one small
      // batch per interval instead of a native message for each request.
      if (this.timer == null) this.timer = setTimeout(() => this.flush(), 2000);
    }
    initial() {
      const counts = this.counts;
      this.reset();
      this.after = true;
      return counts;
    }
    flush() {
      if (this.length || this.order.rafales) this.write({type: "activite", page: this.page, mode: this.mode,
        strategie: this.strategy, ordonnancement: this.order, phase: this.after ? "suite" : "interrompue",
        trafic: this.counts});
      this.reset();
    }
  }
  return {Log};
})();
