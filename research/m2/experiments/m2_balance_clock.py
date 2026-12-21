"""Instrument a disposable copy of the historical stabilizer, observation only."""

import json
from collections import Counter

from m2_imu_phase import replay
from m2_settling import require


def instrument(source):
    for before, after in (
        (
            "struct Stabilizer {",
            """struct Stabilizer {
  m2clock::Observer clock{};""",
        ),
        (
            "bool update(int timeMs,int stamp,V g,V w,const int16_t* q,bool fade,const int* trim){",
            """bool update(uint32_t controlUs,uint32_t imuUs,V g,V w,const int16_t* q,bool fade,const int* trim){
    int timeMs=controlUs/1000, stamp=imuUs/1000;
    observation=clock.observe(controlUs,imuUs);
    called=true;
    controlMs=prev<0 ? 0 : timeMs-prev;
    imuMs=prev<0 ? 0 : stamp-prevIMU;""",
        ),
        (
            "balance.update((elapsed+age)/1000,(f.imu-origin)/1000,",
            "balance.update(elapsed+age,f.imu-origin,",
        ),
    ):
        require(source.count(before) == 1, "unexpected stabilizer revision")
        source = source.replace(before, after)
    return source


def collect():
    for name, rows, lines in replay(precision=True):
        by_seq = {r["seq"]: r for r in rows}
        for line in lines:
            (seq, branch, prior, control, imu, age, dt, di, mask, error, output) = map(
                int, line.split()
            )
            current = by_seq[seq]
            require(age == (current["sample_us"] - current["imu_us"]) % 2**32, "age")
            if prior:
                last = by_seq[seq - 1 - branch]
                require(
                    (control, imu)
                    == tuple(
                        (current[k] - last[k]) % 2**32 for k in ("sample_us", "imu_us")
                    ),
                    "missed update",
                )
                require(
                    all(
                        abs(us - ms * 1000) < 1000
                        for us, ms in [(control, dt), (imu, di)]
                    ),
                    "rounding",
                )
            else:
                require(not any((control, imu, dt, di)), "reset")
            expected = (
                int(prior and not 0 < control <= 20000)
                + 2 * int(prior and not 0 < imu <= 20000)
                + 4 * int(age > 20000)
            )
            require(mask == expected, "observer")
            yield {
                "name": name,
                "seq": seq,
                "branch": branch,
                "prior": prior,
                "control": control,
                "imu": imu,
                "age": age,
                "dt": dt,
                "di": di,
                "mask": mask,
                "error": error,
                "output": output,
            }


def summary(rows):
    stats = Counter()
    for row in rows:
        group = "repeat" if row["branch"] else "baseline"
        stats[group] += 1
        if not row["prior"]:
            stats[group + "_first"] += 1
        if row["error"]:
            stats[group + "_error"] += 1
        elif row["mask"]:
            stats[group + "_extra"] += 1
            stats[group + "_mask_" + str(row["mask"])] += 1
            stats[group + "_max_us"] = max(
                stats[group + "_max_us"], row["control"], row["imu"]
            )
        else:
            stats[group + "_clear"] += 1
    return stats


if __name__ == "__main__":
    print(json.dumps(summary(collect()), indent=2))
