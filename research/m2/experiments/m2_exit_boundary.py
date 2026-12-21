"""Pin controller sources, compile the offline gate and compare the final check."""

import hashlib
import json
import os
import subprocess
import tempfile
from pathlib import Path

from m2_host_timing import change, require

DATA = Path(__file__).resolve().parents[1] / "runs/m2-goal-p1restart-20261220"
PINS = {
    "m2_exit_policy.h": "b5a07e2f0aca835112b92038e4a656dcb717db1af52a5f9752e71146e44901a9",
    "m2_exit_session.h": "6a7be8d31b88d9ffd7edaeb6b21c32db4f97e389fa7128ce8fcc43e4b8c9d487",
    "m2_local_session.h": "caff0a4a778ea4fa785db8905fc19767eb304dec422c057c1bf648c10007cc78",
    "m2_local_cycle.h": "eb19fb84b4c918022c912e57bb4fe229c5a3159d979ef12c9188e39e62825429",
    "m2_local_entry.h": "8d50b5777747a590c7e2752e82f3c1c2bca913f16d99be9d839db5c7b71daf98",
    "m2_local_data.h": "923f25f3bad95d53ebd08f665a87aed48d95df8aadbb22a811a017dd5978af15",
    "m2_local_skill.h": "e3de780da2ac69974e6127626c26ae7099acb44da0d6b9439422bf6d6cd35b12",
    "m2_exit_selftest.h": "0762dcf4b2b043c3ad5597bbe59fbaf8132accb85220f3613a901422dc5f89bf",
    "verify_m2_exit.cpp": "2c51d4e3b62de0831ff36bf9304ae794bf04838114bfe03383682cc18404b930",
    "verify_m2_exit_gate.cpp": "f4609d38ceae66f7bdf46e60a6914112a66e98f1eebaf43d80f3f891f456d457",
}


def candidate(source):
    # Confirm only after all common commit-time checks, including power and deadline.
    block = """    if(state==Decision::RejectedOff){
      if(x.stage!=Stage::Check || !x.lowDwell || x.offMask!=0x7fffu || x.restoredMask!=0x3fffu)
        return trip(Cause::Confirmation,x);
      return state;
    }
"""
    end = "    return state;\n  }\n};"
    return change(
        change(source, block, ""), end, block.replace("      return state;\n", "") + end
    )


def compare(policy):
    out = {}
    with tempfile.TemporaryDirectory() as folder:
        work = Path(folder)
        for name, digest in PINS.items():
            root = policy.parent
            if name in ("m2_local_data.h", "m2_local_skill.h"):
                root = DATA
            if name.endswith(".cpp"):
                root = root.parent
            data = (policy if name == "m2_exit_policy.h" else root / name).read_bytes()
            require(hashlib.sha256(data).hexdigest() == digest, name)
            (work / name).write_bytes(data)
        h = work / "m2_exit_policy.h"
        for version in ("base", "candidate"):
            if version == "candidate":
                h.write_text(candidate(h.read_text()))
            result = {}
            for cpp in (
                work / "verify_m2_exit.cpp",
                work / "verify_m2_exit_gate.cpp",
                Path(__file__).with_suffix(".cpp").resolve(),
            ):
                subprocess.run(
                    [
                        os.getenv("CXX", "c++"),
                        "-std=c++17",
                        "-DM2_OFFLINE_REPLAY",
                        "-I",
                        folder,
                        str(cpp),
                        "-o",
                        "test",
                    ],
                    cwd=work,
                    check=True,
                )
                raw = subprocess.check_output(["./test"], cwd=work, text=True)
                if cpp.parent == work:
                    result[cpp.stem] = raw.strip()
                else:
                    for key in ("case", "final"):
                        result[key] = [
                            list(map(int, line.split()[1:]))
                            for line in raw.splitlines()
                            if line.startswith(key + " ")
                        ]
            out[version] = result
    return out


if __name__ == "__main__":
    print(json.dumps(compare(Path(os.environ["M2_EXIT_POLICY"]))))
