from pathlib import Path
from collections import defaultdict, Counter
from struct import unpack_from
import math, mido

def convert(source, target):
    """Read the length-prefixed EOP v201 layout used by these public files.

    Format reference: github.com/emizuki/eop2midi, specification.md.
    Unknown layouts/events fail closed rather than guessing missing notes.
    """
    mask = bytes.fromhex('7172737472737475737475767475767775767778767778797778797a78797a7b')
    data = bytes(v ^ mask[i % 32] for i, v in enumerate(source.read_bytes()))
    def get(fmt, offset):
        return unpack_from('<' + fmt, data, offset)[0]
    if not data.startswith(b'EveryonePiano') or get('I', 0x10) != 201:
        raise ValueError('Unsupported EOP version')
    pos = 0x1b8
    end = pos + get('I', 0x28)
    if not pos < end <= len(data) - 16 or (len(data)-end) % 16:
        raise ValueError('Invalid EOP container')
    keys = defaultdict(set)
    while pos < end:
        size = get('I', pos)
        if size < 28 or (size-28) % 42 or pos+4+size > end:
            raise ValueError('Invalid EOP key map')
        for i in range(pos+32, pos+4+size, 42):
            pitches = keys[data[i+4]]
            if get('H', i+32) == 0x90:
                pitches.add(get('H', i+34))
        pos += 4+size
    midi = mido.MidiFile(type=0, ticks_per_beat=480)
    track = midi.add_track()
    tempo = mido.bpm2tempo(get('I', 0x1c))
    track.append(mido.MetaMessage('set_tempo', tempo=tempo))
    track.append(mido.MetaMessage('time_signature', numerator=get('I',0x14), denominator=get('I',0x18)))
    active = Counter()
    last_ms = last_tick = 0
    for i in range(end, len(data)-16, 16):
        ms = get('d', i)
        status, key, velocity = data[i+8:i+11]
        if (not math.isfinite(ms) or ms < last_ms or status not in (0x80,0x90)
                or key not in keys or velocity > 127 or any(data[i+11:i+16])):
            raise ValueError(f'Invalid EOP event at {i}')
        tick = round(ms * 480000 / tempo)
        for pitch in sorted(keys[key]):
            on = status == 0x90
            active[pitch] += 1 if on else -1
            if active[pitch] < 0 or (on and velocity == 0):
                raise ValueError(f'Unbalanced EOP pitch {pitch}')
            track.append(mido.Message('note_on' if on else 'note_off', note=pitch, velocity=velocity, time=tick-last_tick))
            last_tick = tick
        last_ms = ms
    if any(active.values()):
        raise ValueError('Held notes at EOP end')
    midi.save(target)

if __name__ == '__main__':
    import sys
    src = Path(sys.argv[1]); convert(src, src.with_suffix('.mid'))
