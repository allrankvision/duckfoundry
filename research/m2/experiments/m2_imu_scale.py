"""Build temporary offline variants of the production Entry, never flash or publish."""
import hashlib
import json
from pathlib import Path
import subprocess
import tempfile

HERE = Path(__file__).resolve().parent
RUNS = HERE.parent / 'runs'
OUT = RUNS / 'm2-imu-scale-20261221'
FW = HERE / 'firmware'
ORIGINAL = FW / 'm2_local_entry.h'
ZERO = RUNS / 'm2-goal-p1restart-20261220'
YAW = RUNS / 'm2-controller-20261218-onsite/yaw01'


def snapshots(folder):
    src = ORIGINAL.read_text()
    if src.count('namespace m2local {') != 1 or src.count('(9.8f/16384.f)') != 1:
        raise ValueError('Review new Entry before building variants')
    for v in (2, 3):
        text = src.replace('namespace m2local {', f'namespace v{v} {{')
        text = text.replace('(9.8f/16384.f)', f'imu_scale::Range<{v}>::factor')
        (folder / f'entry_v{v}.h').write_text(text)


def counts(values, scale):
    raw = [v * scale for v in values]
    if len(raw) != 3 or any(abs(round(v)-v)>1e-5 or not -32768<round(v)<32767 for v in raw):
        raise ValueError('not native v2 units')
    return list(map(round, raw))


def history():
    rows = json.loads((YAW/'trace.json').read_bytes())['rows']
    for row in rows:
        if (row['kind'] != 'feedback' or row['imu_ok'] is not True or row['mask'] != 32767
                or any(row['servo_errors']) or len(row['angles']) != 15):
            raise ValueError('unexpected feedback')
        data = [row['seq'], row['sample_us'], row['imu_us'],
                *counts(row['imu_acc_ms2'], 16384/9.8),
                *counts(row['imu_gyro_dps'], 32), *row['angles']]
        yield ' '.join(map(str, data)) + '\n'


def main():
    OUT.mkdir(exist_ok=True)
    sources = [ORIGINAL, HERE/'m2_imu_compat_fusion.cpp', HERE/'m2_imu_scale.h',
               HERE/'test_m2_imu_scale.cpp', Path(__file__).resolve(),
               ZERO/'m2_local_data.h', YAW/'m2_local_data.h', YAW/'trace.json']
    report = [subprocess.check_output(['c++','--version'], text=True).splitlines()[0]]
    with tempfile.TemporaryDirectory(dir=OUT) as work:
        folder = Path(work)
        snapshots(folder)
        for name, config, src in [('baseline', ZERO, sources[1]),
                                  ('zero', ZERO, sources[3]), ('yaw01', YAW, sources[3])]:
            exe = folder/name
            subprocess.run(['c++','-std=c++17','-O2','-Wall','-Werror','-fsanitize=undefined',
                            '-fno-sanitize-recover=all','-I',folder,'-I',FW,'-I',config,
                            src,'-o',exe],check=True)
            replay = config == YAW
            result = subprocess.run([exe, 'replay'] if replay else [exe], check=True,
                                    input=''.join(history()) if replay else '',
                                    text=True, stdout=subprocess.PIPE)
            report.append(name+' '+result.stdout.strip())
    print(*report, sep='\n')
    (OUT/'report.txt').write_text('\n'.join(report)+'\n')
    (OUT/'checksums.sha256').write_text(''.join(
        f'{hashlib.sha256(p.read_bytes()).hexdigest()}  {p.relative_to(HERE.parent)}\n'
        for p in sources))


if __name__ == '__main__':
    main()
