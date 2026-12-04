"""Single-process owner of mode requests. One foreground client at a time."""

import json
import socket
import time
import uuid
from dataclasses import asdict, dataclass


class Robot:
    def __init__(self, path):
        self.path = str(path)

    def call(self, method, params=None):
        ident = uuid.uuid4().hex
        request = dict(jsonrpc="2.0", id=ident, method=method, params=params or {})
        with socket.socket(socket.AF_UNIX) as link:
            link.settimeout(2)
            link.connect(self.path)
            link.sendall(json.dumps(request).encode() + b"\n")
            with link.makefile("rb") as reader:
                reply = json.loads(reader.readline(1024 * 1024))
        if reply.get("id") != ident or "result" not in reply:
            raise RuntimeError(f"{method}: {reply.get('error', 'invalid reply')}")
        return reply["result"]

    def telemetry(self, stopped=False):
        deadline = time.monotonic() + 2
        request = {
            "jsonrpc": "2.0",
            "id": 1,
            "method": "robot.subscribe",
            "params": {"hz": 10},
        }
        with socket.socket(socket.AF_UNIX) as link:
            link.settimeout(2)
            link.connect(self.path)
            link.sendall(json.dumps(request).encode() + b"\n")
            with link.makefile("rb") as stream:
                while time.monotonic() < deadline:
                    frame = json.loads(stream.readline(1024 * 1024))
                    if frame.get("method") != "robot.state":
                        continue
                    state = frame["params"]
                    movement = state["move"]
                    if stopped and (
                        state.get("autonomous")
                        or max(map(abs, movement["applied"])) >= 0.001
                    ):
                        continue
                    return {
                        "policy": state["policy"],
                        "fallen": state["safety"]["fallen"],
                        "applied": movement["applied"],
                        "source": movement.get("source"),
                        "autonomous": bool(state.get("autonomous")),
                        "t_ns": state.get("t_ns"),
                    }
        raise RuntimeError("执行状态尚未确认")


@dataclass
class State:
    mode: str = "paused"
    reason: str = "等待主人"
    generation: int = 0
    help: str = ""


MANUAL_MOVES = {
    "forward": (0.25, 0.0, "向前走"),
    "backward": (-0.45, 0.0, "向后退"),
    "left": (0.0, 1.8, "向左转"),
    "right": (0.0, -1.8, "向右转"),
}
HEAD_TARGETS = {
    "head_left": (0.38, 0.10, "我在向左看。"),
    "head_right": (-0.38, 0.10, "我在向右看。"),
    "head_up": (0.0, 0.38, "我抬起头了。"),
    "head_down": (0.0, -0.18, "我低下头了。"),
    "head_center": (0.0, 0.10, "我看向正前方。"),
}
BLOCKED = "无法确认通路，请检查前方或结束任务"


