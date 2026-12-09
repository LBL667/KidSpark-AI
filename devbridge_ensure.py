import json, urllib.request, urllib.error, time, sys
BASE = "http://127.0.0.1:13000"
def call(m, p, b=None, timeout=30):
    data = json.dumps(b).encode() if b is not None else None
    req = urllib.request.Request(BASE + p, data=data, method=m, headers={"Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            return json.loads(r.read().decode())
    except urllib.error.HTTPError as e:
        return {"success": False, "http_error": e.code, "body": e.read().decode("utf-8", "ignore")[:300]}
    except Exception as e:
        return {"success": False, "error": str(e)}

def main():
    if len(sys.argv) < 2:
        print("usage: devbridge_ensure.py <tunnelId>"); return 1
    tid = sys.argv[1]
    # 1) ensure port 8080 (anonymous) exists
    pts = call("GET", f"/api/tunnels/{tid}/ports")
    lst = pts.get("data") if isinstance(pts.get("data"), list) else []
    have = [x for x in lst if isinstance(x, dict) and str(x.get("port")) == "8080"]
    if not have:
        call("POST", f"/api/tunnels/{tid}/ports", {"port": 8080, "protocol": "http", "allowAnonymous": True})
    elif not have[0].get("allowAnonymous"):
        call("PUT", f"/api/tunnels/{tid}/ports/8080", {"allowAnonymous": True})
    # 2) auto-renew expiration to 720h (=30 days, max)
    rn = call("PUT", f"/api/tunnels/{tid}", {"expiration": 720})
    print("RENEW:", "ok" if rn.get("success") else rn)
    # 3) ensure host process running
    procs = call("GET", "/api/processes").get("data") or []
    running = any(isinstance(p, dict) and str(p.get("tunnelId")) == tid and p.get("status") == "running" for p in procs)
    if not running:
        call("POST", "/api/host", {"tunnelId": tid}); time.sleep(3)
    # 4) print authoritative URL
    url = None
    for p in (call("GET", "/api/processes").get("data") or []):
        if isinstance(p, dict) and str(p.get("tunnelId")) == tid and (p.get("tunnelUrls") or []):
            url = p["tunnelUrls"][0]
    print("TUNNEL_URL:", url)
    return 0

sys.exit(main())
