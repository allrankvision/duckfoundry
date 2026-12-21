"""Host-only diag01 six-byte goal readback experiment. No firmware output."""
import hashlib
import json
from pathlib import Path
import subprocess
import tarfile
import tempfile

from m2_tx_review import YAW, checked, extract


def run():
    hashes = {
        'scs_bus.h': 'd9534f4c65f719a70e44decdfed8197d61bae1088cd18fe9171aa25a5d7f7029',
        'measured_seat_session.h': '76729658da3408889a83746dbcf6b8b65312fc33cde6504f9bafed5968cc48dd',
    }
    with tarfile.open(YAW.parents[1] / 'diag01/bench-files.tar.gz') as archive:
        sources = {}
        for name, digest in hashes.items():
            data = archive.extractfile('sketch/' + name).read()
            if hashlib.sha256(data).hexdigest() != digest:
                raise ValueError(name)
            sources[name] = data.decode()
    bus = sources['scs_bus.h']
    seat = sources['measured_seat_session.h']
    original = '\n'.join([
        extract(bus, 'static uint16_t servoRxMask', 'static int motorIndexById'),
        extract(bus, 'static int16_t hostWord', 'static uint16_t satPos'),
        extract(bus, 'static uint32_t busShort', 'static void scsWriteByte'),
        extract(bus, 'static void resetServoParser', 'static bool servoCalibrateChecked'),
        extract(bus, 'static void readRegister(', 'static bool readServoPresent'),
        extract(bus, 'static bool readServoGains(', 'static bool readServoProtection('),
        extract(seat, 'static bool sameGoal(int', 'static void output('),
        extract(seat, 'enum class Op { None, VerifyOff', '} // namespace m2local'),
    ])
    hook = '          if (settingsWindow) {'
    if original.count(hook) != 1:
        raise ValueError('parser drift')
    # Keep all framing and checksum arithmetic, intercept before motion dispatch.
    source = original.replace(hook, '''
          if (probe.active) {
            probe.record(servoRxBuffer, check);
            break;
          }
''' + hook)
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
        report = json.loads(subprocess.check_output([exe], timeout=15))
        for path in [cpp, Path(__file__), cpp.with_name('m2_tx_review.py')]:
            hashes[path.name] = hashlib.sha256(path.read_bytes()).hexdigest()
        report['sha256'] = hashes
        return report


if __name__ == '__main__':
    print(json.dumps(run(), indent=2))