class Coordinator:
    def __init__(self, robot, help_file=None, manual_enabled=False):
        self.manual_enabled = manual_enabled
        self.manual_until = self.next_move = 0
        self.manual_twist = {}
        self.robot = robot
        self.help_file = help_file
        self.seen_help = None
        self.ack_file = help_file.with_name("getup-help.ack") if help_file else None
        if self.ack_file:
            try:
                self.seen_help = self.ack_file.read_text().strip()
            except FileNotFoundError:
                pass
        self.state = State()
        self.resume_mode = "observe"
        self.explore_started = 0

    def tick_manual(self):
        if self.state.mode != "manual":
            return
        now = time.monotonic()
        if now >= self.manual_until:
            self.command("pause", None)
            if not self.state.help:
                self.state.reason = "手动动作完成，已停稳"
        elif now >= self.next_move:
            self.robot.call("robot.move", self.manual_twist)
            self.next_move = now + 0.10

    def command(self, command, generation):
        if self.help_file is not None:
            try:
                incident = self.help_file.read_text().strip()
            except FileNotFoundError:
                incident = None
            if incident and incident != self.seen_help:
                self.robot.call("robot.autonomous", {"active": False})
                self.state.generation += 1
                self.state.mode = "paused"
                self.state.help = "起身失败，请将我扶到平地"
                self.state.reason = self.state.help
                self.seen_help = incident
        if command == "ack" and generation == self.state.generation and self.state.help:
            if self.seen_help and self.state.help == "起身失败，请将我扶到平地":
                temporary = self.ack_file.with_suffix(".ack.tmp")
                temporary.write_text(self.seen_help)
                temporary.replace(self.ack_file)
            self.state.help = ""
            self.state.reason = "主人已确认，等待明确恢复"
            self.state.generation += 1
            return asdict(self.state)
        if command == "status":
            if self.state.mode == "explore" and self.help_file:
                behavior = self.help_file.with_name("behavior")
                try:
                    fresh = behavior.stat().st_mtime_ns >= self.explore_started
                    reason = behavior.read_text().strip() if fresh else ""
                except FileNotFoundError:
                    reason = ""
                messages = {
                    "look_left": "前方有障碍，正在向左观察",
                    "look_right": "前方有障碍，正在向右观察",
                    "clear": "前方通畅，正在前进",
                    "depth_unknown": "等待有效深度",
                    "blocked": BLOCKED,
                    "finished": "本轮短程探索已结束",
                }
                if reason in ("finished", "blocked"):
                    self.command("pause", self.state.generation)
                    if reason == "blocked":
                        self.state.help = messages[reason]
                if reason in messages:
                    self.state.reason = messages[reason]
            return dict(asdict(self.state), telemetry=self.robot.telemetry())
        if command in HEAD_TARGETS and self.manual_enabled:
            if generation != self.state.generation:
                raise ValueError("状态已改变，请重新确认")
            if self.robot.telemetry()["fallen"]:
                raise ValueError("鸭子已跌倒，请先扶正")
            if self.state.mode == "explore":
                self.command("pause", self.state.generation)
            y, z, reply = HEAD_TARGETS[command]
            self.robot.call("robot.look", dict(x=0.42, y=y, z=z, neck_pitch=0.0))
            self.state.generation += 1
            return dict(asdict(self.state), reply=reply)
        if command in MANUAL_MOVES and self.manual_enabled:
            if generation != self.state.generation:
                raise ValueError("状态已改变，请重新确认")
            escaping = self.state.help == BLOCKED and command != "forward"
            if self.state.help and not escaping:
                raise ValueError(self.state.help)
            if self.robot.telemetry()["fallen"]:
                raise ValueError("鸭子已跌倒，请先扶正")
            self.robot.call("robot.autonomous", {"active": False})
            vx, yaw, reason = MANUAL_MOVES[command]
            self.manual_twist = dict(vx=vx, vy=0, vyaw=yaw)
            self.robot.call("robot.move", self.manual_twist)
            self.manual_until = time.monotonic() + (0.65 if yaw else 1.35)
            self.next_move = time.monotonic() + 0.10
            self.state = State("manual", reason, self.state.generation + 1)
            return asdict(self.state)
        if command not in ("pause", "resume", "observe", "explore"):
            raise ValueError("无法识别指令")
        if command != "pause" and generation != self.state.generation:
            raise ValueError("状态已改变，请重新确认")
        mode = {"pause": "paused", "resume": self.resume_mode}.get(command, command)
        if command == "resume" and self.state.mode != "paused":
            raise ValueError("当前未暂停")
        if self.state.help and mode != "paused":
            raise ValueError("请先检查并确认求助")
        self.state.generation += 1
        self.state.mode = "pending"
        self.state.reason = "等待设备确认"
        if mode == "explore":
            self.explore_started = time.time_ns()
        self.robot.call("robot.autonomous", {"active": mode == "explore"})
        if mode != "explore":
            self.robot.call("robot.move", {"vx": 0, "vy": 0, "vyaw": 0})
        if bool(self.robot.call("robot.mode").get("autonomous")) != (mode == "explore"):
            raise RuntimeError("设备自主开关与请求不一致")
        if mode == "observe":
            self.robot.call("robot.look", {"x": 0.5, "y": 0.15, "z": 0.12})
        self.robot.telemetry(stopped=mode != "explore")
        self.state.mode = mode
        self.state.reason = {
            "paused": "自主开关已关闭，已发零速度意图",
            "observe": "原地观察",
            "explore": "自主探索已开启",
        }[mode]
        if mode != "paused":
            self.resume_mode = mode
        return asdict(self.state)
