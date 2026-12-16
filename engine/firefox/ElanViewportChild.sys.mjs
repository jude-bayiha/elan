// The parent sends only this document's image candidates. DOM nodes stay here.
export class ElanViewportChild extends JSWindowActorChild {
  receiveMessage({name, data}) {
    if (name !== "Elan:Layout" || !Array.isArray(data) || data.length > 64) return null;
    const win = this.contentWindow;
    const doc = this.document;
    if (!["https:", "http:"].includes(doc.location.protocol) || doc.hidden || win.navigator.connection?.saveData || doc.images.length > 320) return null;
    const wanted = new Map(data.map(url => [url, []]));
    for (const img of doc.images) {
      if (!img.currentSrc && (img.srcset || img.closest("picture"))) continue;
      const boxes = wanted.get((img.currentSrc || img.src).split("#")[0]);
      if (!boxes) continue;
      const {left, top, width, height} = img.getBoundingClientRect();
      boxes.push([left, top, width, height, img.fetchPriority === "high"]);
    }
    // A scroll invalidates a scheduling decision even before the deadline.
    const stop = new AbortController();
    const release = () => {
      stop.abort();
      this.sendAsyncMessage("Elan:Invalidate");
    };
    for (const event of ["scroll", "resize", "pagehide", "visibilitychange"]) {
      win.addEventListener(event, release, {capture: true, passive: true, signal: stop.signal});
    }
    win.setTimeout(() => stop.abort(), 850);
    return {width: win.innerWidth, height: win.innerHeight, boxes: data.map(url => wanted.get(url))};
  }
}
