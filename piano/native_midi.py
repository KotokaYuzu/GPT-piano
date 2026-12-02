"""Offline MIDI exports and shared generated-pedal timing; not live playback."""
from __future__ import annotations

import struct

TICKS = 1000
LEAD_IN = .2


def vlq(value):
    if not 0 <= value <= 0x0fffffff:
        raise ValueError("MIDI 时间超出范围。")
    result = [value & 127]
    while value >> 7:
        value >>= 7
        result.insert(0, 128 | (value & 127))
    return bytes(result)


def pack(events, end):
    # 1000 PPQ, 1 second per quarter = 1 millisecond per tick.
    body = bytearray(b"\0\xff\x51\x03\x0f\x42\x40")
    previous = 0
    for tick, priority, data in sorted(events):
        body += vlq(tick - previous) + data
        previous = tick
    body += vlq(max(0, end - previous)) + b"\xff\x2f\0"
    return b"MThd" + struct.pack(">IHHH", 6, 0, 1, TICKS) + b"MTrk" + struct.pack(">I", len(body)) + body


def reset_events(at=0):
    return [(at, -10, bytes((0xb0 | ch, cc, 0)))
            for ch in range(16) for cc in (64, 120, 123)]


def reset_midi():
    events = reset_events()
    events += [(0, 0, bytes((0x80, note, 0))) for note in range(128)]
    return pack(events, 100)


def pedal_intervals(plan):
    """Generated repedalling for optional sustain, never treated as source data."""
    intervals = [(a.seconds, a.seconds+max(t.duration for t in a.tones)) for a in plan.attacks]
    last, bass, segments = -10., None, []
    for attack in plan.attacks:
        low = min(t.midi for t in attack.tones) % 12
        if attack.seconds-last >= .45 and (low != bass or attack.seconds-last >= 1.2):
            if segments:
                segments[-1][1] = min(segments[-1][1], attack.seconds)
            tail = max(b for a,b in intervals if a <= attack.seconds)
            for a,b in intervals:
                if a > tail+.08: break
                if a >= attack.seconds: tail = max(tail,b)
            segments.append([attack.seconds, min(tail,attack.seconds+1.2)])
            last, bass = attack.seconds, low
    return [(start,end) for start,end in segments if end > start+.025]


def performance_events(plan, velocity=100, volume=100, transpose=0, pedal=False):
    if not 40 <= velocity <= 140 or not 0 <= volume <= 127 or not -12 <= transpose <= 12:
        raise ValueError("力度、音量或移调超出范围。")
    events = reset_events()
    events += [(0, -5, bytes((0xc0, 0))), (0, -4, bytes((0xb0, 7, round(volume))))]
    raw, serial = [], 0
    for attack in plan.attacks:
        for tone in attack.tones:
            pitch = tone.midi + transpose
            if not 0 <= pitch <= 127:
                raise ValueError("移调后音符超出 MIDI 0～127 范围，请减小移调。")
            serial += 1
            at = round((attack.seconds + LEAD_IN) * TICKS)
            end = max(at + 1, round((attack.seconds + LEAD_IN + tone.duration) * TICKS))
            strength = max(1, min(127, round(tone.velocity * velocity / 100)))
            # Keep the original attack order as an explicit sort key.  MIDI
            # ticks are whole milliseconds, so several source attacks can
            # share one tick even when their source times differ slightly.
            raw += [(at, 1, serial, pitch, strength),
                    (end, 0, serial, pitch, 0)]
    active = {}
    for at, on, token, pitch, strength in sorted(raw, key=lambda item: (item[0], item[1], item[2])):
        if on:
            if pitch in active:
                events.append((at, 0, bytes((0x80, pitch, 0))))
            active[pitch] = token
            # Keep source attack order when two sub-millisecond attacks land
            # on the same exported millisecond. The fractional priority is
            # discarded by the MIDI writer but keeps the byte stream stable.
            events.append((at, 2 + token / 1_000_000, bytes((0x90, pitch, strength))))
        elif active.get(pitch) == token:
            events.append((at, 0, bytes((0x80, pitch, 0))))
            del active[pitch]
    if pedal:
        for start,end in pedal_intervals(plan):
            at, off = round((start+LEAD_IN)*TICKS), round((end+LEAD_IN)*TICKS)
            if off > at+25:
                events.extend(((at, -3, bytes((0xb0,64,0))),
                               (at+25, 3, bytes((0xb0,64,100))),
                               (off, -3, bytes((0xb0,64,0)))))
    return events


def render_midi(plan, **options):
    events = performance_events(plan, **options)
    end = max(round((plan.duration+LEAD_IN)*TICKS), max(e[0] for e in events)+50)
    events.append((end, 5, bytes((0xb0,64,0))))
    return pack(events, end)
