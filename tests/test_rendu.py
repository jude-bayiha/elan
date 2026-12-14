"""Mesures de rendu Firefox, sans site ni profil utilisateur."""
from pathlib import Path
import shutil
import subprocess
import unittest


@unittest.skipUnless(shutil.which("gjs"), "GJS est nécessaire pour les mesures JS")
class RenderTest(unittest.TestCase):
    def check(self, test):
        script = (Path(__file__).parents[1] / "firefox/rendu.js").read_text()
        fixture = """
function assert(value) { if (!value) throw new Error("Mesure incorrecte"); }
const item = (name, initiatorType, startTime, responseEnd, transferSize = 0) =>
   ({name, initiatorType, startTime, responseEnd, transferSize});
const hints = new Map([["theme","style"],["bundle","script"],["webfont","font"]]);
"""
        run = subprocess.run(["gjs", "-c", script + fixture + test], capture_output=True, text=True)
        self.assertEqual(run.returncode, 0, run.stderr)

    def test_overlap_and_redaction(self):
        self.check("""
const data = [item("a.js?token=secret","script",30,95,430), item("bundle","link",15,55),
              item("b","script",125,180,2), item("c","script",210,230)];
const result = ElanRender.measure(data, {responseStart:10,responseEnd:50,transferSize:238,
  domInteractive:200,domContentLoadedEventEnd:400},150,220,false,hints,new Map([["bundle","script"]]));
const g = result.familles.js;
assert(g.nombre === 4 && g.avant === 3 && g.actif_ms === 105 && g.fin_ms === 230);
assert(g.inconnues === 2 && g.octets === 432 && g.anticipes === 1);
assert(result.html_ms === 40 && result.html_octets === 238 && result.interactif_ms === 200);
assert(result.dom_ms === 400 && result.lcp_ms === 220);
assert(!JSON.stringify(result).match(/token|secret|bundle/));
""")

    def test_missing_timing_and_classification(self):
        self.check("""
for (const [name, initiator, family] of [
 ["theme","link","css"],["theme","fetch","donnees"],["webfont","link","polices"],
 ["photo.webp?x=.woff","css","images"],["font.WOFF2?v=2","css","polices"],
 ["bundle","link","js"],["thing","img","images"],["other","css","autres"],
 ["query.js","xmlhttprequest","donnees"],["theme.css","link","css"]]) {
  assert(ElanRender.classify(item(name,initiator),hints) === family);
}
const data = [item("thing","script",0,120)];
const r = ElanRender.measure(data, undefined,0,0,true,hints,new Map());
assert(!r.familles.js.avant && !r.familles.js.actif_ms && !r.lcp_ms && r.tronque === 1);
""")
