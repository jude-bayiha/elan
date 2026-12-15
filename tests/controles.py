"""Time the same visual control check against real DOM trees in Firefox."""
import json
from statistics import median
import subprocess

from .mesure_execution import BASE


def page(root):
    def probe(source):
        # Expose the private helper only inside this fixture.
        assert source.count("return {initialControl,") == 1
        return "(()=>{" + source.replace("return {initialControl,", "return {hasControl, initialControl,") + (
            "\nreturn ElanViews.hasControl;})()")

    old = subprocess.check_output(["git", "show", BASE + ":firefox/views.js"], cwd=root, text=True)
    current = (root / "firefox/views.js").read_text()
    content = (root / "firefox/page.js").read_text()
    visible = content[content.index("function inView("):content.index("const initialControl =")]
    return ("""<!doctype html><meta charset=utf-8><link rel=icon href="data:,"><main></main>
<script>""" + visible + "const before=" + probe(old) + ",after=" + probe(current) + ";" + """
const root=document.querySelector("main");
const card="<section><header><strong>Article</strong></header><p>Text <em>here</em></p>" +
           "<a href='#'>Read</a><footer><span>Footer</span></footer></section>";
const samples=[];
const ready=()=>new Promise(requestAnimationFrame);
function checkMarkup(){
  const cases=[
    ["<div role='link'>A</div>",true],["<span role='button'>A</span>",true],
    ["<span role='menuitem'>A</span>",false], ["<a>No href</a>",false],
    ["<input type=hidden>",false], ["<button disabled>X</button>",false],
    ["<fieldset disabled><input></fieldset>",false],["<div inert>"+card+"</div>",false],
    ["<section aria-hidden=true>"+card+"</section>",false],
    ["<section aria-disabled=true>"+card+"</section>",false],
    ["<section aria-busy=true>"+card+"</section>",false],
    ["<div style='opacity:0'>"+card+"</div>",false],
    ["<div hidden>"+card.repeat(39)+"</div>"+card,true],
    ["<div hidden>"+card.repeat(40)+"</div>"+card,false],
    ["<button disabled>A</button>"+"<span></span>".repeat(12)+"<textarea></textarea>",true],
    ["<button disabled>A</button>"+"<span></span>".repeat(11)+"<select></select>",true]
  ];
  for(const [markup,expected] of cases){
    root.innerHTML=markup;
    for(const fn of [before,after]){
      if(fn(root,inView)!==expected || fn(document,inView)!==expected) throw new Error(markup.slice(0,60));
    }
  }
  return cases.length;
}
async function series(name, markup, expected, iterations) {
  root.innerHTML=markup;
  await ready();
  const nodes=root.querySelectorAll("*").length;
  function time(fn, count) {
    let found=0;
    const start=performance.now();
    for(let i=0;i<count;i++) found+=fn(root,inView);
    const duration=performance.now()-start;
    if(found!==count*Number(expected)) throw new Error(name);
    return duration;
  }
  // A short check can finish below Firefox's clock resolution. Calibrate
  // both arms independently before the measured pairs.
  const counts=new Map();
  for(const fn of [before,after]) {
    time(fn,25);
    let n=iterations;
    while(n<64000 && time(fn,n)<20) n*=2;
    counts.set(fn,n);
  }
  for(let pair=1;pair<=10;pair++) {
    const row={name,nodes,pair};
    for(const fn of pair%2 ? [before,after] : [after,before]) {
      await ready();
      const count=counts.get(fn);
      row[fn===before ? "before" : "after"]={iterations:count,ms:time(fn,count)};
    }
    samples.push(row);
  }
}
async function run(){
  await series("small",card.repeat(5),true,2000);
  await series("first",card.repeat(700),true,200);
  await series("disabled","<button disabled>One</button>"+card.repeat(700),true,200);
  await series("hidden","<div hidden>"+card.repeat(40)+"</div>"+card.repeat(660),false,100);
  await series("sparse","<button hidden>First</button>"+"<span></span>".repeat(100)+card.repeat(700),true,200);
  await series("late","<span></span>".repeat(5600)+"<a href='#'>Late</a>",true,200);
  await series("empty","<div><p>Text</p><p>More</p></div>".repeat(2100),false,200);
  return {valid:true,samples,checks:checkMarkup()};
}
onload=()=>run().catch(e=>({valid:false,error:String(e)}))
                .then(r=>fetch("/result",{method:"POST",body:JSON.stringify(r)}));
</script>""").encode()


def main():
    from .firefox_demo import sample
    result = sample("controls")
    assert result["valid"], result
    groups = {}
    for row in result["samples"]:
        groups.setdefault(row["name"], []).append(row)
    stats = {}
    for name, rows in groups.items():
        assert len(rows) == 10
        times = {key: sorted(row[key]["ms"] * 1000 / row[key]["iterations"] for row in rows)
                 for key in ("before", "after")}
        stats[name] = {k: {"median_us": round(median(v), 3), "p90_us": round(v[8], 3)} for k, v in times.items()}
    assert len(stats) == 7
    print(json.dumps(dict(baseline=BASE,
                          browser=subprocess.check_output(["firefox", "--version"], text=True).strip(),
                          fixture="Same DOM in an isolated browser page, alternating execution order, "
                                  "25 warmup iterations and separate batch calibration per arm. "
                                  "Per-call timings use batch duration.",
                          markup_checks=result["checks"], statistics=stats, samples=result["samples"]), indent=2))


if __name__ == "__main__":
    main()
