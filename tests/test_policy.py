"""Contrôle hors ligne des décisions réelles de l’extension et du vocabulaire du journal."""
from pathlib import Path
import re
import shutil
import subprocess
import unittest

from elan_dl import journal


@unittest.skipUnless(shutil.which("gjs"), "GJS est nécessaire au test JavaScript")
class PolicyTest(unittest.TestCase):
    def check(self, body):
        script = (Path(__file__).parents[1] / "firefox/policy.js").read_text()
        fixture = """
const p = ElanPolicy;
function check(a,b) {
  if (JSON.stringify(a) !== JSON.stringify(b)) throw new Error(JSON.stringify([a,b]));
}
function req(search, names = [], external = true, pathname = "/image.png") {
  const u = {search, pathname, protocol:"https:", href:"https://local.invalid" + pathname + search};
  return p.request(u,external,true,names.map(name => ({name,value:"secret-test"})));
}
"""
        result = subprocess.run(["gjs", "-c", script + fixture + body], capture_output=True, text=True)
        self.assertEqual(result.returncode, 0, result.stderr)

    def test_allowlist_and_classification(self):
        self.check("""
for (const q of ["?w=720&h=480&dpr=1.5&q=80","?fit=crop&auto=format,compress&fmt=jpg",
                 "?ver=1.2.3","?size=32","?fm=webp&width=450","?v=20261214"])
  check(p.query(q,true),null);
check(req("?w=720").extendedQuery,false);
check(req("?w=720",[],false).extendedQuery,true);
check(req("?w=720&fit=crop").extendedQuery,true);
check(p.query("?ver=1.2",false),null);
check(p.query("?w=540",false),"parametre_inconnu");
for (const q of ["?w=720&token=value","?X-Amz-Signature=secret","?sig=42","?v=9&access_token=a"])
  check(p.query(q,true),"url_sensible");
for (const q of ["?w=720&u=82","?v=abcdef","?q=20&","?w=1&w=2","?ver=1%26sig%3Da",
                 "?w=1;token=abc","?w=2+3","?fit=CROP","?%74oken=abc","?s=132","?format=html",
                 "?v=12345678901","?w=2&h=2&q=2&fmt=png&dpr=2&v=3&sz=42&fit=cover&size=22"])
  check(Boolean(p.query(q,true)),true);
""")

    def test_credentials_and_conditions(self):
        self.check("""
const blocked = req("?token=secret-test",["CoOkie","Range","Authorization","If-Range","X-Api-Key"]);
check(blocked.reasons,["autorisation","cookie","entete_session","plage_existante","condition","url_sensible"]);
check(JSON.stringify(blocked).includes("secret-test"),false);
check(req("",["Proxy-Authorization"]).reasons,["autorisation_proxy"]);
check(req("",[],false,"/photo;jsessionid=token").reasons,["chemin_sensible"]);
check(req("",["If-Match"]).reasons,["condition"]);
check(req("",["If-None-Match"]).refresh,true);
check(req("",["If-Modified-Since"]).refresh,true);
check(req("",["Accept"]).accept,"");
const accept="image/avif,image/jxl,image/webp,image/png,image/svg+xml,image/*;q=0.8,*/*;q=0.5";
for(const v of [accept,accept+",secret",accept+";auth=secret"]) {
  const result=p.request({href:"",pathname:"/",search:""},true,true,[{name:"Accept",value:v}]);
  check(result.accept,v === accept ? v : "");
}
""")

    def test_cache_sharing_and_types(self):
        self.check("""
const h={"cache-control":"public, max-age=3600",vary:"Accept-Encoding, Accept"};
check(p.cache(h),null);
check(p.varies(h),true);
check(p.cache({...h,vary:"Accept, Cookie"}),"variation");
check(p.cache({...h,"set-cookie":""}),"cookie_reponse");
check(p.cache({...h,"content-disposition":"attachment; filename=a"}),"piece_jointe");
for (const [cc,code] of [["public, private","prive"],["no-cache","no_cache"],["public, no-store","no_store"],
    ["s-maxage=100","cache_non_public"],["max-age=0","cache_non_public"],["max-age=30",null]])
  check(p.cache({"cache-control":cc}),code);
check(p.cache({"cache-control":"private"},true),"prive");
check(p.explicit({"cache-control":"max-age=60"}),false);
const cors={"access-control-allow-origin":"*"};
check(p.sharing(cors),null);
check(p.sharing({}),"partage_absent");
check(p.sharing({"access-control-allow-origin":"https://local.invalid"}),"partage_limite");
check(p.sharing({...cors,"access-control-allow-credentials":"true"}),"partage_identifiants");
check(p.sharing({...cors,"cross-origin-resource-policy":"same-site"}),"politique_origine");
""")

    def test_boundaries_and_validators(self):
        self.check("""
const h={"accept-ranges":"bytes",etag:'"file"'};
for(const [n,code] of [[NaN,"taille_inconnue"],[0,"taille_inconnue"],[524287,"trop_petite"],
                       [524288,null],[16777216,null],[16777217,"trop_grande"]])
  check(p.segmentation(n,h),code ? [code] : []);
for(const [extra,code] of [[{etag:""},"etag_absent"],[{etag:'W/"weak"'},"etag_faible"],
    [{etag:'"a b"'},"etag_invalide"],[{"content-encoding":"gzip"},"compression"],
    [{"content-range":"bytes 1-2/10"},"plage_inattendue"],[{"accept-ranges":"none"},"plages_absentes"]])
  check(p.segmentation(524288,{...h,...extra}),[code]);
check(p.segmentation(1100,{}),["trop_petite","plages_absentes","etag_absent"]);
""")

    def test_codes_recognized_by_native_host(self):
        folder = Path(__file__).parents[1] / "firefox"
        policy, bg = [(folder / name).read_text() for name in ("policy.js", "background.js")]
        decisions = set(re.findall(r'(?:return |reasons\.push\()"([a-z_]+)"', policy))
        decisions.update(re.findall(r'skip\(\w+, "([a-z_]+)"\)', bg))
        self.assertGreater(len(decisions), 35)
        self.assertFalse(decisions - journal.SKIPS.keys())
