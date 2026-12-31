"""One questionnaire and the whole library on a page: what is ready, who has to answer what, and where every answer came from. No outside requests."""
import json, os


def write(A, b, J, out):
    lib = [{"id": x["id"], "q": x["q"], "a": x["a"], "pick": x.get("pick", ""), "src": x["source"], "on": x["on"], "by": x.get("by", ""), "due": b.due(x), "old": b.stale(x)} for x in b.live()]
    qs, src = [], {}
    if J:
        for q in J["questions"]:
            qs.append({k: q[k] for k in ("n", "id", "section", "q", "state", "answer", "pick", "from", "flags", "far", "who", "why", "by", "had") if q.get(k)})
            if A.extra(q):
                qs[-1]["extra"] = A.extra(q)
            for i in q.get("from", []):
                try:
                    t, where, old, x = b.source(i)
                    src[i] = {"where": where, "old": old, "text": x["a"] if x else t, "by": (x or {}).get("by", "")}
                except A.Bad:
                    src[i] = {"where": "retired since", "old": True, "text": "", "by": ""}
    clash = b.clashes()
    data = {"name": b.cfg["name"], "today": str(A.today()), "job": J and {"customer": J["customer"], "due": J.get("due"), "sent": J.get("sent")}, "qs": qs, "src": src, "lib": lib,
            "uneven": A.uneven(J, b) if J else [], "clash": [[x["id"], y["id"], w] for x, y, w in clash], "said": {y["id"]: [y["q"], y["a"]] for p in clash for y in p[:2] if y.get("doc")},
            "docs": [{"title": d["title"], "on": d["on"], "due": b.due(d), "old": b.stale(d)} for d in b.docs.values()]}
    here = os.path.dirname(os.path.abspath(__file__))
    with open(os.path.join(here, "look.css"), encoding="utf-8") as f:
        css = f.read()
    j = json.dumps(data, ensure_ascii=False).replace("<", "\\u003c").replace("\u2028", "\\u2028").replace("\u2029", "\\u2029")
    title = (J["customer"] if J else b.cfg["name"] + " answers").replace("&", "&amp;").replace("<", "&lt;")
    h = HTML.replace("%TITLE%", title).replace("%CSS%", css + CSS).replace("%JS%", JS.replace("%DATA%", j))
    A.put(out, h)


HTML = """<!DOCTYPE html>
<html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>%TITLE%</title><style>%CSS%</style></head>
<body><header class="band"><h1 id="head"></h1><p class="by" id="sub"></p></header><nav id="nav" aria-label="Pages"></nav><main id="main"></main><script>%JS%</script></body></html>
"""

CSS = """
.band .by{margin:10px 0 0;font-size:17px}
nav{display:flex;gap:4px;padding:0 max(16px,(100% - 1200px)/2);border-bottom:1px solid var(--line);overflow-x:auto;position:sticky;top:0;background:var(--bg);z-index:2}
nav a{padding:14px 13px;color:var(--dim);text-decoration:none;font-weight:550;border-bottom:2px solid transparent;white-space:nowrap}nav a[aria-current]{color:var(--ink);border-color:var(--ink)}
main{max-width:1232px;margin:0 auto;padding:30px 16px 90px}main h2{margin:40px 0 6px}main h2:first-child{margin-top:0}
.bar{display:flex;height:10px;border-radius:5px;overflow:hidden;background:var(--line);margin:4px 0 12px;gap:2px}.bar i{display:block}.approved{background:var(--good)}.draft{background:color-mix(in srgb,var(--good) 45%,var(--bg))}.check{background:var(--ember)}.ask{background:var(--s1)}.open,.theirs,.skip{background:var(--edge)}
.key{display:flex;flex-wrap:wrap;gap:6px 22px;margin:0 0 34px;padding:0;list-style:none;color:var(--dim)}.key i{display:inline-block;width:10px;height:10px;border-radius:3px;margin-right:7px}.key b{color:var(--ink);font-weight:600}
.qa{display:grid;grid-template-columns:58px minmax(0,1fr) minmax(0,1.45fr);gap:4px 26px;padding:17px 0;border-bottom:1px solid var(--line);align-items:start}.qa p{margin:0}.qa .no{color:var(--dim);font-variant-numeric:tabular-nums}.qa .an{white-space:pre-line}
.pick{display:inline-block;font-weight:600;border:1px solid var(--edge);border-radius:4px;padding:0 7px;margin-right:9px}.dim{color:var(--dim)}
details{margin-top:7px}summary{cursor:pointer;color:var(--dim);font-size:15px}details p{padding:8px 0 0 14px;color:var(--dim);max-width:72ch;white-space:pre-line}
.qa .need,.qa .who{display:block;margin-top:7px}.empty{color:var(--dim);max-width:60ch}
.find{width:100%;max-width:520px;padding:11px 13px;border:1px solid var(--edge);border-radius:var(--r);background:var(--raise);margin:0 0 8px}
@media(max-width:760px){.qa{grid-template-columns:1fr}.band{padding-right:116px}}
"""

