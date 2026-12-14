"""Offline, phase-stratified BIT1 incidence and exact-position negative controls."""

import argparse
import gzip
import json
from collections import Counter
from pathlib import Path

from hardware_alarm_context import PHASE
from hardware_health import IDS, digest, interval, normalize

PHASES = (*PHASE.values(), "transition", "unknown")


def phase(a, b):
    x, y = (PHASE.get(r["posture_status"]) for r in (a, b))
    if not x or not y:
        return "unknown"
    return x if x == y else "transition"


def summarize(c):
    exposure = c["at_risk_us"]
    return {
        "coded_s": c["coded_us"] / 1e6,
        "at_risk_s": exposure / 1e6,
        "onsets": c["onsets"],
        "per_100s": round(c["onsets"] * 1e8 / exposure, 6) if exposure else None,
    }


def analyze(rows):
    """Accept only a canonical, deduplicated stream. Never bridge trace boundaries."""
    totals = [Counter() for _ in IDS]
    phases = [{k: Counter() for k in PHASES} for _ in IDS]
    seen, groups, events, controls = set(), Counter(), [], []
    prev = None
    for row in rows:
        r = normalize(row)
        key = tuple(r[k] for k in ("ns", "epoch", "seq", "sample_us"))
        source = row["source"]
        if not isinstance(source, str) or not source or key in seen:
            raise ValueError("Missing source or duplicate feedback")
        seen.add(key)
        groups[source] += 1
        r["source"] = source
        a, prev = prev, r
        if not r["enabled"]:
            continue
        dt = interval(a, r) if a and source == a["source"] else None
        linked = dt and a["enabled"]
        codes = r["servo_errors"]
        if linked:
            p = phase(a, r)
            old = a["servo_errors"]
            if (
                a["mask"] == r["mask"] == 32767
                and old is not None
                and codes is not None
                and not any(old)
                and not any(codes)
            ):
                controls.append((r, p))
        for i, total in enumerate(totals):
            valid = r["mask"] & (1 << i)
            high = valid and codes is not None and codes[i] & 2
            if not linked:
                total["unlinked_frames"] += 1
            elif not valid or not a["mask"] & (1 << i):
                total["mask_missing_us"] += dt
            elif old is None or codes is None:
                total["codes_missing_us"] += dt
            else:
                onset = high and not old[i] & 2
                for c in (total, phases[i][p]):
                    c["coded_us"] += dt
                    if not old[i] & 2:
                        c["at_risk_us"] += dt
                    if onset:
                        c["onsets"] += 1
                if onset:
                    events.append((r, i, p))
                continue
            if high:
                total["unresolved_high_frames"] += 1

    axes = []
    for i, c in enumerate(totals):
        axes.append(
            dict(
                id=IDS[i],
                **summarize(c),
                codes_missing_s=c["codes_missing_us"] / 1e6,
                mask_missing_s=c["mask_missing_us"] / 1e6,
                unlinked_frames=c["unlinked_frames"],
                unresolved_high_frames=c["unresolved_high_frames"],
                phases={p: summarize(count) for p, count in phases[i].items()},
            )
        )
    comparisons = []
    for event, i, p in events:
        # Exact archived degrees, no binning. Adjacent samples are correlated.
        matched = [
            (r["source"], q)
            for r, q in controls
            if r["source"] != event["source"]
            and r["angles"][i] == event["angles"][i]
            and r["targets"][i] == event["targets"][i]
        ]
        comparisons.append(
            {
                "id": IDS[i],
                "source": event["source"],
                "seq": event["seq"],
                "phase": p,
                "code": event["servo_errors"][i],
                "clean_frames": len(matched),
                "clean_groups": len({s for s, _ in matched}),
                "same_known_phase_frames": sum(q == p for _, q in matched)
                if p in PHASE.values()
                else None,
            }
        )
    return axes, comparisons, groups


