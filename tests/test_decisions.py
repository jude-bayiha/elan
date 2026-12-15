"""Preload counts contain no file or host names."""
from pathlib import Path
import re
import shutil
import subprocess
import unittest

from elan_dl import journal

FIREFOX = Path(__file__).parents[1] / "firefox"


class VocabularyTest(unittest.TestCase):
    def test_dependency_reason_vocabulary(self):
        text = (FIREFOX / "policy.js").read_text()
        reasons = set(re.findall(r'(?:reason: |decide\(item, )"([a-z_]+)"', text))
        self.assertGreater(len(reasons), 15)
        self.assertFalse(reasons - journal.DEPENDENCY_SKIPS.keys())


@unittest.skipUnless(shutil.which("gjs"), "Les décisions de Firefox nécessitent GJS")
class ChoicesTest(unittest.TestCase):
    def check(self, test):
        src = (FIREFOX / "decisions.js").read_text()
        body = """
const c = ElanChoices, stats = {decisions:c.create()}, tab = {stats, dependencies:[]};
const items = ["script", "style", "image", "font"].map(as =>
  ({as, added:as !== "font", url:"https://secret.invalid/" + as}));
function check(ok) { if (!ok) throw new Error(JSON.stringify(stats)); }
""" + test + """
check(!JSON.stringify(stats).includes("secret"));
"""
        proc = subprocess.run(["gjs", "-c", src + body], capture_output=True, text=True)
        self.assertEqual(proc.returncode, 0, proc.stderr)

    def test_selection_and_next_visit_are_independent(self):
        self.check("""
c.proposals(stats, items, null);
c.sent(stats, [null, "deja_connue", null]);
const {js,css,polices} = stats.decisions;
check(js.proposees === 1 && js.lancees_nouvelles === 1 && !js.examinees);
check(css.proposees === 1 && css.non_lancees.deja_connue === 1 && !css.lancees_nouvelles);
check(polices.proposees === 1 && !polices.lancees_nouvelles);
for (const reason of ["masquee","chemin_change","page_parametree","expiration","economie"]) {
  const next = {decisions:c.create()};
  c.proposals(next,items,reason);
  c.sent(next,[]);
  for (const row of Object.values(next.decisions)) check(row.non_lancees[reason] === 1);
}
""")

    def test_interrupted_responses_never_promoted(self):
        self.check("""
const start=()=>({...c.begin({type:"script",method:"GET"},stats),item:items[0]});
c.finish(start(), {error:"secret"}, tab);
c.finish(start(), {fromCache:true}, tab);
c.finish(start(), {redirectUrl:"secret"}, tab);
c.finish({...start(), reason:"cookie"}, {error:"secret"}, tab);
c.finish(start(), {}, tab);
check(tab.dependencies.length === 1);
c.decide(stats,tab.dependencies[0],null);
const row = stats.decisions.js;
check(row.examinees === 5 && row.retenues === 1 && row.nouvelles === 1);
check(["reseau","cache","redirection_interne","cookie"].every(k=>row.exclusions[k] === 1));
const other = {stats:{decisions:c.create()},dependencies:[]};
c.finish(start(), {}, other);
check(!other.dependencies.length);
""")

    def test_classify_redirects_and_invalidate_chains(self):
        self.check("""
tab.redirects = new Map();
const begin = () => c.begin({type:"script",method:"GET",requestId:4,url:"https://cdn.invalid/end.js"},
                           stats,tab.redirects);
for (const extra of [{statusCode:302}, {statusCode:0}, {statusCode:302,fromCache:true}]) {
  const job=begin();
  c.finish(job,{requestId:4,redirectUrl:"secret",...extra},tab);
  const next=begin();
  check(next.reason==="redirection_refusee" && tab.redirects.size===0);
  c.finish(next,{},tab);
}
for (const [response,key] of [[{statusCode:307},"statut_3xx"],
                            [{statusCode:200,url:"different",responseHeaders:[]},"url_modifiee"]]) {
  const job = begin();
  job.source={url:"secret"};
  c.response(job,response,()=>({}));
  c.finish(job,{},tab);
  check(stats.decisions.js.exclusions[key]===1);
}
const excluded = stats.decisions.js.exclusions;
check(!tab.dependencies.length && excluded.redirection_http===1 && excluded.redirection_cache===1);
check(excluded.redirection_interne===1 && excluded.redirection_refusee===3);
""")

    def test_completion_race_never_double_counts_or_learns_unconfirmed_files(self):
        self.check("""
let timeout=null, reports=0;
const setTimeout=(fn,ms)=>{check(ms===180);timeout=fn;return 1;};
const clearTimeout=()=>{timeout=null;};
function job() {return {...c.begin({type:"script",method:"GET"},stats),item:items[0]};}
const known={...items[0],late:true};
const first=job(), second=job(), third=job(), other={...job(),item:items[1]};
stats.critical=4;
stats.logged=true;
c.settle(tab,[first,second,third,other],[known],()=>reports++);
check(!reports && timeout && tab.settling.size===3);
c.finish(first,{},tab);
c.finish(second,{error:"failed"},tab);
c.finish(other,{},tab);
check(!reports && tab.dependencies.length===1);
timeout();
c.finish(third,{},tab);
check(reports===1 && tab.dependencies.length===1 && !tab.settling && !timeout);
const exclusions=stats.decisions.js.exclusions;
check(exclusions.en_cours===2 && exclusions.reseau===1);
const last=job();
c.settle(tab,[last],[known],()=>reports++);
c.finish(last,{},tab);
check(reports===2 && !timeout && tab.dependencies.length===2);
const interrupted=job();
c.settle(tab,[interrupted],[known],()=>reports++);
tab.finishReport();
c.finish(interrupted,{},tab);
check(reports===3 && !timeout && tab.dependencies.length===2 && exclusions.en_cours===3);
""")

    def test_cross_path_predictions_conserve_outcome_positions(self):
        self.check("""
items[0].common = true;
items[1].shareable = true;
c.proposals(stats,items,null,new Set([items[0]]));
c.sent(stats,["deja_connue"]);
const {js,css,polices} = stats.decisions;
check(js.non_lancees.deja_connue===1 && css.non_lancees.page_non_confirmee===1);
check(polices.non_lancees.chemin_change===1);
""")
