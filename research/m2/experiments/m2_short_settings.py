"""Audit five archived DQJ1 captures, never access a physical bus."""
import hashlib
import json
from pathlib import Path
import tarfile

RUNS = Path(__file__).resolve().parents[1] / "runs"
DIAG = RUNS / "m2-controller-20261218-onsite/diag01"
RT = RUNS / "m2-controller-20261219-p0-rt02/probe01"
REGS = (40, 16, 17, 28, 29, 33, 38, 21, 22, 44, 45, 46, 47, 48, 49, 50, 51, 69, 70, 40)


def check(ok, message):
    if not ok:
        raise ValueError(message)


def decode(packets):
    check(len(packets) == 15, "axis count")
    digest = 2166136261
    values = []
    for i, packet in enumerate(packets):
        check(len(packet) == 216 and packet[:4] == b'DQJ1' and packet[15] == i
              and packet[8:15] == packets[0][8:15], "snapshot header")
        for b in packet[16:]:
            digest = ((digest ^ b) * 16777619) & 0xffffffff
        reg = {}
        for j, addr in enumerate(REGS):
            row = packet[16+10*j:26+10*j]
            # One valid long reply, no echo, error, short, checksum or overflow flags.
            check(row[:6] == bytes([16, 1, 0, 0, 0, 0]) and not any(row[7:]), "invalid reply")
            check(addr != 40 or row[6] == 0, "torque flag")
            reg[addr] = row[6]
        def word(addr):
            return reg[addr] + 256 * reg[addr+1]
        values.append(dict(mode33=reg[33], protection28=word(28),
                           goal44=word(44), speed46=word(46)))
    check(digest == int.from_bytes(packets[0][8:12], 'little'), "digest")
    return dict(duration_us=int.from_bytes(packets[0][12:15], 'little'), axes=values)


def verify_layout(files):
    keys = {'sketch.ino': ['16,17,28,29,33,38,21,22,44,45,46,47,48,49,50,51,69,70',
                           'settingsRead(i,j+1,regs[j])', 'memcpy(p+16,settingsRows[axis],200)'],
            'scs_bus.h': ['w[6+k]=servoRxBuffer[5]', 'packWordLE(order + i * 7 + 3, 0)',
                          'packWordLE(order + i * 7 + 5, 0)', 'readAllRegisters(ADDR_PRESENT, 10)']}
    for name, markers in keys.items():
        check(all(k.encode() in files[name] for k in markers), "layout mismatch")
    return {name: hashlib.sha256(buf).hexdigest() for name,buf in files.items()}


def review():
    names = ('sketch.ino', 'scs_bus.h')
    with tarfile.open(DIAG / 'bench-files.tar.gz') as archive:
        diag = verify_layout({n: archive.extractfile('sketch/'+n).read() for n in names})
    rt = verify_layout({n: (RT/'sketch'/n).read_bytes() for n in names})
    snapshots = []
    for folder, labels in [(DIAG, ('pre','on_device','post')), (RT, ('pre','post'))]:
        for label in labels:
            path = folder / (label + '.json')
            raw = path.read_bytes()
            c = json.loads(raw)['settings_capture']
            check(c['complete_transport'] and c['boot_only'] and not c['simultaneous'], "scope")
            result = decode(list(map(bytes.fromhex, c['packets'])))
            snapshots.append(dict(path=str(path.relative_to(RUNS)),
                                  sha256=hashlib.sha256(raw).hexdigest(), **result))
    return dict(diag=diag, rt=rt, snapshots=snapshots, hardware_clearance=False)


if __name__ == '__main__':
    print(json.dumps(review(), indent=2))
