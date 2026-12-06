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
    attacks = plan.attacks
    if not attacks:
        return []
    intervals = [(a.seconds, a.seconds + max(t.duration for t in a.tones)) for a in attacks]
    rest_threshold = 0.85
    max_hold = 2.8
    repedal_min = 0.65
    repedal_max = 2.35
    last, bass_pc, bass_midi, segments = -10.0, None, 127, []

    for idx, attack in enumerate(attacks):
        t = attack.seconds
        low_midi = min(tone.midi for tone in attack.tones)
        low_pc = low_midi % 12
        pedal_up = (not segments) or (t >= segments[-1][1] - 1e-6)
        elapsed = t - last
        # Repedal on genuine harmonic bass root changes, not upward arpeggio notes of the same chord.
        new_bass_root = low_midi <= 52 and low_pc != bass_pc and low_midi <= bass_midi + 5
        bass_drop = low_midi <= 64 and low_pc != bass_pc and low_midi < bass_midi - 1
        should_repedal = pedal_up or (elapsed >= repedal_min and (new_bass_root or bass_drop)) or (elapsed >= repedal_max)
        if not should_repedal:
            continue

        if segments and segments[-1][1] > t:
            segments[-1][1] = t

        # Extend sustain across normal rhythmic beats (including brief bass/black-key pickups),
        # while still releasing cleanly at true musical rests (>= rest_threshold).
        tail = max(end for start, end in intervals[:idx + 1])
        for next_start, next_end in intervals[idx + 1:]:
            if next_start - tail >= rest_threshold:
                break
            tail = max(tail, next_end)
            if tail >= t + max_hold:
                break

        segments.append([t, min(tail, t + max_hold)])
        last, bass_pc, bass_midi = t, low_pc, low_midi

    return [(start, end) for start, end in segments if end > start + .025]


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
