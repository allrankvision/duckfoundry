"""Check command chronology using only decoded, same-trial rows."""
if __package__:
    from . import m2_consume_reader as consume
else:
    import m2_consume_reader as consume

require = consume.require


def screen(sent, page):
    """Use only decoded, same-trial rows. Tied MCU stamps use lock event order."""
    takes = page["takes"]
    sources = {r.command: r for r in sent}
    require(len(sources) == len(sent), "ambiguous commands")
    frames = {t.tick: t for t in takes}
    writes = {}
    contradictions = []
    pending = []
    previous = None
    jumps = []
    for event in sorted(page["writes"] + takes, key=lambda r: r.event):
        if isinstance(event, consume.Write):
            r = sources.get(event.seq)
            require(r and r.sample_us == event.source_us and event.seq not in writes,
                    "unmatched write")
            pending.append(event)
            continue
        if not pending:
            continue
        for i, w in enumerate(pending):
            r = sources[w.seq]
            problem = []
            if r.source >= event.tick:
                problem.append("source_not_before_pick")
            if (w.entry_us - r.sample_us) & consume.MASK >= 2**31:
                problem.append("callback_before_sample")
            if r.source in frames:
                t = frames[r.source]
                if (r.sample_us - t.take_us) & consume.MASK >= 2**31:
                    problem.append("sample_before_source_pick")
                if t.event >= w.event:
                    problem.append("write_before_source_pick")
            if r.source + 1 in frames:
                t = frames[r.source + 1]
                if (t.start_us - r.sample_us) & consume.MASK >= 2**31:
                    problem.append("sample_after_next_start")
            if problem:
                contradictions.append(dict(command=w.seq, source=r.source,
                                           batch_tick=event.tick, reasons=problem))
            writes[w.seq] = dict(command=w.seq, source=r.source, write_event=w.event,
                                  pick_event=event.event, tick=event.tick,
                                  replaced_by=pending[i+1].seq if i+1 < len(pending) else None)
        if previous is not None and (event.accepted - previous) & consume.MASK == 2:
            jumps.append((event, (previous + 1) & consume.MASK))
        previous = event.accepted
        pending.clear()
    if contradictions:
        return dict(status="contradiction", problems=contradictions)
    cases = []
    for take, skipped in jumps:
        row = writes.get(skipped)
        if skipped not in sources:
            finding = "no_host_record"
        elif not row:
            finding = "no_matching_write_in_window"
        elif row["write_event"] > take.event:
            finding = "late_after_jump_pick"
        elif row["pick_event"] < take.event:
            finding = "earlier_batch_out_of_order"
        else:
            require(row["pick_event"] == take.event and row["replaced_by"] is not None,
                    "skip outside replacement batch")
            finding = "overwritten_in_jump_batch"
        cases.append(dict(tick=take.tick, selected=take.accepted, skipped=skipped,
                          finding=finding, evidence=row))
    return dict(status="checked", picks=[takes[0].tick, takes[-1].tick], jumps=cases,
                overwritten=[w for w in writes.values() if w["replaced_by"] is not None],
                unobserved=[c for c in sources if c not in writes])
