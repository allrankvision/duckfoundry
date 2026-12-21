"""Host-only rt02 comparison. The executable emits aggregate counts only."""
import ast
import hashlib
import json
from pathlib import Path
import subprocess
import tempfile

from m2_tx_review import checked, extract

HERE = Path(__file__).resolve().parent
SKETCH = HERE.parent / 'runs/m2-controller-20261219-p0-rt02/probe01/sketch'
INPUTS = {
    'scs_bus.h': '0ff2d7953d6a85939ab0900a3332369ad25836d91d239ba3f4397f68ea7e3ff5',
    'duck_config.h': 'd533b5033f286848dfd5ce99b551ef2d0f53c38b956331729c7e6c7027756f4f',
    'measured_seat_rise.h': '6c9c0166d981debd0685f48e22af8352c4fc82af0655ddcff8d066902e92ae17',
    'measured_seat_table.h': '549b0f702576541edbf88a0d2b929b2481423830e5c95ff36f0c56c8ba0e6c05',
}


SAMPLE_SHA = 'f3e2f8e7048b2971fcc7615b632e4d5ab12d4d7255d6d4bdd05854e8be048b9e'


def compare_sample(cpp, sample):
    """Only parse the optional historical constant. Never import the patcher."""
    if not sample.exists():
        return {}
    tree = ast.parse(checked(sample, SAMPLE_SHA))
    samples = [ast.literal_eval(node.value) for node in tree.body
               if isinstance(node, ast.Assign) and any(
                   isinstance(t, ast.Name) and t.id == 'SYNC' for t in node.targets)]
    candidate = extract(cpp.read_text(), 'static void shortGoal()', '\n}') + '\n}'
    if samples != [candidate.replace('shortGoal', 'syncWriteGoalsFromDesPos')]:
        raise ValueError('offline candidate differs from historical SYNC')
    return {sample.name: SAMPLE_SHA}


def run():
    with tempfile.TemporaryDirectory() as tmp:
        folder = Path(tmp)
        for name, digest in INPUTS.items():
            (folder / name).write_text(checked(SKETCH / name, digest))
        bus = (folder / 'scs_bus.h').read_text()
        cfg = (folder / 'duck_config.h').read_text()
        (folder / 'config.inc').write_text(extract(cfg, 'static const uint8_t NUM_MOTORS', '// UNO Q hardware'))
        (folder / 'encoders.inc').write_text(
            extract(bus, 'static void packWordLE', 'static int16_t hostWord')
            + extract(bus, 'static uint16_t satPos', 'static void scsWriteByte')
            + extract(bus, 'static void syncWriteGoalsFromDesPos', 'static void sendMotorDesPos')
            + extract(bus, 'static void readAllRegisters', 'static void applyMotorFb')
        )
        exe = folder / 'compare'
        cpp = Path(__file__).with_suffix('.cpp')
        sample = compare_sample(cpp, HERE / 'm2_position_scope.py')
        subprocess.run(['clang++', '-std=c++17', '-DM2_OFFLINE_REPLAY', '-I', folder,
                        '-fsanitize=address,undefined', '-fno-sanitize-recover=all',
                        cpp, '-o', exe], check=True)
        stats = json.loads(subprocess.check_output([exe], timeout=30))
        stats['optional_sample_matched'] = bool(sample)
        stats['sha256'] = {**INPUTS, **sample, **{
            p.name: hashlib.sha256(p.read_bytes()).hexdigest()
            for p in [cpp, Path(__file__), HERE / 'm2_tx_review.py']
        }}
        return stats


if __name__ == '__main__':
    print(json.dumps(run(), indent=2))
