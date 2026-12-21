"""Reject invalid replay samples and mixed or truncated timing evidence."""
import csv
from pathlib import Path
import json
import tempfile
import unittest

import m2_luwu_concurrent as sim
from m2_luwu_concurrent_review import verify


class Tests(unittest.TestCase):
    def test_balanced_order(self):
        for seq in (*sim.ORDER, *zip(*sim.ORDER)):
            self.assertEqual(set(seq), set(sim.ARMS))
        pairs = [(x,y) for seq in sim.ORDER for x,y in zip(seq,seq[1:])]
        self.assertEqual(len(set(pairs)), 12)

    def test_sink_rejects_other_modes_and_stale_sources(self):
        class Wire:
            DISARM = 0
            class COMMAND:
                unpack = staticmethod(lambda p: p)
        sink = sim.Sink(Wire, {1: 0})
        for msg in ((b'DQC1',1,1,0,1),(b'DQC1',1,0,0,0),(b'DQC1',2,1,0,0)):
            with self.assertRaises(ValueError):
                sink.notify('duck_command', msg)
        self.assertFalse(sink.calls)
        self.assertEqual(sink.violations, 3)

    def test_reconstruct(self):
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            n = 60
            dt = sim.NS
            receive = [(9579+i,i*dt,i*dt+2,i*dt+7) for i in range(n)]
            submit = [(1,50*dt,50*dt+9), (2,51*dt,51*dt+9)]
            locks = [('MainThread',t+2,t+3,t+6) for _,t,*_ in receive]
            origin = 51*dt
            for i, name in enumerate(('voice-motion-lease','speech-mouth50','policy50'),1):
                locks.append((name,origin+10*i,origin+10*i+1,origin+10*i+5))
            data = dict(locks=sorted(locks,key=lambda t:t[2]),receive=receive,submit=submit,
                        warm=[],tick=[(origin+8,origin+18)])
            def write(k):
                with (base/(k+'.csv')).open('w',newline='') as f:
                    csv.writer(f).writerows(data[k])
            for k in data:
                write(k)
            params=dict(ticks=n,start=0,end=59*dt,cut=50*dt,hardware_clearance=False,
                        variant='lite',pins={},disarm=2,metrics=sim.summarize(data,50*dt,59*dt))
            (base/'result.json').write_text(json.dumps(params))
            args = (base,'lite',n,{})
            self.assertEqual(verify(*args)[0]['interval'],[dt])
            self.assertEqual(params['metrics']['closer14'],1)
            with self.assertRaises(ValueError):
                verify(base,'full',n,{})
            with self.assertRaises(ValueError):
                verify(base,'lite',n,{'foo':'stale'})
            for k in ('locks','tick','receive','submit'):
                last = data[k].pop()
                write(k)
                with self.assertRaises(ValueError):
                    verify(*args)
                data[k].append(last)
                write(k)
            data['submit'][1] = (2,52*dt,51*dt+9)
            write('submit')
            with self.assertRaises(ValueError):
                verify(*args)


if __name__ == '__main__':
    unittest.main()
