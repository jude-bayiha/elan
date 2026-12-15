"""Deterministic tests for the opt-in pre-network scheduler in GJS."""
from pathlib import Path
import shutil
import subprocess
import unittest


@unittest.skipUnless(shutil.which("gjs"), "Image dispatch tests require GJS")
class DispatchTest(unittest.TestCase):
    def check(self, body):
        source = (Path(__file__).parents[1] / "firefox/dispatch.js").read_text()
        fixture = """
const loop = imports.mainloop;
const timers = new Map(), sent = [], promises = [];
let now = 0, layout, n = 0;
function check(value) {
  if (!value) throw new Error(JSON.stringify({now,sent,timers:timers.size}) + "\\n" + new Error().stack);
}
const queue = new ImageDispatch({
  now: () => now, layout: (tab, urls) => layout(tab, urls),
  delay: (fn, ms) => { timers.set(++n, {fn, at:now+ms}); return n; },
  clear: id => timers.delete(id)
});
function tab(page) {
  return {page, size:0, counts: ImageDispatch.counters()};
}
function start(t, ids, ranks) {
  layout = () => ({page:t.page, ranks});
  for (const id of ids) {
    const promise = queue.admit(t,id,"https://example.test/p"+id);
    check(promise);
    promises.push(promise.then(result => {
      check(Array.isArray(result) && !result.length);
      sent.push(id);
    }));
  }
}
async function step(ms) {
  const end = now + ms;
  while (timers.size) {
    const [id, {fn, at}] = [...timers].sort((a,b)=>a[1].at-b[1].at)[0];
    if (at > end) break;
    now = at;
    timers.delete(id);
    fn();
    for (let i=0;i<6;i++) await Promise.resolve();
  }
  now=end;
  for (let i=0;i<6;i++) await Promise.resolve();
}
const a=tab("a"), b=tab("b");
let ok=false;
(async()=>{
""" + body + """
  check(!a.size && !b.size && !timers.size && !queue.pending.size && !queue.groups.size);
  await Promise.all(promises);
  check(sent.length===promises.length);
  ok=true;
})().catch(e=>printerr(e+" "+e.stack)).finally(()=>loop.quit("dispatch"));
loop.run("dispatch");
if(!ok) throw new Error("Dispatch check failed");
"""
        test = subprocess.run(["gjs", "-c", source + fixture], capture_output=True, timeout=8, text=True)
        self.assertEqual(test.returncode, 0, test.stderr)

    def test_orders_only_confirmed_competitors_and_keeps_routes(self):
        self.check("""
start(a, [1,2,3,4,5], [0,1,0,2,2]);
await step(20);
check(sent.join()==="4,5,2" && a.size===4);
queue.finish(4); await step(20);
check(sent.length===3);
queue.finish(5); await step(0);
check(sent.join()==="4,5,2,1,3" && a.counts.prioritaires===2 && a.counts.differees===2);
check(a.counts.attente_max_ms===40 && !a.counts.expirees);
""")

    def test_early_release_overlaps_connection_setup(self):
        self.check("""
start(a,[1,2,3],[0,2,0]);
await step(66);
queue.headers(2,{statusCode:200, responseHeaders:[{name:"Content-Length",value:"60000"}]});
await step(59);
check(sent.join()==="2");
await step(1);
check(sent.join()==="2,1,3" && a.counts.attente_max_ms===126 && !a.counts.expirees);
""")

    def test_deadlines_even_if_no_completion_event_arrives(self):
        self.check("""
start(a,[1,2,3],[0,2,0]);
await step(219);
check(sent.join()==="2");
await step(1);
check(a.counts.expirees===2 && sent.length===3);
start(a,[4,5,6],[0,0,2]); await step(80);
queue.headers(6,{statusCode:200});
await step(369);
check(sent.join()==="2,1,3,6");
await step(1);
check(a.counts.expirees===4 && a.counts.attente_max_ms===450);
""")

    def test_stale_missing_hidden_and_failed_layout(self):
        self.check("""
for(const response of [null, {page:"b",ranks:[0,2,0]}, {page:"a",hidden:true,ranks:[0,2,0]},
    {page:"a",saveData:true,ranks:[0,2,0]}, {page:"a",ranks:[0,2,5]}, {page:"a",ranks:[0]}, "error"]) {
  start(a,[1,2,3]);
  layout = () => { if(response==="error") throw new Error("closed"); return response; };
  await step(20);
  check(!queue.pending.size);
}
let resolve;
start(a,[1,2,3]); layout=()=>new Promise(r=>resolve=r);
await step(42);
resolve({page:"a",ranks:[0,2,0]}); await step(1);
check(a.counts.replis===24 && !a.counts.differees && !a.counts.prioritaires);
""")

    def test_pause_navigation_scroll_and_two_tabs(self):
        self.check("""
start(a,[1,2,3],[2,0,0]); await step(10);
start(b,[4,5,6],[0,2,0]); await step(10);
check(sent.join()==="1,5");
queue.releaseAll(a); await step(0);
check(sent.join()==="1,5,2,3" && b.size===3);
queue.finish(6); queue.finish(5); await step(0);
check(sent.join()==="1,5,2,3,6,4");
start(a,[7]); start(b,[8,9]); queue.releaseAll(); await step(0);
check(sent.length===9);
""")

    def test_sparse_results_and_single_priority_do_not_wait(self):
        self.check("""
start(a,[1]); await step(4);
check(sent.length===1 && !a.counts.rafales);
start(a,[2,3,4],[0,0,1]); await step(10);
start(a,[5,6,7],[2,1,2]); await step(10);
check(!a.counts.differees && sent.join()==="1,2,3,4,5,6,7");
""")

    def test_burst_split_across_browser_messages(self):
        self.check("""
start(a,[1,2,3],[0,0,0]); await step(3);
start(a,[4,5],[0,0,0,0,2]); await step(5);
check(!sent.length);
await step(2);
check(sent.join()==="5");
queue.headers(5,{statusCode:302}); await step(0);
check(sent.length===5 && a.counts.rafales===1);
""")

    def test_many_small_visible_images_keep_native_order_or_take_a_short_lead(self):
        self.check("""
start(a,[1,2,3,4]);
layout = () => ({page:"a", thumbnails:true, ranks:[2,2,0,0]});
await step(7);
check(sent.join()==="1,2,3,4" && !a.counts.differees);
start(a,[5,6,7,8]);
layout = () => ({page:"a", thumbnails:true, ranks:[0,2,0,2]});
await step(7);
check(sent.join()==="1,2,3,4,6,8");
queue.headers(8,{statusCode:200});
await step(11);
check(sent.join()==="1,2,3,4,6,8,5,7");
check(a.counts.attente_max_ms===18 && a.counts.differees===2 && !a.counts.expirees);
a.busy = () => true;
start(a,[9,10,11]);
layout = () => ({page:"a", thumbnails:true, ranks:[2,2,0]});
await step(25);
check(!sent.includes(11)); queue.finish(9); queue.finish(10); await step(0);
""")

    def test_global_and_per_document_limits(self):
        self.check("""
check(!queue.admit(a,0,"https://user:secret@invalid.test/x"));
check(!queue.admit(a,0,"x".repeat(2049)));
let id=0;
for(const t of [a,b,tab("c")]) {
  start(t, Array.from({length:64},()=>++id),[]);
  check(!queue.admit(t, ++id,"https://example.test/"));
}
check(!queue.admit(tab("d"), ++id, "https://example.test/"));
check(queue.pending.size===192);
queue.releaseAll(); await step(0);
""")

    def test_mixed_burst_waits_for_visible_and_application_work_in_either_order(self):
        self.check("""
let working = true;
a.working = () => working;
a.busy = () => false;
start(a,[1,2,3],[0,2,0]);
await step(200);
queue.headers(2,{statusCode:200, responseHeaders:[{name:"Content-Length",value:"50"}]});
queue.finish(2); await step(80);
check(sent.join()==="2" && a.size===2);
working = false;
queue.dependencyDone(a); await step(0);
check(sent.join()==="2,1,3" && a.counts.attente_max_ms===280 && a.counts.avec_application===2);
working = true;
start(a,[4,5,6],[2,0,0]); await step(225);
working = false;
queue.dependencyDone(a); await step(25);
check(sent.join()==="2,1,3,4");
queue.finish(4); await step(0);
check(sent.join()==="2,1,3,4,5,6" && a.counts.differees===4 && !a.counts.expirees);
""")

    def test_unavailable_visible_responses_release_a_mixed_group(self):
        self.check("""
a.working = () => true;
for (const response of [{statusCode:304}, {statusCode:200,fromCache:true}, {statusCode:302}, null]) {
  const base=sent.length;
  start(a, [1,2,3], [0,0,2]); await step(9);
  if (response) queue.headers(3,response);
  else queue.finish(3,true);
  await step(0);
  check(sent.slice(base).join()==="3,1,2" && !a.size);
}
check(a.counts.expirees===0 && a.counts.attente_max_ms===9);
""")

    def test_stalled_mixed_burst_has_one_deadline_and_allows_early_release(self):
        self.check("""
a.working = () => true;
start(a,[1,2,3],[2,0,0]); await step(440);
queue.headers(1,{statusCode:200});
await step(309); check(sent.join()==="1");
await step(1);
check(sent.join()==="1,2,3" && a.counts.expirees===2 && a.counts.attente_max_ms===750);
start(a,[4,5,6],[0,2,0]); await step(300);
queue.finish(5); await step(20); check(sent.join()==="1,2,3,5");
queue.releaseAll(a); await step(0);
check(sent.join()==="1,2,3,5,4,6" && a.counts.expirees===2);
""")

    def test_stylesheet_keeps_one_native_start_and_counts_only_held_images(self):
        self.check("""
let work = "stylesheet";
a.busy = () => work;
start(a,[1,2,3,4],[0,0,0,0]); await step(12);
check(sent.join()==="1" && a.size===3);
queue.dependencyDone(a); await step(20);
check(sent.join()==="1");
work = null;
queue.dependencyDone(a); await step(0);
check(sent.join()==="1,2,3,4" && a.counts.differees===3 && a.counts.avec_dependance===3);
work = "stylesheet";
start(a,[5,6,7],[1,0,1]); await step(12);
check(sent.length===7 && a.counts.differees===3);
""")

    def test_only_real_dependencies_can_defer_offscreen_only_batch(self):
        self.check("""
let busy=true;
a.busy=()=>busy;
start(a,[1,2,3],[0,1,0]); await step(20);
queue.dependencyDone(a);
check(sent.join()==="2");
busy=false;
queue.dependencyDone(a); await step(0);
check(sent.join()==="2,1,3" && a.counts.attente_max_ms===20);
check(a.counts.avec_dependance===2 && !a.counts.prioritaires);
""")
