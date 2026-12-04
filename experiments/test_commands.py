"""Regression for the command protocol, using a Unix-socket robotd double."""

import json
import subprocess
import urllib.request
import urllib.error
import socketserver
import sys
import tempfile
import threading
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "control"))
from coordinator import Coordinator, Robot


class Daemon(socketserver.StreamRequestHandler):
    def handle(self):
        request = json.loads(self.rfile.readline())
        method = request["method"]
        self.server.methods.append(method)
        if method == "robot.autonomous":
            self.server.active = request["params"]["active"]
        result = (
            {"autonomous": self.server.active}
            if method == "robot.mode"
            else {"accepted": True}
        )
        reply = dict(jsonrpc="2.0", id=request["id"], result=result)
        self.wfile.write(json.dumps(reply).encode() + b"\n")

        if method == "robot.subscribe":
            state = {
                "move": {"applied": [0, 0, 0]},
                "policy": "walk",
                "safety": {"fallen": False},
                "autonomous": self.server.active,
            }
            self.wfile.write(
                json.dumps({"method": "robot.state", "params": state}).encode() + b"\n"
            )


class InterruptTest(unittest.TestCase):
    def test_service_restart_rejects_previous_page(self):
        with tempfile.TemporaryDirectory(dir="/tmp") as folder:
            path = str(Path(folder) / "robot.sock")
            with socketserver.UnixStreamServer(path, Daemon) as daemon:
                daemon.active = False
                daemon.methods = []
                thread = threading.Thread(target=daemon.serve_forever)
                thread.start()

                def start():
                    proc = subprocess.Popen(
                        [
                            sys.executable,
                            str(
                                Path(__file__).resolve().parents[1]
                                / "control/server.py"
                            ),
                            "--socket",
                            path,
                            "--autod-state",
                            folder,
                            "--port",
                            "0",
                        ],
                        stdout=subprocess.PIPE,
                        stderr=subprocess.DEVNULL,
                        text=True,
                    )
                    url, sep, token = proc.stdout.readline().strip().partition("/#")
                    self.assertTrue(sep)
                    return proc, url, token

                def send(url, token, command, generation):
                    req = urllib.request.Request(
                        url + "/command",
                        data=json.dumps(
                            {"command": command, "generation": generation}
                        ).encode(),
                        headers={"Authorization": "Bearer " + token},
                    )
                    with urllib.request.urlopen(req, timeout=3) as res:
                        return json.load(res)

                proc = None
                try:
                    proc, url, old_token = start()
                    current = send(url, old_token, "status", None)
                    send(url, old_token, "explore", current["generation"])
                    self.assertTrue(daemon.active)
                    proc.terminate()
                    proc.wait(timeout=4)
                    proc.stdout.close()
                    proc, url, new_token = start()
                    self.assertFalse(daemon.active)
                    current = send(url, new_token, "status", None)
                    with self.assertRaises(urllib.error.HTTPError) as refused:
                        send(url, old_token, "resume", current["generation"])
                    self.assertEqual(refused.exception.code, 403)
                    self.assertFalse(daemon.active)
                finally:
                    if proc:
                        proc.terminate()
                        proc.wait(timeout=4)
                        proc.stdout.close()
                    daemon.shutdown()
                    thread.join()

    def test_interrupt_reconnect_and_help(self):
        with tempfile.TemporaryDirectory(dir="/tmp") as folder:
            path = str(Path(folder) / "robot.sock")
            help_file = Path(folder) / "getup-help"
            with socketserver.UnixStreamServer(path, Daemon) as server:
                server.active = False
                server.methods = []
                thread = threading.Thread(target=server.serve_forever)
                thread.start()
                try:
                    control = Coordinator(Robot(path), help_file)
                    explore = control.command("explore", 0)
                    self.assertTrue(server.active)
                    paused = control.command("pause", explore["generation"])
                    self.assertFalse(server.active)
                    with self.assertRaises(ValueError):
                        control.command("resume", explore["generation"])
                    self.assertEqual(
                        control.command("status", None)["mode"], paused["mode"]
                    )
                    control.command("resume", paused["generation"])
                    self.assertTrue(server.active)
                    help_file.write_text("42")
                    help_state = control.command("status", None)
                    self.assertTrue(help_state["help"])
                    self.assertFalse(server.active)
                    self.assertEqual(control.command("status", None), help_state)
                    with self.assertRaises(ValueError):
                        control.command("resume", help_state["generation"])
                    ack = control.command("ack", help_state["generation"])
                    self.assertFalse(server.active)
                    control.command("observe", ack["generation"])
                    self.assertIn("robot.look", server.methods)
                    restarted = Coordinator(Robot(path), help_file)
                    self.assertEqual(restarted.command("status", None)["help"], "")
                    help_file.write_text("43")
                    self.assertTrue(restarted.command("status", None)["help"])
                    self.assertFalse(server.active)
                finally:
                    server.shutdown()
                    thread.join()


if __name__ == "__main__":
    unittest.main()
