"""Anonymous HTTP counters should be cheap and independent of URL shape."""
from pathlib import Path
import shutil
import subprocess
import unittest


@unittest.skipUnless(shutil.which("gjs"), "Firefox counter tests require GJS")
class TrafficTest(unittest.TestCase):
    def test_reports_do_not_overlap_or_leak(self):
        folder = Path(__file__).parents[1] / "firefox"
        js = (folder / "dispatch.js").read_text() + (folder / "traffic.js").read_text()
        run = subprocess.run(["gjs", "-c", js + """
const timers = new Set(), log = [];
const setTimeout = fn => {timers.add(fn); return fn;};
const clearTimeout = id => timers.delete(id);
function check(ok) { if (!ok) throw new Error(JSON.stringify(log)); }
const first = new ElanTraffic.Log("0123","actif",row=>log.push(row),"priorite");
for(const type of ["main_frame","stylesheet","script","image","imageset","sub_frame","private","beacon"])
  first.add(type);
const init = first.initial();
check(init.images===2 && init.donnees===1 && init.cadres===1 && init.autres===1);
check(Object.values(init).reduce((a,b)=>a+b)===7 && !timers.size);
for(let i=0;i<2000;i++) first.add("xmlhttprequest");
check(timers.size===1 && !log.length);
for(const timer of timers) timer();
check(!timers.size && log.length===1 && log[0].phase==="suite" && log[0].trafic.donnees===2000);
check(first.total.donnees===2001 && init.donnees===1);
first.add("media");
first.flush();
first.flush();
check(log.length===2 && log[1].trafic.medias===1 && !log[1].trafic.donnees);
const next = new ElanTraffic.Log("abcd","temoin",row=>log.push(row));
next.add("font");
next.flush();
check(log.length===3 && log[2].phase==="interrompue" && log[2].mode==="temoin");
first.add("script");
first.reset();
check(!timers.size && log.length===3 && !JSON.stringify(log).includes("private"));
const batch = {...ImageDispatch.counters(), rafales:1, examinees:4, prioritaires:1, differees:3, attente_max_ms:120};
first.addBatch(batch);
first.addBatch({...batch, attente_max_ms:90});
check(timers.size===1);
first.flush();
check(log.length===4 && log[3].strategie==="priorite" && log[3].ordonnancement.differees===6 &&
      log[3].ordonnancement.attente_max_ms===120 && !log[0].ordonnancement.rafales);
"""], capture_output=True, text=True)
        self.assertEqual(run.returncode, 0, run.stderr)
