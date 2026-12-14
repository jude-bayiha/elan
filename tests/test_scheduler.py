"""Vérifie le vrai ordonnanceur JS avec une horloge contrôlée et le moteur de GJS."""
from pathlib import Path
import shutil
import subprocess
import unittest


@unittest.skipUnless(shutil.which("gjs"), "GJS est nécessaire aux tests JavaScript hors navigateur")
class SchedulerTest(unittest.TestCase):
    def check(self, body):
        script = (Path(__file__).parents[1] / "firefox/scheduler.js").read_text()
        fixture = """
let now = 200, blocked = false;
let slots = 0;
const history = [], tabs = new Map();
function check(value) { if (!value) throw new Error("Assertion échouée " + JSON.stringify(history)); }
const queue = new ImageScheduler({blocked: () => blocked, now: () => now, delay: () => 1, clear() {}});
function add(tabId, rank = 2, position = 100000, total = 1048576) {
  if (!tabs.has(tabId)) tabs.set(tabId, {served:0, queued:0, resumed:0, prioritized:0, critical:0});
  const job = {
    tabId, stats:tabs.get(tabId), since:0, position, total,
    start() {
      slots += this.slots;
      check(slots <= 2);
      history.push([this.tabId, this.rank, this.slots]);
    },
    cancel(reason) {
      this.reason = reason;
      slots -= this.slots;
      queue.remove(this);
    }
  };
  queue.add(job);
  job.rank = rank;
  queue.ready(job);
  return job;
}
function step(ms) { now += ms; queue.run(); }
"""
        result = subprocess.run(["gjs", "-c", script + fixture + body], text=True, capture_output=True)
        self.assertEqual(result.returncode, 0, result.stderr)

    def test_view_defers_new_ranges_only_and_counts_each_once(self):
        self.check("""
const view={waits:0};
const running=add(1);
step(50);
check(running.slots===1);
queue.busyView=()=>view;
const next=add(2);
step(60); step(160);
check(running.slots===1 && !next.slots && next.viewWait && view.waits===1);
queue.busyView=()=>null;
step(20);
check(next.slots===1 && next.stats.resumed===1 && next.stats.renderWaits===1);
running.cancel(); next.cancel();
queue.busyView=()=>view;
const slow=add(3);
step(100); step(355);
check(slow.slots===1 && slow.wait===455 && view.waits===2);
""")

    def test_document_busy_and_timeout(self):
        self.check("""
queue.documentBusy = () => true;
const job = add(1);
step(60); step(120);
check(!slots && job.renderWait && job.stats.renderWaits === 1 && job.stats.queued === 1);
step(280);
check(job.slots > 0 && job.stats.resumed === 1 && job.stats.renderWaits === 1);
job.cancel();
const next = add(2);
step(50); check(!next.slots);
queue.documentBusy = () => false;
step(5); check(next.slots > 0);
""")

    def test_visible_and_critical(self):
        self.check("""
const low = add(1,0), visible = add(1), high = add(1,3);
low.stats.critical = 2;
step(50);
check(slots === 0);
low.stats.critical = 0;
step(50);
check(history[0][1] === 3 && history[1][1] === 2 && !low.slots);
high.cancel(); step(500);
check(!low.slots);
visible.cancel(); step(10);
check(low.slots === 1 && !low.priority && low.stats.resumed === 3);
""")

    def test_tabs_rotate_and_cancel(self):
        self.check("""
const a = add(1), b = add(1), c = add(2), d = add(3);
step(45);
check(a.slots && c.slots && !b.slots && !d.slots);
queue.cancel(2, "navigation"); step(50);
check(c.reason === "navigation" && d.slots && !b.slots);
queue.cancel(null, "pause"); step(10);
check(!slots && queue.jobs.size === 0);
""")

    def test_slow_and_fast(self):
        self.check("""
const a = add(1,2,33000), b = add(1,2,33000);
step(40);
check(slots === 1 && b.queued);
b.position = 135000; step(40);
check(slots === 2 && b.stats.resumed === 1);
queue.cancel(null, "pause");
const big = add(1,2,600000,12000000);
step(40); check(big.slots === 2);
queue.remove(big, true); slots = 0;
const next = add(1,2,800000,12000000);
step(40); check(next.slots === 1);
""")

    def test_hidden_scroll_and_budget(self):
        self.check("""
const a = add(1,0), b = add(2);
b.stats.hidden = true;
step(50); check(!slots);
a.rank = 2; step(100);
check(a.slots && a.priority && !b.slots);
step(800); check(!b.slots);
step(1600); check(b.reason === "file_expiree");
const c = add(3); c.stats.saveData = true;
step(10); check(c.reason === "economie");
const d = add(4); blocked = true;
step(10); check(d.reason === "attente");
""")

    def test_bounds_and_large_file(self):
        self.check("""
const big = add(1,2,480000,15000000);
const small = add(1,2,80000);
step(40);
check(big.slots === 1 && small.slots === 1 && big.queued === false);
queue.cancel(null, "pause");
for (let i=0;i<12;i++) add(1);
check(!queue.available(1) && queue.available(2));
for (let i=0;i<20;i++) add(2+i);
check(!queue.available(100));
""")
