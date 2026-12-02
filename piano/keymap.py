"""Temporary FreePiano map and Windows key names for simulated input."""
from pathlib import Path
import statistics

# Keys are deliberately ordinary physical keys understood by FreePiano's hook.
# Keep the transport away from modifier/toggle/navigation keys.  These are
# ordinary scan codes that FreePiano's low-level hook accepts and that cannot
# unexpectedly leave Shift/CapsLock/Enter latched in the user's other apps.
KEYS = list("ABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789") + [
    "-", "=", "[", "]", ";", "'", ",", ".", "/", "\\", "~", "Space",
    # FreePiano's shipped keyboard map also exposes these six physical keys.
    # They extend the usable range for reference scores that span more than
    # the ordinary letter/number keys.
    "Backspace", "Tab", "Caps", "Enter", "Shift", "RShift",
]
VK = {**{chr(65+i):65+i for i in range(26)}, **{str(i):48+i for i in range(10)}}
VK.update({f"F{i}":0x6F+i for i in range(1,13)})
VK.update({"Tab":0x09,"Caps":0x14,"CapsLock":0x14,"Enter":0x0D,"Shift":0x10,"RShift":0xA1,"Backspace":0x08,
           "-":0xBD,"=":0xBB,"[":0xDB,"]":0xDD,";":0xBA,"'":0xDE,",":0xBC,".":0xBE,"/":0xBF,"\\":0xDC,"~":0xC0,"Space":0x20,
           "Insert":0x2D,"Home":0x24,"End":0x23,"Delete":0x2E,"PgUp":0x21,"PgDn":0x22,
           "Left":0x25,"Right":0x27,"Up":0x26,"Down":0x28,"Num0":0x60,"Num1":0x61,"Num2":0x62,"Num3":0x63,
           "Num4":0x64,"Num5":0x65,"Num6":0x66,"Num7":0x67,"Num8":0x68,"Num9":0x69,"Num+":0x6B,"Num-":0x6D,
           "Num*":0x6A,"Num/":0x6F,"Num.":0x6E,"NumEnter":0x0D})

def key_vk(key):
    return VK[key]

def _note_name(pitch):
    names = ("C", "C#", "D", "D#", "E", "F", "F#", "G", "G#", "A", "A#", "B")
    return names[pitch % 12] + str(pitch // 12 - 1)


def pitch_mapping(plan, transpose=0):
    if not -12 <= transpose <= 12:
        raise ValueError("移调范围为 -12～+12 半音。")
    pitches=sorted({tone.midi+transpose for attack in plan.attacks for tone in attack.tones})
    if pitches and (pitches[0] < 0 or pitches[-1] > 127):
        raise ValueError("移调后音符超出 MIDI 0～127 范围，请减小移调。")
    if len(pitches)>len(KEYS): raise ValueError(f"FreePiano 可模拟键位不足：需要{len(pitches)}个独立音高")
    return dict(zip(pitches,KEYS))


def make_keymap(plan, path: Path, velocity=100, transpose=0, volume=100, pedal=False):
    if not 40 <= velocity <= 140 or not 0 <= volume <= 127:
        raise ValueError("力度或音量超出范围。")
    mapping=pitch_mapping(plan,transpose)
    pitches=sorted(mapping)
    velocities={p:[] for p in pitches}
    source_values=[tone.velocity for attack in plan.attacks for tone in attack.tones]
    flat=bool(source_values) and statistics.pstdev(source_values) < 2
    for attack in plan.attacks:
        for tone in attack.tones:
            # A constant source value carries no phrase dynamics. Use a
            # neutral touch instead of inventing accents from beat or pitch.
            strength=76 if flat else tone.velocity
            velocities[tone.midi+transpose].append(max(1,min(127,round(strength*velocity/100))))
    # GroupCount is a scalar in the 2.1/2.2 file format (the old generated
    # ``GroupCount Set 1`` line is silently discarded by FreePiano).
    lines=['FreePiano 2.1','GroupCount\t1','Group\tSet\t0','KeySignature\tSet\t0',
           f'Volume\tSet\t{max(0,min(127,round(volume)))}',
           'Octave\tIn_0\tSet\t0',
           'Transpose\tIn_0\tSet\t0',
           'FollowKey\tIn_0\tSet\t0',
           'Velocity\tIn_0\tSet\t100',
           'Sustain\tIn_0\tSet\t0']
    for pitch,key in mapping.items():
        lines.append(f'Label\t{key}\t{_note_name(pitch)}')
        values=velocities[pitch] or [80]
        # Sequence advances on each physical press; keyup always releases this pitch.
        for i,value in enumerate(values):
            # A per-attack channel velocity is shown in FreePiano's UI. Note
            # then receives that value through its standard input path.
            lines.append(f'Keydown\t{key}\tVelocity\tIn_0\tSet\t{value}')
            lines.append(f'Keydown\t{key}\tNote\tIn_0\t{_note_name(pitch)}')
            if i != len(values)-1: lines.append(f'Sequence\t{key}')
        # FreePiano automatically queues the matching Note off for keyup.
    lines += ['Keydown\tPause\tStop',
              'Keydown\tF11\tSustain\tIn_0\tSet\t0',
              'Keydown\tF12\tSustain\tIn_0\tSet\t127',
              'Keydown\tF10\tMIDI\tb0\t78\t00']
    path.write_text('\n'.join(lines)+'\n',encoding='utf-8')
    return mapping
