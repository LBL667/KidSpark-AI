#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""KidSpark 前端静态服务器（带 no-cache 头，保证刷新即最新）。

用法：python server.py [port]   默认 8000
"""
import http.server
import socketserver
import sys

PORT = int(sys.argv[1]) if len(sys.argv) > 1 else 8000


class NoCacheHandler(http.server.SimpleHTTPRequestHandler):
    """每次响应都禁缓存：开发期刷新必得最新文件。"""

    def end_headers(self):
        self.send_header("Cache-Control", "no-cache, no-store, must-revalidate")
        self.send_header("Pragma", "no-cache")
        self.send_header("Expires", "0")
        super().end_headers()

    def log_message(self, fmt, *args):  # 精简日志
        sys.stdout.write("[frontend] %s\n" % (fmt % args))


class ThreadingServer(socketserver.ThreadingMixIn, http.server.HTTPServer):
    daemon_threads = True
    allow_reuse_address = True


if __name__ == "__main__":
    server = ThreadingServer(("0.0.0.0", PORT), NoCacheHandler)
    print(f"KidSpark frontend: http://localhost:{PORT}/ (no-cache)")
    server.serve_forever()
