"""Launch a local duck and run the interrupt scenario, or serve the phone UI."""

import argparse
import contextlib
import hashlib
import json
import os
import socket
import signal
import subprocess
import sys
import tempfile
import time
import urllib.error
import urllib.request
import uuid
from pathlib import Path

from report import write_report
from scene_observation import DEFAULT_LAYOUT, PACKAGE, RL, ROOT, room

sys.path.insert(0, str(ROOT / "control"))
from coordinator import Robot


def wait_for(check, process):
    deadline = time.monotonic() + 20
    while time.monotonic() < deadline:
        if process.poll() is not None:
            raise RuntimeError(f"进程提前退出 {process.args[0]}")
        if check():
            return
        time.sleep(0.05)
    raise TimeoutError("服务启动超时")


def run(
    phone=False,
    host="127.0.0.1",
    vision_python=None,
    clear=False,
    layout=None,
    phone_port=8088,
):
    if layout is None:
        layout = (
            DEFAULT_LAYOUT.with_name("approach-wall.xml")
            if phone and not clear
            else DEFAULT_LAYOUT
        )
    directory = ROOT / "runs" / uuid.uuid4().hex
    directory.mkdir(parents=True)
    print(directory, flush=True)
    summary = dict(
        scenario="clear-path" if clear else "interrupt",
        body="MuJoCo",
        status="incomplete",
        policy="velstand",
        source="phone" if phone else "replay",
    )
    summary.update(
        id=directory.name,
        start_unix=time.time(),
        policy_revision="236d1835b03ac7b45d962efbf2fe3a6940206112",
    )
    for name in ("microduck", "microduck_rl"):
        repo = ROOT / name
        summary[name] = subprocess.check_output(
            ["git", "-C", repo, "rev-parse", "HEAD"], text=True
        ).strip()
        changes = subprocess.check_output(["git", "-C", repo, "diff", "HEAD"])
        if changes:
            (directory / (name + ".patch")).write_bytes(changes)
    summary["runner_sha256"] = hashlib.sha256(Path(__file__).read_bytes()).hexdigest()
    meta = directory / "run.json"
    meta.write_text(json.dumps(summary))

    def record(kind, **data):
        with (directory / "events.jsonl").open("a") as out:
            print(
                json.dumps(
                    dict(time_ns=time.monotonic_ns(), event=kind, **data),
                    ensure_ascii=False,
                ),
                file=out,
            )

    try:
        with contextlib.ExitStack() as stack:
            tmp = Path(stack.enter_context(tempfile.TemporaryDirectory(dir="/tmp")))
            sock = tmp / "robot.sock"
            tof = tmp / "tof.sock"
            model = room(PACKAGE / "robot/microduck/scene_backlash.xml", layout)
            if clear:
                for name in ("test_wall", "test_ball"):
                    geom = model.find(f".//geom[@name='{name}']")
                    geom.set("pos", "3 2 .25")
            model.write(directory / "room.xml")
            ort = next(
                Path(sys.prefix).glob(
                    "lib/python*/site-packages/onnxruntime/capi/libonnxruntime.*"
                )
            )
            env = dict(
                os.environ,
                PYTHONPATH=str(RL / "src"),
                DUCK_RUNTIME_DIR=str(tmp),
                ORT_DYLIB_PATH=str(ort),
                RUST_LOG="info",
            )
            policy = ROOT / ".tools/policies/velstand.onnx"
            if not policy.exists():
                raise FileNotFoundError(policy)
            config = tmp / "robotd.toml"
            skills = {
                "sitstand": "alpha_sitstand",
                "ground_pick": "alpha_ground_pick",
                "kick_left": "ball_kick_left",
                "kick_right": "ball_kick_right",
                "roulade": "roulade",
            }
            config.write_text(
                f'[policy]\nenabled=true\nwalk="{policy}"\nstand="none"\n'
                + "".join(
                    f'{slot}="{policy.parent / (name + ".onnx")}"\n'
                    for slot, name in skills.items()
                )
            )

            def start(name, cmd):
                log = stack.enter_context((directory / (name + ".log")).open("w"))
                process = subprocess.Popen(cmd, env=env, stdout=log, stderr=log)

                def stop():
                    if process.poll() is None:
                        process.terminate()
                        try:
                            process.wait(timeout=4)
                        except subprocess.TimeoutExpired:
                            process.kill()
                            process.wait()

                stack.callback(stop)
                return process

            with socket.socket() as probe:
                probe.bind(("127.0.0.1", 0))
                port = probe.getsockname()[1]
            address = f"127.0.0.1:{port}"
            preview = ["--preview-dir", str(tmp)] if phone else []
            body = start(
                "body",
                [
                    sys.executable,
                    "-u",
                    *(
                        [ROOT / "experiments/fall_fixture.py"]
                        if not phone
                        else ["-m", "mjlab_microduck.sim.body_server"]
                    ),
                    "--headless",
                    "--scene",
                    directory / "room.xml",
                    "--port",
                    str(port),
                ]
                + preview
                + (
                    ["--cameras", "a", "--frame-port", str(port + 1)]
                    if phone or vision_python
                    else []
                ),
            )

            def body_ready():
                with socket.socket() as client:
                    return client.connect_ex(("127.0.0.1", port)) == 0

            wait_for(body_ready, body)
            bins = ROOT / "microduck/target/debug"
            depth = start("tofd", [bins / "tofd", "--sim", address, "--socket", tof])
            wait_for(tof.exists, depth)
            daemon = start(
                "robotd",
                [
                    bins / "robotd",
                    "--sim",
                    address,
                    "--socket",
                    sock,
                    "--params",
                    config,
                ],
            )
            wait_for(sock.exists, daemon)
            robot = Robot(sock)
            robot.call("robot.enable", {"on": True})
            for _ in range(100):
                initial = robot.telemetry()
                if initial["policy"] in ("walk", "stand") and not initial["fallen"]:
                    break
                time.sleep(0.1)
            else:
                raise RuntimeError(f"运动策略未就绪 {initial}")
            record("policy_ready", telemetry=initial)
            start(
                "autod",
                [
                    bins / "autod",
                    "--short-explore",
                    "--socket",
                    sock,
                    "--tof-socket",
                    tof,
                    "--config",
                    config,
                    "--state-dir",
                    tmp,
                ],
            )
            endpoint = [
                sys.executable,
                ROOT / "control/server.py",
                "--socket",
                sock,
                "--autod-state",
                tmp,
                "--host",
                host,
                "--events",
                directory / "events.jsonl",
            ]
            if phone or vision_python:
                endpoint += ["--frame-port", str(port + 1)]
            if vision_python:
                endpoint += ["--vision-python", vision_python]
            if phone:
                endpoint += [
                    "--port",
                    str(phone_port),
                    "--body-port",
                    str(port),
                    *preview,
                ]
                print("按 Ctrl+C 结束本轮交互实验。", flush=True)
                try:
                    subprocess.run(endpoint, check=True)
                except KeyboardInterrupt:
                    record("operator_closed")
                except subprocess.CalledProcessError as error:
                    if error.returncode not in (-signal.SIGINT, -signal.SIGTERM):
                        raise
                    record("operator_closed")

            else:
                http = subprocess.Popen(
                    endpoint + ["--port", "0"],
                    stdout=subprocess.PIPE,
                    text=True,
                    stderr=stack.enter_context((directory / "http.log").open("w")),
                )
                stack.callback(
                    lambda: (
                        (http.terminate(), http.wait()) if http.poll() is None else None
                    )
                )
                url, separator, token = http.stdout.readline().strip().partition("/#")
                if not separator:
                    raise RuntimeError("手机入口未启动")
                with urllib.request.urlopen(url, timeout=3) as response:
                    if "Microduck" not in response.read().decode():
                        raise ValueError("控制页无法加载")

                def send(command, generation):
                    body = json.dumps(
                        dict(command=command, generation=generation)
                    ).encode()
                    req = urllib.request.Request(
                        url + "/command",
                        data=body,
                        headers={
                            "Authorization": "Bearer " + token,
                            "Content-Type": "application/json",
                        },
                    )
                    return json.load(urllib.request.urlopen(req, timeout=5))

                generation = send("status", None)["generation"]
                if vision_python:
                    req = urllib.request.Request(
                        url + "/frame", headers={"Authorization": "Bearer " + token}
                    )
                    artifacts = directory / "artifacts"
                    artifacts.mkdir()
                    (artifacts / "head.jpg").write_bytes(
                        urllib.request.urlopen(req, timeout=5).read()
                    )
                    send("inspect", generation)
                    for _ in range(60):
                        observation = send("status", None)
                        if observation["observation"] is not None:
                            break
                        time.sleep(0.5)
                    else:
                        raise RuntimeError("视觉结果超时")
                mode = "paused"

                def position():
                    with socket.create_connection(
                        ("127.0.0.1", port), timeout=2
                    ) as link:
                        link.sendall(b'{"op":"read"}\n')
                        with link.makefile("rb") as reader:
                            return json.loads(reader.readline())["trunk"]

                start_pose = position()
                for command in ("observe", "explore", "status", "pause", "status"):
                    if command == "status" and mode == "explore":
                        expected = ("clear",) if clear else ("look_right", "look_left")
                        wait_for(
                            lambda: (
                                (tmp / "behavior").exists()
                                and (tmp / "behavior").read_text()
                                in (*expected, "blocked", "finished")
                            ),
                            daemon,
                        )
                        reason = (tmp / "behavior").read_text()
                        record("autod_observation", reason=reason)
                        if reason not in expected:
                            raise AssertionError(f"应观察到前方障碍，得到 {reason}")
                    result = send(command, generation)
                    generation, mode = result["generation"], result["mode"]
                    record(command, result=result, trunk=position())
                    if clear and command == "status" and mode == "explore":
                        # Let several gait cycles finish before measuring translation.
                        for _ in range(8):
                            time.sleep(0.5)
                            send("status", generation)
                        if result["telemetry"]["applied"][0] <= 0:
                            raise AssertionError("通路畅通时未观察到前进意图")
                    time.sleep(0.5)
                end_pose = position()
                displacement = (
                    sum((v - u) ** 2 for u, v in zip(start_pose[:2], end_pose[:2]))
                    ** 0.5
                )
                record("sim_displacement", meters=displacement)
                if clear and end_pose[0] - start_pose[0] < 0.03:
                    raise AssertionError(f"通路实验机身位移不足 {displacement:.4f} m")
                stale = generation - 1
                try:
                    send("resume", stale)
                except urllib.error.HTTPError as error:
                    if error.code != 409:
                        raise
                    record("stale_resume_rejected")
                else:
                    raise AssertionError("过期恢复指令被接受")
                final = send("status", None)
                if (
                    final["telemetry"]["autonomous"]
                    or max(map(abs, final["telemetry"]["applied"])) >= 0.001
                ):
                    raise AssertionError(final)
                # Exercise the foreground lease and recovery notification consumer through HTTP.
                send("resume", generation)
                time.sleep(5)
                after_loss = send("status", None)
                if after_loss["mode"] != "paused":
                    raise AssertionError("前台失联后仍未暂停")
                send("resume", after_loss["generation"])
                (tmp / "inject-side-down").touch()
                record("inject_side_down_imu")
                for _ in range(80):
                    alert = send("status", None)
                    if alert["help"]:
                        break
                    time.sleep(0.25)
                if "起身失败" not in alert["help"]:
                    raise AssertionError(f"未收到实际恢复逻辑发出的求助 {alert}")
                repeated = send("status", None)
                if not alert["help"] or repeated["generation"] != alert["generation"]:
                    raise AssertionError("注入的恢复失败未产生唯一求助")
                confirmation = send("ack", alert["generation"])
                if confirmation["mode"] != "paused" or confirmation["help"]:
                    raise AssertionError("确认求助后应保持暂停")
                record("help_acknowledged", trigger="simulated_imu", state=confirmation)
            summary["status"] = "closed" if phone else "passed"
    except Exception as error:
        summary.update(status="failed", error=str(error))
        raise
    finally:
        meta.write_text(json.dumps(summary, indent=2, ensure_ascii=False))
        write_report(directory, summary)


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--phone-port", type=int, default=8088)
    parser.add_argument("--phone", action="store_true")
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--vision-python", type=Path)
    parser.add_argument("--clear", action="store_true")
    parser.add_argument("--layout", type=Path, help="MJCF worldbody 布局")
    args = parser.parse_args()
    run(
        args.phone,
        args.host,
        args.vision_python,
        args.clear,
        args.layout,
        args.phone_port,
    )
