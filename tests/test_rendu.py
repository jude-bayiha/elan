"""Measure Firefox rendering without a live website or user profile."""
from pathlib import Path
import shutil
import subprocess
import unittest


@unittest.skipUnless(shutil.which("gjs"), "GJS est nécessaire pour les mesures JS")
class RenderTest(unittest.TestCase):
    def test_navigation_breakdown_does_not_charge_tls_twice(self):
        self.check("""
const nav={requestStart:145,responseStart:345,redirectStart:0,redirectEnd:60,redirectCount:1,
           domainLookupStart:62,domainLookupEnd:75,connectStart:75,secureConnectionStart:92,connectEnd:126};
const data=ElanRender.navigation(nav);
const n=data.navigation;
assert(n.mesuree && n.avant_requete_ms===145 && n.redirections_ms===60 && n.tls_ms===34);
assert(n.autre_ms===21 && n.redirections===1 && data.connect===51 && data.wait===200);
assert(data.ttfb===data.wait+n.avant_requete_ms);
const reused=ElanRender.navigation({...nav,secureConnectionStart:0,connectEnd:75});
assert(reused.navigation.tls_ms===0 && reused.connect===0);
for(const invalid of [undefined,{...nav,requestStart:0},{...nav,responseStart:12}]) {
  const result=ElanRender.navigation(invalid);
  assert(Object.values(result.navigation).every(n=>n===0) && !result.wait);
}
""")

    def check(self, test):
        script = (Path(__file__).parents[1] / "firefox/rendu.js").read_text()
        script += (Path(__file__).parents[1] / "firefox/views.js").read_text()
        fixture = """
function assert(value) { if (!value) throw new Error("Mesure incorrecte"); }
const item = (name, initiatorType, startTime, responseEnd, transferSize = 0) =>
   ({name, initiatorType, startTime, responseEnd, transferSize});
const hints = new Map([["theme","style"],["bundle","script"],["webfont","font"]]);
"""
        run = subprocess.run(["gjs", "-c", script + fixture + test], capture_output=True, text=True)
        self.assertEqual(run.returncode, 0, run.stderr)

    def test_internal_view_counts_only_its_own_requests(self):
        self.check("""
const rows=[item("before", "script", 20, 140), item("route.mjs?secret", "script", 105, 145, 15),
  item("bundle","script",120,170,80), item("plain.js","script",200,220),
  item("data.js", "fetch", 140, 180, 12), item("api", "xmlhttprequest", 160, 240),
  item("after","script",300,620)];
const view=ElanViews.summary(rows,new Set(["bundle"]),100,550,119,320,340,true,"stable");
assert(view.modules === 2 && view.js === 3 && view.donnees === 2 && view.ressources === 5);
assert(view.actif_js_ms === 85 && view.actif_donnees_ms === 100 && view.octets_visibles === 107);
assert(view.premier_ms === 19 && view.controle_ms === 220 && view.stable_ms === 240 && view.duree_ms === 450);
assert(!JSON.stringify(view).includes("secret") && view.tronque === 1);
const cut=ElanViews.summary([],new Set(),10,9000,0,0,0,false,"expiration");
assert(cut.duree_ms === 8000 && cut.stable_ms === 0);
""")

    def test_control_probe_stops_at_the_first_match_and_keeps_the_forty_item_cap(self):
        self.check("""
const performance={now:()=>21}, requestAnimationFrame=()=>1, cancelAnimationFrame=()=>{};
const addEventListener=()=>{};
let controls=[], first=0, all=0, nodes=[];
const NodeFilter={SHOW_ELEMENT:1};
const document={hidden:false,readyState:"complete",
  querySelector(){first++;return controls[0]||null;},
  createTreeWalker(root,what){
    assert(root===document && what===NodeFilter.SHOW_ELEMENT);
    let i;
    return {set currentNode(node){i=nodes.indexOf(node);assert(i>=0);},
            nextNode:()=>nodes[++i]||null};
  },
  querySelectorAll(){all++;return controls;}};
function itemWith(state) {
  return {matches:sel=>sel===":disabled" ? state==="disabled" : state!=="text",
          closest:()=>state==="hidden", visible:state==="visible"};
}
function check(items, probes, expected){
  nodes=items;controls=items.filter(el=>el.matches("control"));first=all=0;
  const visited=new Set();
  const finish=ElanViews.initialControl(el=>{
    assert(!visited.has(el));visited.add(el);return el.visible;
  });
  assert(finish()===expected && first===1 && all===probes);
}
const yes=itemWith("visible"), off=itemWith("outside"), hidden=itemWith("hidden");
check([],0,0);
check([yes,hidden],0,21);
check([off,itemWith("disabled"),hidden,yes],0,21);
check([...Array(39).fill(hidden),yes],0,21);
check([...Array(40).fill(hidden),yes],0,0);
const gap=Array(12).fill(itemWith("text"));
check([off,...gap.slice(1),yes],0,21);
check([off,...gap,yes],1,21);
check([hidden,off,...gap,...Array(37).fill(hidden),yes],1,21);
check([hidden,off,...gap,...Array(38).fill(hidden),yes],1,0);
""")

    def test_anchor_is_not_a_route(self):
        self.check("""
const key=(hash,search="")=>ElanViews.locationKey({pathname:"/a",search,hash});
assert(key("") === key("#lecture") && key("#/articles") !== key("#/details"));
assert(key("#!/one") !== key("#!/two") && key("","?p=1") !== key("","?p=2"));
""")

    def test_burst_limits_and_pending_mutations_are_counted_separately(self):
        self.check("""
let now=1000, onResource, onMutation, onMessage, frame, measured;
const listeners={}, document={hidden:false, addEventListener(){}, querySelectorAll(){return [];}};
const location={pathname:"/", search:"", hash:""};
const addEventListener=(type,fn)=>{listeners[type]=fn;};
const performance={now:()=>now,timeOrigin:0};
const setTimeout=()=>1, clearTimeout=()=>{}, cancelAnimationFrame=()=>{};
const requestAnimationFrame=fn=>{frame=fn;return 1;};
const AbortController=class {abort(){}};
const Node={ELEMENT_NODE:1,COMMENT_NODE:8};
const MutationObserver=class {
  constructor(fn){onMutation=fn;} observe(){} takeRecords(){return [];} disconnect(){}
};
globalThis.PerformanceObserver=class {
  constructor(fn){onResource=fn;} observe(){} takeRecords(){return [];} disconnect(){}
};
globalThis.PerformanceObserver.supportedEntryTypes=["resource"];
const browser={runtime:{id:"test", onMessage:{addListener(fn){onMessage=fn;}, removeListener(){}},
  sendMessage(m){if(m.op==="view-end") measured=m.measurement;return Promise.resolve(true);}}};
function measure(nodes,requests,drain) {
  ElanViews.watch("doc",()=>true,[item("secret","fetch",now-310,now-10)]);
  location.pathname+="a";
  listeners.popstate();
  now+=20;
  onMutation([{addedNodes:Array.from({length:nodes},()=>({nodeType:1,closest:()=>null,
    isConnected:true,querySelector:()=>null}))}]);
  if(drain) while(frame) {const next=frame;frame=null;next();}
  onResource({getEntries:()=>Array(requests).fill(item("secret","fetch",now-5,now,12))});
  now+=20;
  onMessage({op:"view-stop",page:"doc"},{id:"test"});
  assert(measured.donnees_recentes===1 && !JSON.stringify(measured).includes("secret"));
  assert(measured.ressources===Math.min(512,requests));
  return measured;
}
const full=measure(512,512,true);
assert(!full.tronque && full.premier_ms===20);
const network=measure(1,513,true);
assert(network.tronque && network.tronque_reseau && !network.tronque_dom);
const dom=measure(513,1,true);
assert(dom.tronque && dom.tronque_dom && !dom.tronque_reseau);
const pending=measure(12,1,false);
assert(pending.tronque && pending.tronque_dom && !pending.tronque_reseau);
""")

    def test_data_that_crosses_a_route_change_has_its_own_window(self):
        self.check("""
const rows = [item("early","fetch",200,1130), item("overlap","fetch",600,1080,100),
              item("second","xmlhttprequest",750,1050,200), item("previous","fetch",960,995),
              item("future","fetch",800,1700), item("same","fetch",1050,1100,10)];
const result=ElanViews.summary(rows,new Set(),1000,1400,1010,1050,1100,false,"stable",true);
assert(result.ressources===1 && result.donnees===1 && result.octets_visibles===10);
assert(result.donnees_chevauchees===2 && result.chevauchement_ms===80 && result.actif_donnees_ms===50);
assert(result.tronque===1 && result.tronque_dom===1 && result.tronque_reseau===0);
""")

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