def review(folder):
    health_data = (folder / "health.json").read_bytes()
    h = json.loads(health_data)
    if (
        h["schema"] != "duckfoundry.health/v1"
        or h["motor_ids"] != list(IDS)
        or [m["id"] for m in h["motors"]] != list(IDS)
    ):
        raise ValueError("Incompatible inventory")
    archive = (folder / "telemetry.jsonl.gz").read_bytes()
    axes, matches, groups = analyze(
        map(json.loads, gzip.decompress(archive).splitlines())
    )
    expected = Counter()
    for s in h["sources"]:
        expected[s["group"]] += s["added"]
    if groups != +expected or not groups:
        raise ValueError("Source counts differ from archive index")
    for axis, motor in zip(axes, h["motors"]):
        # hardware_health also excludes intervals lacking either reply.
        powered_s = round(axis["coded_s"] + axis["codes_missing_s"], 6)
        if (
            axis["coded_s"] != motor["coded_s"]
            or axis["onsets"] != motor["powered_bit1"]
            or powered_s != motor["powered_s"]
        ):
            raise ValueError("Alarm counts or coded exposure differ from archive index")
    for item in matches:
        (event,) = [
            e
            for e in h["events"]
            if e["source"] == item["source"]
            and e["seq"] == item["seq"]
            and e["motor"] == item["id"]
            and e["code"] == item["code"]
            and e["powered"]
        ]
        item.update(evidence=event["evidence"], history_match=event["history_match"])
        if event["evidence"] == "paired":
            if event["status"] != event["code"]:
                raise ValueError("Discordant paired evidence")
            item.update(status=event["status"], voltage_v=event["voltage_v"])
    return {
        "schema": "duckfoundry.bit1-review/v1",
        "device": h["device"],
        "archive_sha256": digest(archive),
        "health_sha256": digest(health_data),
        "groups": len(groups),
        "frames": sum(groups.values()),
        "axes": axes,
        "events": matches,
        "event_history_excluded": h["history"]["count"],
        "root_cause": None,
        "follows_physical_unit": None,
        "scope": "archived_feedback_only",
    }


def public_summary(report):
    """Export numeric observations by bus position, never trace or device metadata."""
    fields = (
        "id",
        "coded_s",
        "at_risk_s",
        "onsets",
        "per_100s",
        "codes_missing_s",
        "mask_missing_s",
        "unlinked_frames",
        "unresolved_high_frames",
    )
    axes = []
    for axis in report["axes"]:
        item = {name: axis[name] for name in fields}
        item["at_risk_s_by_phase"] = {p: axis["phases"][p]["at_risk_s"] for p in PHASES}
        axes.append(item)
    controls = [
        {
            k: e[k]
            for k in (
                "id",
                "phase",
                "clean_frames",
                "clean_groups",
                "same_known_phase_frames",
            )
        }
        for e in report["events"]
    ]
    return {
        "schema": "duckfoundry.bit1-control-summary/v1",
        "groups": report["groups"],
        "frames": report["frames"],
        "event_history_excluded": report["event_history_excluded"],
        "axes": axes,
        "cross_group_controls_per_onset": controls,
        "root_cause": None,
        "follows_physical_unit": None,
    }