JS = r"""
const D=%DATA%,$=i=>document.getElementById(i),E=s=>String(s??'').replace(/[&<>"']/g,c=>'&#'+c.charCodeAt()+';');
const day=s=>s?new Date(s+'T12:00').toLocaleDateString(undefined,{month:'short',day:'numeric',year:'numeric'}):'',N=(n,w)=>n+' '+w+(n==1?'':'s');
const S={approved:'Approved',draft:'Drafted',check:'To look at',ask:'Waiting for someone',open:'Still to do',theirs:'Filled in by them',skip:'Skipped'},by=Object.fromEntries(D.lib.map(x=>[x.id,x]));
const of=k=>D.qs.filter(q=>k.includes(q.state)),fill=s=>E(s).replace(/\{customer\}/g,D.job?E(D.job.customer):'the customer');
const M=h=>h.replace(/^([ \t]*)- +(?=\S)/gm,(m,s)=>'\u2003'.repeat(s.length>>1)+'• ').replace(/\[([^[\]\n]+)\]\(((?:https?:\/\/|mailto:)[^\s()<>"]+)\)/gi,(m,t,u)=>`<a href="${u}" target="_blank" rel="noopener noreferrer">${t}</a>`).replace(/(^|[^\p{L}\p{N}_*])\*\*([^\s*](?:.*?[^\s*])??)\*\*(?![\p{L}\p{N}_*])/gmu,'$1<b>$2</b>');
const from=q=>(q.from||[]).map(i=>{const s=D.src[i];return`<details><summary>Source: ${E(s.where)}${s.by?', checked by '+E(s.by):''}${s.old?', out of date':''}</summary><p>${M(fill(s.text))}</p></details>`}).join('');
const row=q=>`<div class="qa"><p class="no">${E(q.id||q.n)}</p><p>${E(q.q)}</p><div>${q.state=='ask'?`<p>${E(q.why||'Nobody has answered this yet')}</p><span class="who dim">Waiting for ${E(q.who)}</span>`:q.state=='open'?'<p class="dim">Still to do</p>':q.state=='theirs'?`<p class="dim">Already in their file: ${E(q.had)}</p>`:q.state=='skip'?`<p class="dim">Skipped. ${E(q.why)}</p>`:`<p class="an">${q.pick?`<span class="pick">${E(q.pick)}</span>`:''}${M(E(q.answer))}</p>${(q.extra||[]).map(x=>`<span class="who">Column ${E(x)}</span>`).join('')}${(q.flags||[]).map(f=>`<span class="${q.state=='check'?'need':'dim'}">${E(f)}</span>`).join('')}${q.far&&q.state!='approved'?`<span class="dim">Matched by meaning: ${E(q.far)}</span>`:''}${from(q)}${q.by?`<span class="who dim">Approved by ${E(q.by)}</span>`:''}`}</div></div>`;
const list=L=>{let h='',s=null;L.forEach(q=>{if((q.section||'')!=s){s=q.section||'';h+=s?`<h2>${E(s)}</h2>`:''}h+=row(q)});return h};
const P={
now(){const c=of(['check']),w={};of(['ask']).forEach(q=>(w[q.who]=w[q.who]||[]).push(q));const n=Object.keys(S).filter(k=>of([k]).length);
 return`<div class="bar" role="img" aria-label="${n.map(k=>of([k]).length+' '+S[k]).join(', ')}">${n.map(k=>`<i class="${k}" style="flex:${of([k]).length}"></i>`).join('')}</div><ul class="key">${n.map(k=>`<li><i class="${k}"></i><b>${of([k]).length}</b> ${S[k].toLowerCase()}</li>`).join('')}</ul>`
 +(D.uneven.length?`<h2>These contradict each other</h2>${D.uneven.map(([a,b,y])=>`<p class="need">Questions ${a} and ${b}: ${E(y)}</p>`).join('')}`:'')+(c.length?`<h2>Look at these</h2>${c.map(row).join('')}`:'')+Object.entries(w).map(([k,L])=>`<h2>${E(k)} has ${N(L.length,'question')}</h2>${L.map(row).join('')}`).join('')+(c.length||Object.keys(w).length||D.uneven.length?'':`<p class="empty">${of(['open']).length?'Nothing is waiting for a person yet.':'Nothing left to look at.'}</p>`)},
all(){return list(D.qs)},
library(){const L=D.lib,item=x=>`<div class="qa" data-t="${E((x.q+' '+x.a).toLowerCase())}"><p class="no">${x.id}</p><p>${fill(x.q)}</p><div><p class="an">${x.pick&&x.pick!=x.a?`<span class="pick">${E(x.pick)}</span>`:''}${M(fill(x.a))}</p><span class="${x.old?'need':'who dim'}">${x.old?'Out of date since '+day(x.due):E(x.src)+', '+day(x.on)+(x.by?', checked by '+E(x.by):'')}</span></div></div>`;
 return(D.clash.length?`<h2>These disagree</h2>${D.clash.map(([a,b,w])=>`<p class="need">${E(w)}</p>${[a,b].map(i=>by[i]?item(by[i]):D.said[i]?`<div class="qa"><p class="no">${E(i)}</p><p>${E(D.said[i][0])}</p><div><p class="an">${M(E(D.said[i][1]))}</p></div></div>`:'').join('')}`).join('')}`:'')+(D.docs.length?`<h2>Documents</h2>${D.docs.map(d=>`<p>${E(d.title)} <span class="${d.old?'need':'dim'}">${d.old?'out of date since '+day(d.due):'good until '+day(d.due)}</span></p>`).join('')}`:'')+`<h2>${N(L.length,'answer')}</h2><input class="find" type="search" placeholder="Search answers" aria-label="Search answers">`+[...L].sort((a,b)=>b.old-a.old).map(item).join('')}};
const T=D.job?{now:'What is left',all:'Every question',library:'Library'}:{library:'Library'};
function go(){const k=T[location.hash.slice(1)]?location.hash.slice(1):Object.keys(T)[0];
 $('nav').innerHTML=Object.entries(T).map(([i,t])=>`<a href="#${i}"${i==k?' aria-current="page"':''}>${t}</a>`).join('');$('main').innerHTML=P[k]();
 const f=document.querySelector('.find');if(f)f.addEventListener('input',()=>{const v=f.value.toLowerCase();document.querySelectorAll('[data-t]').forEach(e=>e.hidden=!e.dataset.t.includes(v))});window.scrollTo(0,0)}
const left=of(['open','check','ask']).length,old=D.lib.filter(x=>x.old).length;
$('head').textContent=D.job?(left?N(left,'question')+' left for '+D.job.customer:D.job.customer+(of(['draft']).length?' is ready to approve':' is ready to send')):N(D.lib.length,'answer')+', '+(old?old+' out of date':'all in date');
$('sub').textContent=D.job?[N(D.qs.length,'question'),D.job.sent?'finished '+day(D.job.sent):D.job.due&&'due '+day(D.job.due)].filter(Boolean).join(', '):D.name;
addEventListener('hashchange',go);go();
"""
