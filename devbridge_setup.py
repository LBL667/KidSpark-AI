import json, urllib.request, urllib.error, time, sys, re
BASE = "http://127.0.0.1:13000"
def call(method, path, body=None, timeout=30):
    data = json.dumps(body).encode("utf-8") if body is not None else None
    req = urllib.request.Request(BASE + path, data=data, method=method,
                                 headers={"Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            return json.loads(r.read().decode("utf-8"))
    except urllib.error.HTTPError as e:
        return {"success": False, "http_error": e.code, "body": e.read().decode("utf-8", "ignore")[:800]}
    except Exception as e:
        return {"success": False, "error": str(e)}

print("AUTH:", json.dumps(call("GET", "/api/auth/status"), ensure_ascii=False)[:300])
cr = call("POST", "/api/tunnels", {"name": "kidsparkai-demo", "description": "KidSparkAI演示", "expiration": 720})
print("CREATE:", json.dumps(cr, ensure_ascii=False)[:900])
if not cr.get("success"):
    print("CREATE_FAILED"); sys.exit(2)
d = cr.get("data"); tid = None
if isinstance(d, dict): tid = d.get("tunnelId") or d.get("id") or d.get("tunnel_id")
elif isinstance(d, str): tid = d
if not tid: print("NO_TID data=", d); sys.exit(3)
print("TID:", tid); open("/root/kidspark/.tunnel_id", "w").write(tid)

pr = call("POST", f"/api/tunnels/{tid}/ports", {"port": 8080, "protocol": "http", "allowAnonymous": True})
print("PORT:", json.dumps(pr, ensure_ascii=False)[:600])
hr = call("POST", "/api/host", {"tunnelId": tid})
print("HOST:", json.dumps(hr, ensure_ascii=False)[:600])

url = None
for i in range(15):
    time.sleep(2)
    ps = call("GET", "/api/processes")
    if i == 0: print("PROCS_SAMPLE:", json.dumps(ps, ensure_ascii=False)[:900])
    procs = ps.get("data")
    if isinstance(procs, dict):
        procs = procs.get("processes") or procs.get("items") or procs.get("list") or []
    if not isinstance(procs, list): procs = []
    for p in procs:
        if not isinstance(p, dict): continue
        ptid = str(p.get("tunnelId") or p.get("tunnel_id") or "")
        if ptid == tid:
            pid = p.get("id") or p.get("pid") or p.get("processId")
            lg = call("GET", f"/api/processes/{pid}/logs")
            txt = json.dumps(lg, ensure_ascii=False)
            print(f"LOGS[{pid}]:", txt[:1000])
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
            if cand:
                url = cand[0]; break
    if url: break
print("URL:", url)
if url: open("/root/kidspark/.tunnel_url", "w").write(url)
