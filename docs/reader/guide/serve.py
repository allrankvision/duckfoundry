"""Serve the project guide on loopback and receive one explicitly shared note."""

import json
import re
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import build
import feedback
import shared

GUIDE = "/docs/design-guide.html"


class Guide(BaseHTTPRequestHandler):
    timeout = 10

    def log_message(self, *args):
        # Do not persist feedback IDs, request paths or submitted text in logs.
        pass

    def local(self, posting=False):
        host = f"127.0.0.1:{self.server.server_port}"
        origins = self.headers.get_all("Origin", [])
        return self.headers.get_all("Host") == [host] and (
            origins == ["http://" + host] or (not posting and not origins)
        )

    def send(self, status, body, mime="application/json", location=None):
        if mime == "application/json":
            body = json.dumps(body, ensure_ascii=False, indent=2).encode("utf-8")
        self.send_response(status)
        if location:
            self.send_header("Location", location)
        self.send_header("Content-Type", mime + "; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Content-Security-Policy", "frame-ancestors 'none'")
        self.send_header("X-Frame-Options", "DENY")
        self.send_header("Cross-Origin-Resource-Policy", "same-origin")
        self.send_header("Referrer-Policy", "no-referrer")
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        if not self.local():
            return self.send(403, {"error": "请从本机设计指导打开。"})
        path = self.path.partition("?")[0]
        if path == "/":
            return self.send(302, b"", "text/plain", GUIDE)
        try:
            if path == "/feedback/receipts":
                return self.send(200, {"rows": feedback.records(feedback.ROOT)})
            ticket = re.fullmatch(r"/docs/feedback/(F-[0-9a-f]{16})\.json", path)
            if ticket:
                for row in feedback.records(feedback.ROOT):
                    if row["note"]["id"] == ticket[1]:
                        return self.send(200, row)
            elif path == GUIDE:
                html = build.render().replace("<html ", '<html data-inbox="local" ', 1)
                html = html.replace("connect-src 'none'", "connect-src 'self'", 1)
                return self.send(200, html.encode("utf-8"), "text/html")
            elif re.fullmatch(r"/docs/(?:[\w-]+/)*[\w-]+\.(md|html)", path):
                # Restrict the file surface to links from the actual guide.
                name = path.removeprefix("/docs/")
                file = build.DOCS / name
                if (
                    file.resolve() == file
                    and file.is_file()
                    and f'href="{name}"' in build.render()
                ):
                    mime = "text/plain" if name.endswith(".md") else "text/html"
                    return self.send(200, file.read_bytes(), mime)
        except (OSError, ValueError, RecursionError):
            return self.send(500, {"error": "指导或台账读取失败，请核对项目文件。"})
        self.send(404, {"error": "没有对应的指导文档或反馈。"})

    def do_POST(self):
        if not self.local(posting=True) or self.headers.get_all("X-Guide-Feedback") != [
            "1"
        ]:
            return self.send(403, {"error": "请在本机设计指导中确认交接。"})
        if self.path != "/feedback":
            return self.send(404, {"error": "只接受单条反馈。"})
        if (
            len(self.headers.get_all("Content-Type", [])) != 1
            or self.headers.get_content_type() != "application/json"
        ):
            return self.send(415, {"error": "请提交一条 JSON 反馈。"})
        sizes = self.headers.get_all("Content-Length", [])
        if (
            "Transfer-Encoding" in self.headers
            or "Content-Encoding" in self.headers
            or len(sizes) != 1
            or not re.fullmatch(r"[0-9]{1,5}", sizes[0])
            or not 0 < int(sizes[0]) <= 32768
        ):
            return self.send(413, {"error": "请只提交一条不超过 32 KiB 的反馈。"})
        try:
            size = int(sizes[0])
            data = self.rfile.read(size)
            if len(data) != size:
                return self.send(400, {"error": "未收到完整反馈，请重试。"})
            record, _ = feedback.write("receive", raw=data.decode("utf-8"))
        except (UnicodeError, json.JSONDecodeError, RecursionError):
            return self.send(400, {"error": "请检查单条反馈的 JSON 格式。"})
        except ValueError as error:
            return self.send(400, {"error": str(error)})
        except FileExistsError:
            return self.send(409, {"error": "正在处理这个编号，请稍后重试。"})
        except OSError:
            return self.send(500, {"error": "台账读写失败，请保留单条备份后重试。"})
        self.send(200, {"record": record})


def server(port=8765):
    if shared.shared_root(feedback.ROOT) != feedback.ROOT:
        raise ValueError("请在共用设计指导工作树启动服务")
    return ThreadingHTTPServer(("127.0.0.1", port), Guide)


if __name__ == "__main__":
    with server() as httpd:
        print(f"项目设计指导 http://127.0.0.1:{httpd.server_port}/", flush=True)
        try:
            httpd.serve_forever()
        except KeyboardInterrupt:
            pass
