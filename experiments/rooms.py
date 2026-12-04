"""Local scene picker. Each selected room owns a fresh lab and run directory."""

import argparse
import hmac
import json
import os
from pathlib import Path
import secrets
import signal
import subprocess
import sys
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.request import Request, urlopen

HERE = Path(__file__).resolve().parent
ROOMS = {
    "living-room": "客厅",
    "corridor-turn": "转角走廊",
    "hidden-toy": "屏风后的玩具",
    "approach-wall": "接近障碍",
    "wall-ball": "近墙观察",
}


def stop(process):
    if process.poll() is None:
        os.killpg(process.pid, signal.SIGINT)
        try:
            process.wait(timeout=8)
        except subprocess.TimeoutExpired:
            os.killpg(process.pid, signal.SIGKILL)
            process.wait()


def start(room, vision):
    cmd = [
        sys.executable,
        "-u",
        HERE / "lab.py",
        "--phone",
        "--phone-port",
        "0",
        "--layout",
        HERE / "scenes" / (room + ".xml"),
    ]
    if vision:
        cmd += ["--vision-python", vision]
    process = subprocess.Popen(
        cmd, stdout=subprocess.PIPE, text=True, start_new_session=True
    )
    try:
        for line in process.stdout:
            if line.startswith("http://127.0.0.1:"):
                return process, line.strip()
        raise RuntimeError("仿真未能启动，请重试")
    except BaseException:
        stop(process)
        raise


def pause(url):
    endpoint, token = url.split("/#")
    req = Request(
        endpoint + "/command",
        data=b'{"command":"pause"}',
        headers={"Authorization": "Bearer " + token},
    )
    with urlopen(req, timeout=5) as res:
        if json.load(res)["mode"] != "paused":
            raise RuntimeError("旧场景尚未停稳")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--port", type=int, default=8094)
    parser.add_argument("--vision-python")
    args = parser.parse_args()
    secret = secrets.token_urlsafe(24)
    lock = threading.Lock()
    current = None
    room = None

    class Handler(BaseHTTPRequestHandler):
        def reply(self, status, data, mime="application/json"):
            self.send_response(status)
            self.send_header("Content-Type", mime + "; charset=utf-8")
            self.send_header("Cache-Control", "no-store")
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)

        def do_GET(self):
            if self.path != "/":
                return self.send_error(404)
            self.reply(200, (HERE / "rooms.html").read_bytes(), "text/html")

        def do_POST(self):
            nonlocal current, room
            if self.path != "/room" or not hmac.compare_digest(
                self.headers.get("Authorization", ""), "Bearer " + secret
            ):
                return self.send_error(403)
            try:
                length = int(self.headers.get("Content-Length", 0))
                if not 0 < length <= 200:
                    raise ValueError("请求过长")
                wanted = json.loads(self.rfile.read(length)).get("room")
                if wanted is not None and wanted not in ROOMS:
                    raise ValueError("未知场景")
                with lock:
                    wanted = wanted or room or "living-room"
                    alive = current and current[0].poll() is None
                    if not alive or wanted != room:
                        if alive:
                            pause(current[1])
                        replacement = start(wanted, args.vision_python)
                        if current:
                            stop(current[0])
                        current, room = replacement, wanted
                    payload = dict(rooms=ROOMS, room=room, url=current[1])
                self.reply(200, json.dumps(payload).encode())
            except (ValueError, OSError, RuntimeError) as error:
                self.reply(409, json.dumps(dict(error=str(error))).encode())

    with ThreadingHTTPServer(("127.0.0.1", args.port), Handler) as server:
        print(f"http://127.0.0.1:{server.server_port}/#{secret}", flush=True)
        try:
            server.serve_forever()
        finally:
            with lock:
                if current:
                    stop(current[0])


if __name__ == "__main__":
    main()
