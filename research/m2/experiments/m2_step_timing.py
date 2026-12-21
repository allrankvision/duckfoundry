"""One offline shadow step. Host monotonic ns only, never a device callback.

The caller compiles the marked method from verified stock or rt02 text.
One worker writes the step timeline. The independent DISARM sender records
a separate interval which may overlap inference. Read only after both stop.
"""
from threading import Event
import time

from m2_host_timing import change, require

STAGES = ("read", "policy_request", "policy_enter", "infer_start", "infer_end",
          "trace_request", "trace_enter", "submit_request", "submit_enter", "finish")
PAUSES = ("none", "infer", "trace", "submit")
HOLD_NS = 12_000_000


def instrument(source):
    """Fail on drift of a marked statement. No changes to guards or targets."""
    def insert(old, new):
        nonlocal source
        source = change(source, old, new)

    read = "fb, filt, generation, mode = self.feedback, self.filtered, self.generation, self.mode"
    insert(read, read + '\n            _mark("read", cycle, fb.seq)')
    insert("            with self.policy_lock:\n                acquired",
           '            _mark("policy_request")\n            with self.policy_lock:\n'
           '                _mark("policy_enter")\n                acquired')
    for call in ("action = selected.infer(*observations)",
                 "action = selected.infer(*observations, action_alphas=SITSTAND_STAND_ALPHAS)"):
        insert(call, '_mark("infer_start")\n                    ' + call
               + '\n                    _mark("infer_end")')
    insert("            with self.lock:\n                self.trace_events.append(trace_inference)",
           '            _mark("trace_request")\n            with self.lock:\n'
           '                _mark("trace_enter")\n                self.trace_events.append(trace_inference)')
    insert("        with self.lock:\n            self._check_roller_glide_locked(time.monotonic())",
           '        _mark("submit_request")\n        with self.lock:\n'
           '            _mark("submit_enter")\n            self._check_roller_glide_locked(time.monotonic())')
    return source


class StepTiming:
    def __init__(self, pause="none"):
        require(pause in PAUSES, "unknown injection")
        self.pause = pause
        self.times = {}
        self.dispatch = {}
        self.ready = Event()
        self.acquired = Event()
        self.waiting = Event()
        self.held = None
        self.cycle = self.source = None

    def mark(self, name, cycle=None, source=None):
        inject = name == self.pause + "_request"
        if inject:
            self.ready.set()
            require(self.acquired.wait(5), "missing lock holder")
        now = time.monotonic_ns()
        require(len(self.times) < len(STAGES) and STAGES[len(self.times)] == name,
                "missing or repeated stage")
        self.times[name] = now
        if name == "read":
            self.cycle, self.source = cycle, source
        if inject:
            self.waiting.set()

    def sender(self, send):
        def traced(fb, mode, target):
            begin = time.monotonic_ns()
            require(mode == 0 and not self.dispatch, "unexpected dispatch")
            result = send(fb, mode, target)
            end = time.monotonic_ns()
            self.dispatch = dict(source=fb.seq, sample_us=fb.sample_us, begin=begin, end=end)
            return result
        return traced

    def release(self, controller, resume):
        if self.pause == "none":
            resume.set()
            return

        def hold():
            start = time.monotonic_ns()
            time.sleep(HOLD_NS / 1e9)
            self.held = [start, time.monotonic_ns()]

        if self.pause == "infer":
            hold()
            resume.set()
        else:
            # Test thread holds the actual controller lock across the request.
            # The worker may also be descheduled. Do not infer pure mutex time.
            resume.set()
            require(self.ready.wait(5), "worker did not reach target")
            with controller.lock:
                self.acquired.set()
                require(self.waiting.wait(5), "worker did not request lock")
                hold()

    def report(self, first, chosen, sample_us, independent):
        t, d = self.times, self.dispatch
        require(tuple(t) == STAGES and self.source == first and self.cycle > 0,
                "incomplete or unrelated step")
        require(all(type(n) is int and n >= 0 for n in t.values()) and
                list(t.values()) == sorted(t.values()), "clock reversal")
        require(d and d["source"] == chosen and d["sample_us"] == sample_us and
                d["begin"] <= d["end"], "dispatch binding")
        left, right = ("infer_start", "infer_end") if independent else ("submit_enter", "finish")
        require(t[left] <= d["begin"] <= d["end"] <= t[right], "dispatch order")
        spans = {k: t[k+"_enter"] - t[k+"_request"] for k in ("policy", "trace", "submit")}
        spans["infer"] = t["infer_end"] - t["infer_start"]
        if self.pause != "none":
            k = self.pause
            left, right = ("infer_start", "infer_end") if k == "infer" else (k+"_request", k+"_enter")
            a, b = self.held
            require(t[left] <= a <= b <= t[right] and b - a >= HOLD_NS, "uncovered pause")
        return dict(cycle=self.cycle, first=first, independent=independent,
                    injection=self.pause, held_ns=self.held, timeline_ns=t.copy(),
                    dispatch_ns=d.copy(), spans_ns=spans)
