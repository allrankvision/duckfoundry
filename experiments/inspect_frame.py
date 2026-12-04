"""Recognize candidate people/pets or compare two observations with a local VLM."""

import argparse
import json
from pathlib import Path

from mlx_vlm import apply_chat_template, generate, load

ROOT = Path(__file__).resolve().parents[1]


DEFAULT_MODEL = "Qwen3-VL-4B-Instruct-4bit"


ACTIONS = {
    "vision",
    "chat",
    "clarify",
    "status",
    "pause",
    "resume",
    "observe",
    "explore",
    "forward",
    "backward",
    "left",
    "right",
    "head_up",
    "head_down",
    "head_left",
    "head_right",
    "head_center",
    "ack",
}


def inspect(
    image, reference=None, question=None, model_name=DEFAULT_MODEL, dialogue=None
):
    model, processor = load(str(ROOT / "models" / model_name))
    images = [str(reference), str(image)] if reference else [str(image)]
    detection_prompt = (
        "The last image is the robot's current view. Report clearly visible human beings "
        "and domestic cats or dogs. A robot or a toy is not an animal. "
        "Reply with a single JSON object with booleans person, pet, new_object. "
        "new_object is true only for an object newly present compared to the first image "
        "when two images are supplied. Set uncertain fields to false."
    )
    if dialogue:
        prompt_text = (
            "你是机器鸭的对话接口。最后一句是用户当前说的话。照片来自此刻的鸭眼。"
            "结合上下文理解自然语言。只输出一个 JSON 对象，形如 "
            '{"action":"vision","answer":"简短中文回答"}。'
            "action 只能是以下之一：" + ", ".join(sorted(ACTIONS)) + "。"
            "请求观察、描述环境、辨认目标或其位置用 vision，answer 仅描述照片中可见的东西，不确定就说看不清。"
            "状态或为何停止用 status。明确要求走一小段或转身体用 forward/backward/left/right；"
            "只转头看某方向用 head_left/head_right/head_up/head_down/head_center。"
            "继续上次任务 resume，暂停或要求不动 pause，持续原地观察 observe，自主短程探索 explore。"
            "只有明确确认求助才用 ack。不要执行否定、引用或假设中的动作。"
            "多个顺序动作、方向不明或无法执行的动作请用 clarify 并问一句具体的问题。"
            "闲聊和能力问题用 chat。动作是否完成由设备报告，不要捏造。\n" + dialogue
        )
    elif question:
        images = [str(image)]
        prompt_text = (
            "这是机器鸭摄像头的一张照片。仅根据这张图，用简短中文回答。"
            "描述看得见的颜色、形状和画面方位。看不清就说看不清。"
            "不要推测遮挡物后面的物体、精确距离或动作。问题：" + question
        )
    else:
        prompt_text = detection_prompt
    prompt = apply_chat_template(
        processor, model.config, prompt_text, num_images=len(images)
    )
    result = generate(
        model, processor, prompt, image=images, max_tokens=100, verbose=False
    )
    if dialogue:
        raw = result.text.strip()
        choice = json.loads(raw[raw.index("{") : raw.rindex("}") + 1])
        if choice.get("action") not in ACTIONS or not isinstance(
            choice.get("answer"), str
        ):
            raise ValueError("无法确定意图，请换一种说法")
        return {"action": choice["action"], "answer": choice["answer"][:400]}
    if question:
        answer = result.text.strip()
        if not answer:
            raise ValueError("模型未返回描述")
        return {"answer": answer}
    start, end = result.text.find("{"), result.text.rfind("}")
    fields = json.loads(result.text[start : end + 1])
    if any(
        type(fields.get(key)) is not bool for key in ("person", "pet", "new_object")
    ):
        raise ValueError("模型输出缺少有效字段")
    return {key: fields[key] for key in ("person", "pet", "new_object")}


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("image", type=Path)
    parser.add_argument("--reference", type=Path)
    parser.add_argument("--question")
    parser.add_argument("--model", default=DEFAULT_MODEL)
    parser.add_argument("--dialogue")
    args = parser.parse_args()
    print(
        json.dumps(
            inspect(
                args.image, args.reference, args.question, args.model, args.dialogue
            )
        )
    )
