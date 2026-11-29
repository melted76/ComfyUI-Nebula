"""Independent, standard-library GitHub discovery radar."""
import os, json, time, re, datetime as dt
from pathlib import Path
from urllib.request import Request, urlopen
from urllib.parse import urlencode
from urllib.error import HTTPError

ROOT=Path(__file__).parent
DATA=ROOT/"data"
MAX_SEARCH_PAGES=2
MAX_NEW_REPOSITORIES=150
MAX_EXISTING_RECHECKS=180
TOKEN=os.environ["GITHUB_TOKEN"]
TODAY=dt.datetime.now(dt.timezone.utc).date()
TERMS=["MiniMax H3","MinimaxH3","H3MotionContext","H3 Director","H3 Seed","H3 latent","H3 upscale","OBVPM","H3 audio","H3 chaining","H3 workflow","H3 ref2va"]
CAPS={"continuity":["chain","continuity","context","extend","first frame","last frame","firstframe","keyframe","reference"],"audio":["audio","lip sync","lipsync","voice"],"quality":["upscale","latent","consistency","cache"],"direction":["director","prompt","timeline","motion"],"sampling":["seed","sampler","preview"]}
def api(path, **params):
    url="https://api.github.com/"+path
    if params: url+="?"+urlencode(params)
    for attempt in range(4):
        try:
            with urlopen(Request(url,headers={"Authorization":"Bearer "+TOKEN,"Accept":"application/vnd.github+json","X-GitHub-Api-Version":"2022-11-28","User-Agent":"ComfyUI-Nebula"}),timeout=45) as r:
                return json.load(r)
        except HTTPError as e:
            if e.code not in (403,429,500,502,503,504) or attempt==3: raise
            time.sleep(max(10,int(e.headers.get("Retry-After","0"))))
def load(path,default):
    return json.loads(path.read_text()) if path.exists() else default
def save(path,value):
    path.write_text(json.dumps(value,indent=2,ensure_ascii=False)+"\n")
def score(r):
    s=(r["full_name"]+" "+(r.get("description") or "")+" "+" ".join(r.get("topics") or [])).lower()
    tags=[k for k,v in CAPS.items() if any(t in s for t in v)]
    relevance=35 if re.search(r"minimax.?h3|\bh3\b|obvpm",s) else 10
    return relevance+min(25,len(tags)*8)+min(5,r["stargazers_count"]),tags
def main():
    DATA.mkdir(exist_ok=True)
    state=load(DATA/"registry.json",{})
    known=load(ROOT/"known.json",[])
    found={}; errors=[]; limitations=[]
    def search(q):
        for page in range(1,MAX_SEARCH_PAGES+1):
            time.sleep(2.2)
            d=api("search/repositories",q=q,sort="updated",order="desc",per_page=100,page=page)
            if d.get("incomplete_results"):
                errors.append("Incomplete search: "+q)
            if page==1 and d["total_count"]>MAX_SEARCH_PAGES*100:
                limitations.append("Newest-first capped search: "+q)
            for r in d["items"]: found[str(r["id"])]=r
            if len(d["items"])<100: break
    for term in TERMS:
        try:
            search('"'+term+'" ComfyUI in:name,description,readme archived:false pushed:>='+str(TODAY-dt.timedelta(days=90)))
        except Exception as e: errors.append(term+": "+str(e))
    for name in set(known+[v["name"] for v in sorted(state.values(),key=lambda v:v.get("last_seen",""))[:MAX_EXISTING_RECHECKS]]):
        try:
            r=api("repos/"+name); found[str(r["id"])]=r
        except Exception as e: errors.append(name+": "+str(e))
    # Inspect bounded candidates: older repositories rotate; no minimum stars.
    prior=[]; fresh=[]
    for rid,r in found.items():
        pts,_=score(r)
        if r.get("archived") or (pts<35 and rid not in state and r["full_name"] not in known):
            continue
        if rid in state or r["full_name"] in known:
            prior.append((rid,r))
        else:
            fresh.append((rid,r))
    prior.sort(key=lambda pair:(0 if pair[1]["full_name"] in known else 1,state.get(pair[0],{}).get("last_seen","")))
    fresh.sort(key=lambda pair:(score(pair[1])[0],pair[1].get("pushed_at") or ""),reverse=True)
    if len(fresh)>MAX_NEW_REPOSITORIES:
        limitations.append("Deferred "+str(len(fresh)-MAX_NEW_REPOSITORIES)+" lower-ranked new repositories")
    selected=prior[:MAX_EXISTING_RECHECKS+len(known)]+fresh[:MAX_NEW_REPOSITORIES]
    events=[]
    for rid,r in selected:
        if r.get("archived"): continue
        points,tags=score(r)
        old=state.get(rid)
        if points<35 and not old and r["full_name"] not in known: continue
        sha=old.get("sha") if old and old.get("pushed_at")==r.get("pushed_at") else None
        if not sha:
            try:
                if not r.get("default_branch"):
                    limitations.append("No default branch: "+r["full_name"]); continue
                sha=api("repos/"+r["full_name"]+"/commits/"+r["default_branch"])["sha"]
            except Exception as e:
                if "409" in str(e):
                    limitations.append("Empty repo: "+r["full_name"])
                else:
                    errors.append(r["full_name"]+": "+str(e))
                continue
        item={"name":r["full_name"],"url":r["html_url"],"description":r.get("description"),"stars":r["stargazers_count"],"sha":sha,"pushed_at":r.get("pushed_at"),"first_seen":old["first_seen"] if old else str(TODAY),"last_seen":str(TODAY),"score":points,"capabilities":tags,"fork":r.get("fork",False),"known":r["full_name"] in known}
        if not old or old["sha"]!=sha:
            events.append(dict(item,event="updated" if old else "baseline_known" if item["known"] else "discovered",previous_sha=old["sha"] if old else None))
        state[rid]=item
    events.sort(key=lambda x:-x["score"])
    report={"schema":1,"generated_at":dt.datetime.now(dt.timezone.utc).isoformat(),"status":"partial" if errors else "ok","errors":errors,"limitations":limitations,"events":events,"registry_count":len(state),"scanned_count":len(selected),"event_count":len(events)}
    save(DATA/"registry.json",state)
    save(DATA/"latest.json",report)
    save(DATA/(str(TODAY)+".json"),report)
if __name__=="__main__": main()
