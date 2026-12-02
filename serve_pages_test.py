#!/usr/bin/env python3
"""本地模拟 GitHub Pages 子路径：/gptxr-mirror/... -> _pages_build/..."""
import http.server
import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent / "_pages_build"
PREFIX = "/gptxr-mirror"


class Handler(http.server.SimpleHTTPRequestHandler):
    def translate_path(self, path):
        if path.startswith(PREFIX + "/"):
            path = path[len(PREFIX):]
        return super().translate_path(path)

    def log_message(self, fmt, *args):
        pass


if __name__ == "__main__":
    port = int(sys.argv[1]) if len(sys.argv) > 1 else 9400
    os.chdir(ROOT)
    http.server.ThreadingHTTPServer(("127.0.0.1", port), Handler).serve_forever()
