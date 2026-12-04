"""Run the visible/occluded ball experiment using Microduck's actual MJCF and sensors."""

import hashlib
import json
import subprocess
import sys
import time
import uuid
import xml.etree.ElementTree as ET
from datetime import datetime, timezone
from pathlib import Path

import mujoco
from PIL import Image
from report import write_report

ROOT = Path(__file__).resolve().parents[1]
RL = ROOT / "microduck_rl"
PACKAGE = RL / "src/mjlab_microduck"
sys.path.insert(0, str(PACKAGE / "sim"))
from camera import Camera
from tof import Tof


DEFAULT_LAYOUT = Path(__file__).with_name("scenes") / "wall-ball.xml"


def room(scene, layout=DEFAULT_LAYOUT):
    xml = ET.parse(scene)
    robot = ET.parse(scene.parent / xml.find("include").get("file"))
    robot.find("compiler").set("meshdir", str(scene.parent / "assets"))
    xml.getroot().remove(xml.find("include"))
    xml.getroot().extend(robot.getroot())
    scenery = ET.parse(layout).getroot()
    if scenery.tag != "worldbody":
        raise ValueError("场景布局须以 worldbody 为根节点")
    xml.find("worldbody").extend(scenery)
    return xml


def main():
    scene = PACKAGE / "robot/microduck/scene_backlash.xml"
    directory = ROOT / "runs" / uuid.uuid4().hex
    artifacts = directory / "artifacts"
    artifacts.mkdir(parents=True)
    summary = {
        "id": directory.name,
        "scenario": "ball-occlusion",
        "body": "MuJoCo",
        "start": datetime.now(timezone.utc).isoformat(),
        "seed": 0,
        "rl_commit": subprocess.check_output(
            ["git", "-C", RL, "rev-parse", "HEAD"], text=True
        ).strip(),
        "mujoco": mujoco.__version__,
        "policy": None,
        "status": "incomplete",
        "scenario_sha256": hashlib.sha256(Path(__file__).read_bytes()).hexdigest(),
    }

    def save():
        temporary = directory / "run.tmp"
        temporary.write_text(json.dumps(summary, indent=2))
        temporary.replace(directory / "run.json")

    save()
    print(directory, flush=True)
    try:
        xml = room(scene)
        model = mujoco.MjModel.from_xml_string(
            ET.tostring(xml.getroot(), encoding="unicode")
        )
        data = mujoco.MjData(model)
        camera = Camera(model, "head_camera")
        tof = Tof(model, model.site("tof").id)
        try:
            for label, x in [("visible", 0.38), ("occluded", 0.65)]:
                model.geom_pos[model.geom("test_ball").id, 0] = x
                mujoco.mj_resetDataKeyframe(model, data, model.key("STAND").id)
                mujoco.mj_forward(model, data)
                camera.renderer.update_scene(data, camera=camera.camera)
                rgb = camera.renderer.render()
                Image.fromarray(rgb).rotate(-90, expand=True).save(
                    artifacts / f"{label}.png"
                )
                red, green, blue = rgb.astype(float).transpose(2, 0, 1)
                pixels = int(((red > green + 50) & (blue > green + 50)).sum())
                distances, statuses = tof.frame(data)
                event = dict(
                    source="sim-head",
                    time_ns=time.monotonic_ns(),
                    checkpoint=label,
                    purple_pixels=pixels,
                    depth_mm=list(map(int, distances)),
                    depth_status=list(map(int, statuses)),
                    image=f"artifacts/{label}.png",
                )
                with (directory / "events.jsonl").open("a") as out:
                    print(json.dumps(event), file=out)
                if label == "occluded" and not all(
                    statuses[i] == 5 and 300 < distances[i] < 550 for i in (27, 28)
                ):
                    raise ValueError("遮挡时中央 ToF 区域未测到预期墙面")
                if (label == "visible" and pixels < 20) or (
                    label == "occluded" and pixels > 5
                ):
                    raise ValueError(f"{label}: unexpected purple pixel count {pixels}")
        finally:
            camera.renderer.close()
        summary["status"] = "passed"
    except Exception as error:
        summary.update(status="failed", error=str(error))
        raise
    finally:
        save()
        write_report(directory, summary)


if __name__ == "__main__":
    main()
