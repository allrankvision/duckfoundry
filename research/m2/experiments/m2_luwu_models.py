"""Offline weight-only contrasts. Run from repo root with existing M2 assets."""
from collections import Counter
import hashlib
import json
import runpy
import sys

import mujoco
import numpy as np
import onnxruntime

from m2_getup_sim import CROUCH, ROOT, RUNTIME, test_pose

sys.path.insert(0, str(RUNTIME))
from policy import Policy
from rl_core import POLICY_IDS, POLICY_INDEX

OUT = ROOT / 'runs/m2-luwu-models-20261221'
HASHES = {
    'getup': ('87bd91c6b87b9beaf9dee255a10cc815a766c19c66c4a7f89e42f51d7de203a3',
              'd0005301534288e186c52ecc9ee4c354c134008cec744c2d6b0288c65a48715f'),
    'sitstand': ('d0d98b675841be8d6eb0bf3b3155c61687390adb7f234f7f0bae063c771b5d59',
                 'c8c912187b93c6b701d90c64aba0a4e9c26b30f7eb14a9f01108c706519007f7'),
}


def models(task):
    pair = []
    for path, digest in zip((RUNTIME, OUT), HASHES[task], strict=True):
        weight = path / f'xgoduck_{task}.onnx'
        if hashlib.sha256(weight.read_bytes()).hexdigest() != digest:
            raise ValueError(f'Unexpected weight: {weight}')
        policy = Policy()
        ok, msg = policy.load(weight)
        if not ok:
            raise ValueError(msg)
        pair.append(policy)
    return pair


def recovery(env, *, aligned):
    options = (dict(seat_mix=.04, mirror=True, recovery_s=20., auto_prepare=True,
                    adapt_deadline=True, folded_side=True, supine_transfer=True,
                    align_supine=True) if aligned else {})
    pair = models('getup')
    rows = []
    for side, axis, sign in [('front', 1, 1), ('back', 1, -1), ('right', 0, 1), ('left', 0, -1)]:
        for shape in ('standing_shape', 'crouch_shape'):
            starts = []
            def probe(phase, m, d, s):
                if phase == 'entry':
                    starts.append(hashlib.sha256(d.qpos.tobytes()+d.qvel.tobytes()).hexdigest())
            for name, policy in zip(('archive', 'new'), pair):
                trace = []
                row = test_pose(env, policy, POLICY_INDEX, side, axis, sign, shape, .25,
                                state_probe=probe, contact_trace=trace, contact_stride=5, **options)
                row.pop('frames')
                row.update(model=name, entry_sha256=starts[-1], contacts=trace)
                rows.append(row)
                print(side, shape, name, row['stop'], round(row['min_tilt_deg'], 2), flush=True)
            if len(starts) != 2 or starts[0] != starts[1]:
                raise ValueError('unpaired starting states')
    return rows


def sitstand(env):
    pair = models('sitstand')
    rows = []
    for fraction in np.linspace(0, 1, 11):
        q = np.zeros(15)
        q[POLICY_INDEX] = (1-fraction)*env['stand'] + fraction*np.array(env['seats'][CROUCH.name][0])
        for sit in (True, False):
            targets = []
            for policy in pair:
                policy.reset_action_filter()
                action = policy.infer([0, 0, -1], [0]*3, q, [0]*15, [int(sit), 0, 0], [0]*4,
                                      action_alphas=None if sit else (.2, .2))
                targets.append(np.array(policy.action_to_deg(action))[POLICY_INDEX])
            if not np.array_equal(pair[0]._obs, pair[1]._obs):
                raise ValueError('unpaired observations')
            delta = targets[1]-targets[0]
            rows.append(dict(seat_fraction=fraction, command='sit' if sit else 'stand',
                             obs=pair[0]._obs.tolist(), archive_deg=targets[0].tolist(),
                             new_deg=targets[1].tolist(), max_abs_deg=float(max(abs(delta))),
                             peak_id=int(POLICY_IDS[np.argmax(abs(delta))]), neck_delta_deg=float(delta[5])))
    return rows


if __name__ == '__main__':
    env = runpy.run_path(str(CROUCH/'search.py'))
    runpy.run_path(str(ROOT/'runs/m2-independent-emn1auk4/tilt-fit/calibrate.py'))['model']([0,1,0,3.5,.5])(env)
    sit = sitstand(env)
    getup = recovery(env, aligned=True)
    direct = recovery(env, aligned=False)
    data = dict(weights=HASHES, ids=POLICY_IDS, mujoco=mujoco.__version__, ort=onnxruntime.__version__,
                sitstand=sit, getup=getup, direct=direct)
    (OUT/'report.json').write_text(json.dumps(data, allow_nan=False))
    for name in ('archive', 'new'):
        print(name, Counter(r['stop'] for r in getup if r['model']==name))
