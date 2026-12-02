#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
KidSpark AI · Mock 后端服务
------------------------------------------------------------
基于 backend/mock.json 提供 /api/v1/* 接口，零第三方依赖（仅 Python 标准库）。
启动：
    python backend/server.py                 # 默认 127.0.0.1:8001
    python backend/server.py --port 9000
    python backend/server.py --host 0.0.0.0 --port 8001   # 允许局域网访问
健康检查：GET /api/v1/health
"""
import json
import os
import re
import sys
import time
import uuid
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import urlparse, parse_qs

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
MOCK_PATH = os.path.join(BASE_DIR, "mock.json")
with open(MOCK_PATH, encoding="utf-8") as _f:
    DATA = json.load(_f)


def now_ms():
    return int(time.time() * 1000)


class Handler(BaseHTTPRequestHandler):
    server_version = "KidSparkMock/1.0"
    protocol_version = "HTTP/1.1"

    # ---------- 基础工具 ----------
    def _cors(self):
        self.send_header("Access-Control-Allow-Origin", "*")
        self.send_header("Access-Control-Allow-Methods", "GET, POST, PATCH, PUT, DELETE, OPTIONS")
        self.send_header("Access-Control-Allow-Headers", "Content-Type, Authorization, Accept")
        self.send_header("Access-Control-Max-Age", "86400")

    def _send(self, body, ctype, status=200):
        self.send_response(status)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        self._cors()
        self.end_headers()
        if self.command != "HEAD":
            self.wfile.write(body)

    def send_json(self, obj, status=200):
        self._send(json.dumps(obj, ensure_ascii=False).encode("utf-8"),
                   "application/json; charset=utf-8", status)

    def read_body(self):
        try:
            length = int(self.headers.get("Content-Length") or 0)
        except ValueError:
            length = 0
        if length <= 0:
            return {}
        raw = self.rfile.read(length)
        try:
            return json.loads(raw.decode("utf-8"))
        except Exception:
            return {"_raw": raw.decode("utf-8", "replace")}

    def log_message(self, fmt, *args):
        sys.stderr.write("[%s] %s\n" % (self.log_date_time_string(), fmt % args))

    # ---------- HTTP 方法 ----------
    def do_OPTIONS(self):
        self.send_response(204)
        self._cors()
        self.send_header("Content-Length", "0")
        self.end_headers()

    def do_GET(self):
        self.route("GET")

    def do_POST(self):
        self.route("POST")

    def do_PATCH(self):
        self.route("PATCH")

    def do_PUT(self):
        self.route("PUT")

    def do_DELETE(self):
        self.route("DELETE")

    # ---------- 路由 ----------
    def route(self, method):
        parsed = urlparse(self.path)
        path = parsed.path.rstrip("/") or "/"
        q = parse_qs(parsed.query)

        if path == "/":
            return self.home()
        if path in ("/api/v1/health", "/health"):
            return self.send_json({"ok": True, "service": "kidspark-mock", "time": now_ms()})
        if not path.startswith("/api/v1"):
            return self.send_json({"code": 40400, "message": "Not Found", "path": path}, 404)

        p = path[len("/api/v1"):]
        try:
            return self.dispatch(method, p, q)
        except Exception as exc:  # noqa: BLE001
            return self.send_json({"code": 50000, "message": str(exc), "path": p}, 500)

    def home(self):
        html = (
            "<!doctype html><meta charset='utf-8'><title>KidSpark Mock Backend</title>"
            "<body style='font-family:system-ui;max-width:720px;margin:40px auto;color:#1b2a4a'>"
            "<h1>KidSpark AI · Mock 后端</h1>"
            "<p>接口基址：<code>/api/v1</code></p>"
            "<p>健康检查：<a href='/api/v1/health'>/api/v1/health</a></p>"
            "<p>数据来源：backend/mock.json</p></body>"
        )
        self._send(html.encode("utf-8"), "text/html; charset=utf-8")

    def dispatch(self, method, p, q):
        news = DATA["news"]
        poetry = DATA["poetry"]
        math = DATA["math"]
        abc = DATA["wonderAbc"]
        pc = DATA["personalCenter"]

        # ===== 知天下 =====
        if p == "/news/feed" and method == "GET":
            return self.send_json({
                "categories": news["categories"],
                "carouselVisibleCategories": news.get("carouselVisibleCategories"),
                "autoPlayIntervalMs": news.get("autoPlayIntervalMs"),
                "dialogActionLabel": news.get("dialogActionLabel"),
                "carouselSlides": news["carouselSlides"],
                "articles": news["articles"],
                "relationBanner": news["relationBanner"],
                "emptyStates": news["emptyStates"],
                "generateFeedback": news["generateFeedback"],
            })
        m = re.fullmatch(r"/news/stories/([^/]+)", p)
        if m and method == "GET":
            story = news["stories"].get(m.group(1))
            if not story:
                return self.send_json({"code": 40401, "message": "story not found"}, 404)
            return self.send_json(story)
        if p == "/news/generate" and method == "POST":
            self.read_body()
            return self.send_json({
                "ok": True,
                "generatedAt": now_ms(),
                "feedback": news["generateFeedback"].get("successToast"),
            })

        # ===== 诗意园 =====
        if p == "/poetry/current" and method == "GET":
            return self.send_json(poetry["currentPoem"])
        if p == "/poetry/tts" and method == "POST":
            body = self.read_body()
            text = body.get("text") or poetry["currentPoem"]["tts"]["text"]
            return self.send_json({
                "audioUrl": None,
                "fallback": "speechSynthesis",
                "text": text,
                "tts": poetry["currentPoem"]["tts"],
            })
        if p == "/poetry/create" and method == "POST":
            body = self.read_body()
            idea = (body.get("idea") or "").strip()
            tpl = poetry["creation"]["templateLines"]
            lines = ([idea] + tpl[1:]) if idea else tpl
            return self.send_json({"idea": idea, "lines": lines, "content": "\n".join(lines)})
        if p == "/poetry/quiz/submit" and method == "POST":
            body = self.read_body()
            ans = body.get("answerId") or body.get("answer") or body.get("optionId")
            quiz = poetry["quizzes"][0]
            opts = {o["id"]: o for o in quiz["options"]}
            opt = opts.get(ans)
            if not opt:
                return self.send_json({"code": 40001, "message": "invalid answer"}, 400)
            correct = bool(opt.get("isCorrect"))
            return self.send_json({
                "correct": correct,
                "answerId": ans,
                "feedback": quiz["feedback"]["correct"] if correct else quiz["feedback"]["wrong"],
            })

        # ===== 小数岛 =====
        if p == "/math/problems/current" and method == "GET":
            return self.send_json(math["currentProblem"])
        if p == "/math/upload" and method == "POST":
            # multipart 上传在此 mock 中不做落盘，返回占位结果
            return self.send_json({
                "fileId": "mock-" + uuid.uuid4().hex[:8],
                "url": "/static/uploads/mock.png",
            })
        if p == "/math/chat" and method == "POST":
            body = self.read_body()
            text = (body.get("text") or "").strip()
            cp = math["currentProblem"]
            correct = text in cp.get("acceptedAnswers", [])
            if not correct and cp.get("answerRegex"):
                try:
                    correct = bool(re.match(cp["answerRegex"], text))
                except re.error:
                    correct = False
            reply = math["replies"]["correctReply"] if correct else math["replies"]["fallbackReply"]
            return self.send_json({
                "correct": correct,
                "reply": reply,
                "sessionId": body.get("sessionId", "demo-session"),
            })
        if p == "/math/hint" and method == "POST":
            body = self.read_body()
            try:
                step = int(body.get("hintStep", 1))
            except (TypeError, ValueError):
                step = 1
            return self.send_json({
                "hint": math["currentProblem"]["alternativeIdea"],
                "step": step,
            })
        if p == "/math/sessions/reset" and method == "POST":
            body = self.read_body()
            mode = body.get("mode", "new")
            return self.send_json({
                "sessionId": "session-" + uuid.uuid4().hex[:8],
                "mode": mode,
                "toast": math["replies"]["toasts"].get(mode, ""),
            })

        # ===== Wonder ABC =====
        if p == "/abc/words" and method == "GET":
            return self.send_json({"words": abc["words"], "tts": abc["tts"]})
        m = re.fullmatch(r"/abc/words/([^/]+)/audio", p)
        if m and method == "GET":
            return self.send_json({
                "audioUrl": None,
                "fallback": "speechSynthesis",
                "wordId": m.group(1),
                "tts": abc["tts"],
            })
        if p == "/abc/progress" and method == "POST":
            body = self.read_body()
            return self.send_json({"ok": True, "wordId": body.get("wordId"), "savedAt": now_ms()})

        # ===== 我的 / 个人中心 =====
        if p == "/user/profile" and method == "GET":
            profile = dict(pc["profile"])
            profile["growthStats"] = pc["growthStats"]
            profile["gradeSetting"] = pc["gradeSetting"]
            profile["menuFeatures"] = pc["menuFeatures"]
            return self.send_json(profile)
        if p == "/user/grade" and method == "PATCH":
            body = self.read_body()
            grade = body.get("grade")
            valid = DATA["meta"]["validGrades"]
            if grade not in valid:
                return self.send_json({"code": 40001, "message": "invalid grade", "validGrades": valid}, 400)
            return self.send_json({"grade": grade, "updatedAt": now_ms()})
        if p == "/user/poems" and method == "GET":
            return self.send_json({"items": [], "total": 0})
        if p == "/user/favorites" and method == "GET":
            return self.send_json({"items": [], "total": 0})
        if p == "/user/report" and method == "GET":
            stats = {s["key"]: s["value"] for s in pc["growthStats"]}
            return self.send_json({
                "studyMinutes": stats.get("points", 0) * 3,
                "completedTasks": stats.get("completedTasks", 0),
                "subjectBreakdown": {"语文": 0.34, "数学": 0.33, "英语": 0.33},
            })
        if p == "/user/parental-control":
            if method == "GET":
                return self.send_json({
                    "enabled": False, "dailyLimitMinutes": 60,
                    "bedtimeStart": "21:00", "bedtimeEnd": "07:00",
                })
            if method in ("PUT", "PATCH"):
                b = self.read_body()
                return self.send_json({
                    "enabled": bool(b.get("enabled", False)),
                    "dailyLimitMinutes": b.get("dailyLimitMinutes", 60),
                    "bedtimeStart": b.get("bedtimeStart", "21:00"),
                    "bedtimeEnd": b.get("bedtimeEnd", "07:00"),
                })
        if p == "/user/settings":
            if method == "GET":
                return self.send_json({"soundEffects": True, "autoPlayVoice": True, "reducedMotion": False})
            if method in ("PUT", "PATCH"):
                return self.send_json(self.read_body())
        if p == "/app/about" and method == "GET":
            return self.send_json({
                "appName": DATA["meta"]["appName"], "version": "1.0.0",
                "icpNo": "", "privacyUrl": "", "contact": "",
            })

        return self.send_json({"code": 40400, "message": "endpoint not found", "path": p, "method": method}, 404)


def main():
    host = "127.0.0.1"
    port = 8001
    args = sys.argv[1:]
    if "--host" in args:
        host = args[args.index("--host") + 1]
    if "--port" in args:
        port = int(args[args.index("--port") + 1])
    server = ThreadingHTTPServer((host, port), Handler)
    print("KidSpark mock backend: http://%s:%d/api/v1  (mock=%s)" % (host, port, MOCK_PATH))
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        server.shutdown()


if __name__ == "__main__":
    main()