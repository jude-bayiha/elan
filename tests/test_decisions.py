"""Les compteurs d'anticipation ne contiennent aucun nom de fichier ni d'hôte."""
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
check(["reseau","cache","redirection","cookie"].every(k=>row.exclusions[k] === 1));
const other = {stats:{decisions:c.create()},dependencies:[]};
c.finish(start(), {}, other);
check(!other.dependencies.length);
""")
