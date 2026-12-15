"""Check actual extension decisions and log vocabulary offline."""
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

    def test_public_vary_requires_the_same_origin_partition(self):
        self.check("""
const file = {href:"https://cdn.invalid/main.css",pathname:"/main.css",protocol:"https:",search:""};
const accept = "text/css,*/*;q=0.1";
check(p.request(file,true,false,[{name:"Accept",value:accept}]).accept,accept);
check(p.request(file,true,true,[{name:"Accept",value:accept}]).accept,"");
const headers = {"cache-control":"public","access-control-allow-origin":"*",vary:"Origin, Accept",
  "content-length":"4900","content-type":"text/css"};
const source = {url:file.href,origin:"https://cdn.invalid",external:true,accept:true};
const css = (h={},s={})=>p.dependency("style",{...source,...s},{...headers,...h});
check(css().item.total,4900);
check(css().item.added,true);
check(p.cache(headers),"variation");
check(css({}, {external:false}).reason,"variation");
check(css({}, {accept:false}).reason,"accept_incompatible");
for (const h of [{vary:"Origin,Cookie"},{"access-control-allow-origin":"https://other.invalid"},
                 {"cache-control":"max-age=60"},{"access-control-allow-credentials":"true"}]) {
  check(css(h).reason,"variation");
}
check(p.staticFile(file,"style"),true);
for (const path of ["/secret/thing.css","/dir/%2F.css","/auth=a/main.css","/main.js","/download"]) {
  check(p.staticFile({...file,pathname:path},"style"),false);
}
for (const change of [{search:"?jwt=123"},{hash:"#x"},{password:"x"},{protocol:"http:"}]) {
  check(p.staticFile({...file,...change},"style"),false);
}
""")

    def test_common_files_require_independent_evidence_and_fit_the_shared_budget(self):
        self.check("""
const files = (n=45000) => ["a.css","b.css","b.0f123456.js"].map((name,i) => ({
  total:n, url:"https://cdn.invalid/" + name, origin:"https://cdn.invalid",
  as:i===2?"script":"style", anonymous:true, explicit:true, external:true, static:true, share:true, late:true
}));
function plan(items=files()) { return p.predict(items,items,true,new Set()).files; }
const first=plan(), second=plan(), third=plan();
p.confirm(first,[],true);
p.confirm(second,first,false);
check(p.across(second).size,0);
p.confirm(second,first,true);
check(p.across(second).size,2);
p.confirm(third,second,false);
check(p.across(third).size,2);
for(const diff of [{total:55000},{module:true},{target:"/different.css"},{url:"https://cdn.invalid/new.css"}]) {
  const changed=plan().map(f=>({...f,...diff}));
  p.confirm(changed,third,true);
  check(p.across(changed).size,0);
}
const large=plan(files(71000));
p.confirm(large,plan(files(71000)),true);
check(p.across(large).size,1);
const unsafe=plan([{...files()[0],explicit:false},{...files()[0],url:"https://cdn.invalid/a.js",as:"script"}]);
p.confirm(unsafe,unsafe,true);
check(p.across(unsafe).size,0);
p.confirm(third,[],true);
check(p.across(third).size,0);
""")

    def test_anonymous_origin_without_a_script_element_never_preloads(self):
        self.check("""
const src = {as:"script", url:"https://cdn.invalid/asset.js", origin:"https://cdn.invalid",
  static:true, detached:true, share:true, explicit:true, external:true, total:20};
const run=(s={},key=true,cut=false)=>p.predict([{...src,...s}],[],key,new Set(),()=>{},cut);
check(run().files,[]);
check(run().origins,[{origin:src.origin,anonymous:true,safe:true,detached:true}]);
for (const change of [{static:false},{share:false},{external:false},{explicit:false},{detached:false}])
  check(run(change).origins,[]);
check(run({},false).origins,[]);
check(run({},true,true).origins,[]);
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

    def test_render_priority_and_font_cache(self):
        self.check("""
const make = (as, i) => ({url:"https://cdn.invalid/" + i, origin:"https://cdn.invalid",
  total:122880, as, share:true, explicit:true, external:true, late:true, anonymous:true});
const items = ["image","script","script","font","font","style"].map(make);
const plan = (items, prior = new Set(), key = true) => p.predict(items, items, key, prior);
const types = result => result.files.map(file => file.as);
const first = plan(items);
check(types(first),["style","script","image"]);
check(first.origins.length,1);
const second = plan(items, first.fonts);
check(types(second),["style","font","script"]);
check(second.stats.octets_retenus,368640);
check(JSON.stringify(second.stats).includes("cdn.invalid"),false);
check(types(plan(items,first.fonts,false)),[]);
const noFont = plan(items.filter(i => i.as !== "font"),first.fonts);
check(types(plan(items,noFont.fonts)),["style","script","image"]);
check(types(p.predict([],items,true,first.fonts)),[]);
for (const invalid of [{late:false},{anonymous:false},{share:false}]) {
  check(types(plan(items.map(i => ({...i,...invalid})),first.fonts)),[]);
}
""")

    def test_render_budget_applies_to_all_families(self):
        self.check("""
const rows = ["style","script","script","image"].map((as,i) => ({
  url:"https://public.invalid/" + i, origin:"https://public.invalid",
  as, total:[240,184,160,100][i] * 1024, share:true, explicit:true,
  anonymous:true, external:true, late:true
}));
const result = p.predict(rows,rows,true,new Set());
check(result.files.map(i=>i.as),["style","image"]);
check(result.stats,{octets_retenus:340*1024,hors_budget:2,octets_hors_budget:344*1024,supplement_768:1});
rows[3].as = "script";
const one = p.predict(rows,rows,true,new Set());
check(one.files.map(i=>i.as),["style","script"]);
check(one.stats.supplement_768,0);
""")

    def test_public_render_versions_and_font_types(self):
        self.check("""
for (const search of ["?version=2026.12.3","?v=0acf12DE","?ver=ff009a2bca90"]) {
  check(p.query(search,false),null);
  check(p.buildVersion(search),true);
  check(!!p.query(search,true),true);
}
for (const search of ["?v=0acf12DE&v=2","?version=1&token=x","?v=aaaabbbb","?ver=123456789abde",
                     "?v=1234%2Fabcd","?t=123abcde","?version=abcdef00&lang=en"])
  check(!!p.query(search,false),true);
const source={external:true,url:"https://cdn.invalid/font.woff",origin:"https://cdn.invalid"};
const headers={"content-type":"application/font-woff","cache-control":"public","access-control-allow-origin":"*",
  "content-length":"65536"};
const font=(h={},s={})=>p.dependency("font",{...source,...s},{...headers,...h});
check(font().item.added,true);
check(font({}, {url:"https://cdn.invalid/file.html"}).reason,"format");
check(font({}, {external:false}).reason,"meme_origine");
check(font({}, {refresh:true}).reason,"revalidation");
for(const [extra, code] of [[{"content-length":"0"},"taille_inconnue"],[{"content-length":"abc"},"taille_inconnue"],
  [{"cache-control":"max-age=42"},"public_absent"],[{"cache-control":"private"},"prive"],
  [{"access-control-allow-origin":""},"partage_absent"],[{"set-cookie":"x"},"cookie_reponse"],
  [{"access-control-allow-credentials":"true"},"partage_identifiants"],[{"content-range":"bytes 1-2/4"},"plage_inattendue"]])
  check(font(extra).reason,code);
""")

    def test_module_requires_public_versioned_external_script(self):
        self.check("""
const src={as:"script",url:"https://static.invalid/app.abc01234.mjs",external:true,explicit:true,
  anonymous:true,share:true,late:true,total:12000,module:true};
function selected(extra) {
  const s={...src,...extra};
  return p.predict([s],[s],true,new Set()).files;
}
check(selected({}).map(s=>s.module),[true]);
check(selected({url:"https://static.invalid/app.js?v=0a4c17bf"}).length,1);
for (const value of [{external:false},{explicit:false},{anonymous:false},{late:false},{share:false},
        {url:"https://static.invalid/app.js"},{url:"https://static.invalid/app.js?token=abc01234"},
        {reason:"module_imports"},{total:400000}]) check(selected(value),[]);
""")

    def test_missing_length_and_preconnect_only(self):
        self.check("""
const src={url:"https://cdn.invalid/index.js",external:true,origin:"https://cdn.invalid"};
const h={"content-type":"text/javascript","cache-control":"public","access-control-allow-origin":"*"};
const item=p.dependency("script",src,h).item;
check(item.measured,true);
const node={url:src.url,as:"script",anonymous:true,late:true,encoded:100};
function plan(items,nodes,outcomes) {
  const reasons=[];
  const result=p.predict(items,nodes,true,new Set(),(item,why)=>reasons.push(why));
  check(reasons,outcomes);
  return result;
}
check(plan([item],[node],[null]).stats.octets_retenus,100);
check(plan([item],[{...node,encoded:0}],["taille_inconnue"]).files.length,0);
check(plan([item],[{...node,encoded:410000}],["budget"]).stats.supplement_768,1);
check(plan([item],[{...node,anonymous:false}],["anonyme_absent"]).origins.length,1);
check(plan([item],[{...node,reason:"nonce"}],["nonce"]).origins.length,0);
check(plan([item],[],["sans_element"]).files.length,0);
check(plan([item,item],[node],["doublon","doublon"]).files.length,0);
check(plan([item],[node,node],["doublon"]).files.length,0);
const blocked=p.dependency("script",src,{...h,"content-length":"100","access-control-allow-origin":""}).item;
const early=plan([blocked],[node],["partage_absent"]);
check(early.origins.length,1);
check(early.files.length,0);
""")
