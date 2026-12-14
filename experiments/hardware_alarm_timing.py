"""Compare adjacent MCU sample and host receipt intervals around bit 1."""
import argparse
import gzip
from itertools import chain
import json
from pathlib import Path


def between(a, b):
    if (not a or not b or a['source'] != b['source'] or a['epoch'] != b['epoch']
            or (b['seq'] - a['seq']) % 2**32 != 1):
        return None
    # Preserve slow post-stop samples, including intervals above the live gate.
    us = (b['sample_us'] - a['sample_us']) % 2**32
    ns = b['ns'] - a['ns']
    if not 0 < us < 2**31 or ns <= 0:
        return None
    return dict(sample_ms=us/1000, receipt_ms=round(ns/1e6, 3),
                powered=[a['enabled'], b['enabled']])


def timing(rows, report):
    index = {s['group'] for s in report['sources']}
    events = {}
    for event in report['events']:
        if event['new_bits'] & 2:
            key = (event['source'], event['seq'], report['motor_ids'].index(event['motor']))
            if key in events or key[0] not in index:
                raise ValueError("Ambiguous alarm event")
            events[key] = event['code']
    result = {}
    previous = current = None
    for following in chain(rows, [None]):
        if current and current['servo_errors'] is not None:
            for i, code in enumerate(current['servo_errors']):
                key = (current['source'], current['seq'], i)
                if key not in events or code != events[key]:
                    continue
                if key in result:
                    raise ValueError("Duplicate alarm sample")
                result[key] = dict(motor=report['motor_ids'][i], seq=current['seq'],
                                   before=between(previous, current), after=between(current, following))
        previous, current = current, following
    if result.keys() != events.keys():
        raise ValueError("Missing event")
    return list(result.values())


if __name__ == '__main__':
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument('archive', type=Path)
    args = cli.parse_args()
    with gzip.open(args.archive/'telemetry.jsonl.gz', 'rt') as stream:
        print(json.dumps(timing(map(json.loads, stream),
                                json.loads((args.archive/'health.json').read_text())), indent=2))
