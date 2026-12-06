"""Cancellable simulated-keyboard performance with timed key releases."""
from __future__ import annotations

import time, heapq
from .native_midi import LEAD_IN, pedal_intervals
from .windows import Cancelled

MANUAL_SETUP_SECONDS = 1.0


class RealClock:
    def now(self):
        return time.perf_counter()

    def wait_until(self, deadline, stop, interrupted, check=None):
        while True:
            if stop.is_set() or interrupted():
                raise Cancelled()
            if check:
                check()
            left = deadline - self.now()
            if left <= 0:
                return
            stop.wait(min(.025, left))


def perform(plan, delay, make_output, stop, emit, interrupted=lambda: False, clock=None, resume=False, immediate=False, **options):
    if not immediate and (isinstance(delay, bool) or not isinstance(delay, int) or not 2 <= delay <= 15):
        raise ValueError("开始前等待时间必须是 2～15 秒的整数。")
    clock = clock or RealClock()
    output = None
    try:
        if stop.is_set():
            raise Cancelled()
        emit("preparing", None)
        output = make_output()
        output.prepare(plan, **options)
        if not resume and not immediate:
            countdown_start = clock.now()
            for count in range(delay, 0, -1):
                emit("countdown", count)
                clock.wait_until(countdown_start + delay - count + 1, stop, interrupted, output.check)
        if not immediate:
            emit("switching", None)
        output.start()
        if not resume and not immediate:
            emit("manual_setup", MANUAL_SETUP_SECONDS)
            clock.wait_until(clock.now() + MANUAL_SETUP_SECONDS, stop, interrupted, output.check)
        start = clock.now() + (0.04 if immediate else LEAD_IN)
        clock.wait_until(start, stop, interrupted, output.check)
        emit("started", start)
        controls=[]
        if options.get('pedal'):
            for down,up in pedal_intervals(plan):
                controls.extend(((down+.015,True),(up,False)))
        controls.sort()
        control_index=0
        pending=[]; serial=0; index=0
        held = {}
        last_keys = ()
        while index < len(plan.attacks) or pending or control_index<len(controls):
            attack_at=plan.attacks[index].seconds if index<len(plan.attacks) else float('inf')
            release_at=pending[0][0] if pending else float('inf')
            control_at=controls[control_index][0] if control_index<len(controls) else float('inf')
            next_at=min(attack_at,release_at,control_at)
            clock.wait_until(start+next_at,stop,interrupted,output.check)
            while pending and pending[0][0] <= next_at+1e-7:
                _,_,midi,generation=heapq.heappop(pending); output.off(midi,generation)
                if held.get(midi) == generation:
                    held.pop(midi, None)
            while control_index<len(controls) and controls[control_index][0] <= next_at+1e-7:
                output.pedal(controls[control_index][1]); control_index+=1
            if attack_at <= next_at+1e-7:
                attack=plan.attacks[index]
                for tone in attack.tones:
                    generation=output.on(tone.midi,tone.velocity); serial += 1
                    held[tone.midi] = generation
                    heapq.heappush(pending,(attack.seconds+tone.duration*.97,serial,tone.midi,generation))
                emit("progress", (attack.seconds, attack.beat, tuple(t.midi for t in attack.tones)))
                index += 1
            keys = tuple(sorted(held))
            if keys != last_keys:
                emit("keys", keys)
                last_keys = keys
        clock.wait_until(start + plan.duration, stop, interrupted, output.check)
        return sum(len(a.tones) for a in plan.attacks)
    finally:
        if output is not None:
            try:
                output.close()
            finally:
                emit("keys", ())
