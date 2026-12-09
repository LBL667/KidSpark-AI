import json, urllib.request, urllib.error, time, sys, re
BASE = "http://127.0.0.1:13000"
tid = sys.argv[1]
def call(m, p, b=None, timeout=30):
    data = json.dumps(b).encode() if b is not None else None
    req = urllib.request.Request(BASE + p, data=data, method=m, headers={"Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            return json.loads(r.read().decode())
    except urllib.error.HTTPError as e:
        return {"success": False, "http_error": e.code, "body": e.read().decode("utf-8", "ignore")[:500]}
    except Exception as e:
        return {"success": False, "error": str(e)}

print("PORTS_BEFORE:", json.dumps(call("GET", f"/api/tunnels/{tid}/ports"), ensure_ascii=False)[:500])
print("PORT_CREATE:", json.dumps(call("POST", f"/api/tunnels/{tid}/ports", {"port": 8080, "protocol": "http", "allowAnonymous": True}), ensure_ascii=False)[:500])
print("HOST:", json.dumps(call("POST", "/api/host", {"tunnelId": tid}), ensure_ascii=False)[:500])

url = None
for i in range(15):
    time.sleep(2)
    ps = call("GET", "/api/processes")
    if i == 0: print("PROCS_SAMPLE:", json.dumps(ps, ensure_ascii=False)[:800])
    procs = ps.get("data")
    if isinstance(procs, dict): procs = procs.get("processes") or procs.get("items") or procs.get("list") or []
    if not isinstance(procs, list): procs = []
    for p in procs:
        if not isinstance(p, dict): continue
        ptid = str(p.get("tunnelId") or p.get("tunnel_id") or "")
        if ptid == tid:
            pid = p.get("id") or p.get("pid") or p.get("processId")
            lg = call("GET", f"/api/processes/{pid}/logs")
            txt = json.dumps(lg, ensure_ascii=False)
            if i < 2: print(f"LOGS[{pid}]:", txt[:900])
            cand = []
            ld = lg.get("data")
            if isinstance(ld, dict):
                for k in ("tunnelUrls", "urls", "tunnel_url", "url"):
                    v = ld.get(k)
                    if isinstance(v, list): cand += v
                    elif isinstance(v, str): cand.append(v)
            for m in re.findall(r"https://[A-Za-z0-9.\-]+hwtunnel[A-Za-z0-9.\-]*", txt):
                cand.append(m)
            cand = [c for c in cand if c]
            if cand: url = cand[0]; break
    if url: break
print("URL:", url)
open("/root/kidspark/.tunnel_id", "w").write(tid)
if url: open("/root/kidspark/.tunnel_url", "w").write(url)