def markdown(report):
    phases = Counter(e["phase"] for e in report["events"])
    rows = [
        "# 0x02 分阶段复核",
        "",
        f"可比较的新增报警共 {len(report['events'])} 次，其中 {phases['unknown']} 次缺少同步阶段，不能直接用起立和保持的次数比较风险。",
        "",
        (
            f"归档共 {report['groups']} 组、{report['frames']} 帧。单列的 {report['event_history_excluded']} 次事件摘录没有暴露分母，"
            f"其中与完整记录候选重合 {sum(x['history_match'] for x in report['events'])} 次，全部排除在本表之外。"
            "未并入单轴微动探针。总线地址无法追踪单颗实物，根因和是否跟随实物均未知。"
        ),
        "",
        (
            "只计同源、同纪元、序号相邻、板端间隔小于 75 ms、两端全局使能、该轴在线且有报警向量的区间。"
            "分母进一步要求前帧 BIT1 为零，分子只计该位由零转一。全局使能不能证明各轴实际承重。"
            "两端阶段不同单列，任一缺失归为未知。下表阶段栏为次数 / 有效秒，零次不能证明正常。"
        ),
        "",
        "|轴|起立|保持|缓降|落座|切换|未知|总计|每百秒|缺码秒|缺轴秒|无连续上力前帧数|起点不明的高位帧|",
        "|---|" + "---|" * 12,
    ]
    for a in report["axes"]:
        bins = [
            f"{c['onsets']}/{c['at_risk_s']:.3f}" for c in [*a["phases"].values(), a]
        ]
        rows.append(
            "|"
            + "|".join(
                map(
                    str,
                    [
                        a["id"],
                        *bins,
                        a["per_100s"],
                        a["codes_missing_s"],
                        a["mask_missing_s"],
                        a["unlinked_frames"],
                        a["unresolved_high_frames"],
                    ],
                )
            )
            + "|"
        )
    rows += [
        "",
        "## 跨轨迹对照",
        "",
        (
            "按报警帧本轴反馈角和目标角的归档值精确匹配，排除同一来源。对照要求连续两帧全轴在线、全局使能、所有报警码为零。"
            "帧间相关，全部来源组属于同一台机器。未知阶段不视为匹配。"
        ),
        "",
        "|轴|序号|阶段|其他来源无报警帧|来源组数|其中同一已知阶段帧|",
        "|---|---|---|---|---|---|",
    ]
    for e in report["events"]:
        same = e["same_known_phase_frames"]
        rows.append(
            f"|{e['id']}|{e['seq']}|{e['phase']}|{e['clean_frames']}|{e['clean_groups']}|{same if same is not None else '未知'}|"
        )
    n = sum(e["clean_frames"] > 0 for e in report["events"])
    rows += [
        "",
        (
            f"共有 {n} 次报警有跨来源反例。只对有反例的事件，可以排除仅凭本轴当帧两项记录值就必然报警的解释。"
            "真实角度、前序轨迹、载荷、磁场及温度未匹配。缺码区间、间断区间不能按正常计入，也不能用这些比率给舵机质量排名。"
        ),
    ]
    for e in report["events"]:
        if e["evidence"] == "paired":
            rows += [
                "",
                (
                    f"{e['id']} 号同一应答中 ERROR={e['code']}，寄存器 65={e['status']}，电压 {e['voltage_v']} V。"
                    "两字段一致削弱了仅由主机误读单字段造成报警的解释。它们共用应答和固件，仍需排查通信和采样间电源瞬态。"
                ),
            ]
    rows += [
        "",
        "## 下一次对照",
        "",
        "1. 先在卸力条件核实异常电压读数。对齐独立供电测量与各轴遥测，查清量程和供电来源。异常未解释前暂停带载实验。",
        (
            "2. 为实物、安装位、线束、供电通道分别编号，记录舵机和板端固件、校准、温度。预先固定工况与每组有效时长，静止和缓动分层。"
            "在受控台架同步记录舵机端电压波形、外部测角、总线原始应答及板端时间，保留首个异常前后记录。报警或保护触发立即停止，记录中断，不自动重试。"
        ),
        (
            "3. 由合格人员安排匹配同型号对照件，先固定工位和线束比较实物，再固定实物单独更换线束或工位。"
            "同一实物跨工位复现而对照件正常才支持实物相关，随通道迁移则优先查线束和供电。"
            "同步电压异常、原始应答与解码不一致分别提示电源、通信或解析路径。"
        ),
        (
            "4. 若外部测角稳定且供电和原始应答均已核实，向厂商核对 BIT1 判据和自清条件，另行控制固件版本。"
            "未复现、采样不足或变量同时更改均保持未知。任何台架结果均不能代替 M2 真机循环验收。"
        ),
    ]
    return "\n".join(rows) + "\n"


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("archive", type=Path)
    parser.add_argument("output", type=Path)
    parser.add_argument(
        "--public",
        action="store_true",
        help="Only write bit1-review-v1.json in the output directory. Refuse overwrite.",
    )
    args = parser.parse_args()
    report = review(args.archive)
    args.output.mkdir(parents=True, exist_ok=True)
    if args.public:
        with (args.output / "bit1-review-v1.json").open("x") as out:
            out.write(
                json.dumps(public_summary(report), indent=2, allow_nan=False) + "\n"
            )
        return
    (args.output / "review.json").write_text(
        json.dumps(report, indent=2, allow_nan=False) + "\n"
    )
    (args.output / "review.md").write_text(markdown(report))


if __name__ == "__main__":
    main()
