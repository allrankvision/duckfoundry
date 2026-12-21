"""Pinned diag01 parser, original motion cache and local read helpers, host only."""
import hashlib
import json
from pathlib import Path
import subprocess
import tarfile
import tempfile

from m2_tx_review import YAW, checked, extract


def run():
    diag = YAW.parents[1] / 'diag01'
    hashes = {
        'scs_bus.h': 'd9534f4c65f719a70e44decdfed8197d61bae1088cd18fe9171aa25a5d7f7029',
        'measured_seat_session.h': '76729658da3408889a83746dbcf6b8b65312fc33cde6504f9bafed5968cc48dd',
        'sketch.ino': '3e902939c71334fe124809b2c199b26307e68b91eb319239d62a5720b853cc0d',
    }
    with tarfile.open(diag / 'bench-files.tar.gz') as archive:
        sources = {}
        for name, digest in hashes.items():
            data = archive.extractfile('sketch/' + name).read()
            if hashlib.sha256(data).hexdigest() != digest:
                raise ValueError(name)
            sources[name] = data.decode()
    bus, seat, ino = sources.values()
    source = '\n'.join([
        extract(bus, 'static uint16_t servoRxMask', 'static void scsWriteByte'),
        extract(bus, 'static void writeSingleGoalRaw', 'static void servoMid'),
        extract(bus, 'static void applyMotorFb', 'static bool servoCalibrateChecked'),
        extract(bus, 'static void readRegister(', 'static bool pingServo('),
        extract(bus, 'static bool readServoGains(', 'static bool readServoProtection('),
        extract(seat, 'static bool torque(int', 'static void output('),
        extract(ino, 'static bool probeHealthy()', 'constexpr uint8_t SERVO_TEST_IDLE_S'),
        'static void surveyTick(StatePacket s){',
        extract(ino, '    retainReplyWindow(s.seq);', '    surveySnapshot = survey;'), '}',
    ])
    hashes['trace.json'] = '5149788d2d2493535d719175d329891c346a28d31bc1066c36d00ec8cbd8bc17'
    rows = json.loads(checked(diag / 'trace.json', hashes['trace.json']))['rows']
    first = next(r['seq'] for r in rows if r['enabled'])
    prep = [r for r in rows if r['seq'] < first and r['mask'] == 32767]
    poses = {tuple(2047-round(a*4095/360) for a in row['angles']) for row in prep}
    if len(poses) != 1:
        raise ValueError('unexpected prep pose changes')
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        for name, digest in [
            ('duck_config.h', 'd533b5033f286848dfd5ce99b551ef2d0f53c38b956331729c7e6c7027756f4f'),
            ('protocol.h', '9e841b271ed727c951a69cb4503ae0962f655f0cc40fbd1031b1ecd9c0bb918e'),
        ]:
            hashes[name] = digest
            (root / name).write_text(checked(YAW / name, digest))
        (root / 'Arduino.h').write_text('#include <stdint.h>\n')
        (root / 'pinned.inc').write_text(source)
        cpp = Path(__file__).with_suffix('.cpp')
        exe = root / 'host'
        subprocess.run(['clang++', '-std=c++17', '-DM2_OFFLINE_REPLAY', '-I', tmp,
                        '-fsanitize=address,undefined', '-fno-sanitize-recover=all',
                        cpp, '-o', exe], check=True)
        report = json.loads(subprocess.check_output([exe, *map(str, next(iter(poses)))], timeout=15))
        for path in [cpp, Path(__file__), cpp.with_name('m2_tx_review.py')]:
            hashes[path.name] = hashlib.sha256(path.read_bytes()).hexdigest()
        report.update(sha256=hashes, full_pre_enable=len(prep), first_enabled_seq=first)
        return report


if __name__ == '__main__':
    print(json.dumps(run(), indent=2))
