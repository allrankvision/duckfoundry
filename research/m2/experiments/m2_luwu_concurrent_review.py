"""Check staged source identities, timeline integrity and per-arm pooled tails."""
from collections import defaultdict
import argparse
import csv
import json
from pathlib import Path
import tempfile

from m2_luwu_concurrent import ARMS, NS, ORDER, check, rows, stage, summary, summarize


def parse(path, name):
    with (path / (name + '.csv')).open() as file:
        return [tuple(v if name == 'locks' and i == 0 else int(v)
                      for i, v in enumerate(row)) for row in csv.reader(file)]


def verify(path, arm, n, pins):
    r = json.loads((path/'result.json').read_text())
    check(r['variant'] == arm and r['pins'] == pins and r['ticks'] == n
          and r['hardware_clearance'] is False, 'variant metadata')
    data = {k: parse(path, k) for k in ('receive', 'submit', 'locks', 'warm', 'tick')}
    lo, hi = r['cut'], r['end']
    check((lo, hi) == (r['start']+50*NS, r['start']+(n-1)*NS), 'cutoffs')
    rx = data['receive']
    check(len(rx) == n and len(data['submit']) == r['disarm'], 'truncated')
    timeline = {}
    for i, (seq, due, before, after) in enumerate(rx):
        check(seq == 9579+i and due == r['start']+NS*i and before <= after
              and (not i or before >= rx[i-1][-1]), 'receive order')
        timeline[due] = before
    last = 0
    for i, (number,due,at) in enumerate(data['submit'], 1):
        check(i == number and due in timeline and at >= timeline[due] and at > last, 'source order')
        last = at
    locked = defaultdict(list)
    last = 0
    for role,t,a,b in data['locks']:
        check(t <= a <= b and last <= a, 'lock overlap')
        locked[role].append((t,a,b))
        last = b
    check(set(locked) == {'MainThread','voice-motion-lease','speech-mouth50','policy50'}, 'worker set')
    for name in ('warm','tick'):
        check(all(a <= b for a,b in data[name]), 'reversed callback')
    for role, calls in [('MainThread', [e[2:] for e in rx]), ('voice-motion-lease', data['tick'])]:
        for (s,e),(t,a,b) in zip(calls, locked[role], strict=True):
            check(s <= t <= a <= b <= e, 'callback registration')
    check(summarize(data,lo,hi)==r['metrics'], 'summary drift')
    # Derive pooled arrays directly from disjoint intervals. No cross-run gaps.
    submits = [(d,t) for _,d,t in data['submit'] if lo<=t<hi]
    result = dict(
        tick=[b-a for a,b in data['tick'] if lo<=a<hi],
        held=[b-a for t,a,b in locked['voice-motion-lease'] if lo<=t<hi],
        callback=[b-a for seq,d,a,b in rx if lo<=d<hi],
        wait=[a-t for t,a,b in locked['MainThread'] if lo<=t<hi],
        interval=[b[1]-a[1] for a,b in zip(submits,submits[1:])],
        source=[t-d for d,t in submits],
    )
    return result, r


def review(base, n):
    rows(n)
    pooled = {}
    for arm, features in ARMS.items():
        with tempfile.TemporaryDirectory() as tmp:
            pins = stage(Path(tmp)/'source', features)
        samples = defaultdict(list)
        missed = warm = 0
        per_block = []
        for block in range(len(ORDER)):
            result, r = verify(base / f'{block}-{arm}', arm, n, pins)
            missed += r['missed_whole_run']
            warm += r['metrics']['warm_count']
            for k, v in result.items():
                samples[k].extend(v)
            per_block.append({k: summary(v)['p99'] for k,v in result.items()})
        pooled[arm] = dict(us={k:summary(v) for k,v in samples.items()},
                           closer14=sum(x<14_000_000 for x in samples['interval']),
                           over75=sum(x>=75_000_000 for x in samples['source']),
                           missed=missed, warm=warm, per_block_p99_us=per_block)
    return pooled


if __name__ == '__main__':
    parser = argparse.ArgumentParser()
    parser.add_argument('folder', type=Path)
    parser.add_argument('--ticks', type=int, required=True)
    a = parser.parse_args()
    print(json.dumps(review(a.folder,a.ticks), indent=2))
