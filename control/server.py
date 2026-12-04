"""Local foreground phone control for a selected robotd Unix socket."""

import argparse
import base64
import mimetypes
import socket
import concurrent.futures
import hmac
import json
import os
import secrets
import subprocess
import tempfile
import time
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import urlsplit

from coordinator import Coordinator, Robot


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--socket", required=True)
    parser.add_argument("--autod-state", type=Path, default=Path("/var/lib/autod"))
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=8088)
    parser.add_argument("--events", type=Path)
    parser.add_argument("--preview-dir", type=Path)
    parser.add_argument("--frame-port", type=int)
    parser.add_argument("--vision-python", type=Path)
    parser.add_argument("--body-port", type=int)
    args = parser.parse_args()
    sandbox = Path(__file__).resolve().parents[1] / "microduck-simulator/app/dist"
    sandbox_ready = bool(args.body_port and (sandbox / "lab.html").is_file())
    pool = concurrent.futures.ThreadPoolExecutor(max_workers=1)
    pending = None
    pending_generation = None
    last_inspect = float("-inf")
    last_observation = None
    workspace = tempfile.TemporaryDirectory()
    capture = Path(workspace.name) / "current.jpg"
    reference = Path(workspace.name) / "reference.jpg"

    def frame():
        if args.preview_dir:
            return (args.preview_dir / "eye.jpg").read_bytes(), "image/jpeg"
        if args.frame_port:
            from vision import snapshot

            return snapshot(args.frame_port), "image/jpeg"
        from urllib.request import urlopen

        with urlopen("http://127.0.0.1:8080/frame", timeout=2) as response:
            if response.headers.get_content_type() != "image/png":
                raise ValueError("机端未返回相机帧")
            return response.read(8 * 1024 * 1024), "image/png"

    inference_lock = threading.Lock()
    description_slot = threading.Lock()

    def infer(cmd):
        with inference_lock:
            result = subprocess.run(
                cmd,
                capture_output=True,
                text=True,
                timeout=60,
                check=True,
                env=dict(os.environ, HF_HUB_OFFLINE="1", TRANSFORMERS_OFFLINE="1"),
            )
        return json.loads(result.stdout.strip().splitlines()[-1])

    def describe(question, dialogue=False, previous=""):
        pixels, mime = frame()
        with tempfile.TemporaryDirectory() as temp:
            image = Path(temp) / ("eye.png" if mime == "image/png" else "eye.jpg")
            image.write_bytes(pixels)
            script = (
                Path(__file__).resolve().parents[1] / "experiments/inspect_frame.py"
            )
            if dialogue:
                reply = infer(
                    [
                        args.vision_python,
                        script,
                        image,
                        "--dialogue",
                        "前一轮对话（仅供参考）："
                        + previous
                        + "\n用户当前说："
                        + question,
                    ]
                )
            else:
                reply = infer(
                    [args.vision_python, script, image, "--question", question]
                )
            answer = reply["answer"]
            if dialogue and reply["action"] != "vision":
                record("dialogue_intent", question=question, action=reply["action"])
                return reply
            record("visual_answer", question=question, answer=answer)
            return dict(
                **reply,
                image="data:" + mime + ";base64," + base64.b64encode(pixels).decode(),
            )

    def classify():
        capture.write_bytes(frame()[0])
        script = Path(__file__).resolve().parents[1] / "experiments/inspect_frame.py"
        cmd = [args.vision_python, script, capture]
        if reference.exists():
            cmd += ["--reference", reference]
        result = infer(cmd)
        if not reference.exists():
            reference.write_bytes(capture.read_bytes())
        return result

    def record(event, **data):
        if args.events:
            with args.events.open("a") as out:
                print(
                    json.dumps(
                        dict(time_ns=time.monotonic_ns(), event=event, **data),
                        ensure_ascii=False,
                    ),
                    file=out,
                )

    control = Coordinator(
        Robot(args.socket),
        args.autod_state / "getup-help",
        manual_enabled=bool(args.body_port),
    )
    control.command("pause", 0)
    token = secrets.token_urlsafe(24)
    last_seen = time.monotonic()

    state_lock = threading.Lock()

    class Handler(BaseHTTPRequestHandler):
        timeout = 2

        def reply(self, status, body, mime="application/json"):
            self.send_response(status)
            self.send_header("Content-Type", mime + "; charset=utf-8")
            self.send_header("Cache-Control", "no-store")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def do_GET(self):
            route = urlsplit(self.path).path
            if sandbox_ready and route.startswith("/sandbox/"):
                asset = (sandbox / route.removeprefix("/sandbox/")).resolve()
                if sandbox not in asset.parents or not asset.is_file():
                    self.send_error(404)
                    return
                self.reply(
                    200,
                    asset.read_bytes(),
                    mimetypes.guess_type(asset.name)[0] or "application/octet-stream",
                )
                return
            if self.path == "/poses" and sandbox_ready:
                if not hmac.compare_digest(
                    self.headers.get("Authorization", ""), "Bearer " + token
                ):
                    self.send_error(403)
                    return
                try:
                    with (
                        socket.create_connection(
                            ("127.0.0.1", args.body_port), timeout=2
                        ) as link,
                        link.makefile("rb") as source,
                    ):
                        self.send_response(200)
                        self.send_header("Content-Type", "application/x-ndjson")
                        self.send_header("Cache-Control", "no-store")
                        self.end_headers()
                        op = "scene"
                        while True:
                            link.sendall(json.dumps({"op": op}).encode() + b"\n")
                            row = source.readline(65536)
                            if not row or not row.endswith(b"\n"):
                                break
                            self.wfile.write(row)
                            self.wfile.flush()
                            op = "pose"
                            time.sleep(0.04)
                except OSError:
                    pass
                return
            if self.path in ("/frame", "/scene"):
                if not hmac.compare_digest(
                    self.headers.get("Authorization", ""), "Bearer " + token
                ):
                    self.send_error(403)
                    return
                try:
                    if self.path == "/scene":
                        if not args.preview_dir:
                            self.send_error(404)
                            return
                        data, mime = (
                            (args.preview_dir / "scene.jpg").read_bytes(),
                            "image/jpeg",
                        )
                    else:
                        data, mime = frame()
                    self.reply(200, data, mime)
                except (OSError, ValueError) as error:
                    self.reply(503, json.dumps({"error": str(error)}).encode())
                return
            if urlsplit(self.path).path != "/":
                self.send_error(404)
                return
            self.reply(
                200, Path(__file__).with_name("phone.html").read_bytes(), "text/html"
            )

        def do_POST(self):
            nonlocal \
                last_seen, \
                pending, \
                pending_generation, \
                last_observation, \
                last_inspect
            if self.path not in (
                "/command",
                "/describe",
                "/dialogue",
            ) or not hmac.compare_digest(
                self.headers.get("Authorization", ""), "Bearer " + token
            ):
                self.send_error(403)
                return
            try:
                length = int(self.headers.get("Content-Length", "0"))
                if not 0 < length <= 2048:
                    raise ValueError("请求长度无效")
                body = json.loads(self.rfile.read(length))
                if self.path in ("/describe", "/dialogue"):
                    question = body.get("question")
                    if (
                        not args.vision_python
                        or not isinstance(question, str)
                        or not 0 < len(question.strip()) <= 250
                    ):
                        raise ValueError("需要启用视觉模型并输入 1 至 250 字的问题")
                    if not description_slot.acquire(blocking=False):
                        raise ValueError("正在回答上一张照片的问题，请稍后再问")
                    try:
                        previous = body.get("previous", "")
                        if not isinstance(previous, str):
                            raise ValueError("对话格式无效")
                        reply = describe(
                            question, self.path == "/dialogue", previous[:240]
                        )
                    finally:
                        description_slot.release()
                    self.reply(200, json.dumps(reply).encode())
                    return
                with state_lock:
                    record(
                        "input",
                        command=body["command"],
                        generation=body.get("generation"),
                    )
                    if pending is not None and pending.done():
                        try:
                            observation = pending.result()
                            last_observation = observation
                            if (
                                pending_generation == control.state.generation
                                and control.state.mode == "explore"
                                and any(
                                    observation.get(key)
                                    for key in ("person", "pet", "new_object")
                                )
                            ):
                                control.command("pause", None)
                                control.state.reason = (
                                    "观察到人、宠物或变化物体，已暂停等待复查"
                                )
                            record("visual_observation", result=observation)
                        except (
                            ValueError,
                            OSError,
                            RuntimeError,
                            subprocess.SubprocessError,
                        ) as error:
                            record("vision_error", error=str(error))
                        finally:
                            pending = None
                    automatic = (
                        body["command"] == "status"
                        and args.vision_python
                        and control.state.mode in ("observe", "explore")
                        and time.monotonic() - last_inspect > 8
                    )
                    if body["command"] == "inspect" or automatic:
                        if not args.vision_python:
                            raise ValueError("本次运行未启用相机语义观察")
                        if pending is None:
                            last_inspect = time.monotonic()
                            pending_generation = control.state.generation
                            pending = pool.submit(classify)
                        body["command"] = "status"
                    state = control.command(body["command"], body.get("generation"))
                    state.update(
                        observation=last_observation,
                        inspecting=pending is not None,
                        vision_available=bool(args.vision_python),
                        scene_available=bool(args.preview_dir),
                        sandbox_available=sandbox_ready,
                        manual_available=control.manual_enabled,
                        head_available=control.manual_enabled,
                    )
                    record("feedback", state=state)
                    last_seen = time.monotonic()
                self.reply(200, json.dumps(state).encode())
            except (
                ValueError,
                KeyError,
                TypeError,
                OSError,
                RuntimeError,
                subprocess.SubprocessError,
            ) as error:
                self.reply(409, json.dumps({"error": str(error)}).encode())

    with ThreadingHTTPServer((args.host, args.port), Handler) as server:
        server.timeout = 0.08
        print(f"http://{args.host}:{server.server_port}/#{token}", flush=True)
        try:
            while True:
                server.handle_request()
                with state_lock:
                    try:
                        control.tick_manual()
                    except (OSError, RuntimeError) as error:
                        print(f"手动运动回读失败：{error}", flush=True)
                    if (
                        control.state.mode != "paused"
                        and time.monotonic() - last_seen > 4
                    ):
                        try:
                            state = control.command("pause", None)
                            record("foreground_timeout", state=state)
                        except (OSError, RuntimeError) as error:
                            print(f"暂停尚未确认：{error}", flush=True)
        finally:
            control.command("pause", None)


if __name__ == "__main__":
    main()
