"""Convert compiled performance plans into AutoPiano-format keyboard score sheets."""
from __future__ import annotations

OUT_OF_RANGE = "○"

# Exact AutoPiano (自由钢琴) 61-key layout: C2 (36) .. C7 (96)
# White keys: 1-0, q-m; Black keys (Shift): ! @ $ % ^ * ( Q W E T Y I O P S D G H J L Z C V B
AUTOPIANO_MIDI_TO_KEY = {
    36: "1", 37: "!", 38: "2", 39: "@", 40: "3", 41: "4", 42: "$", 43: "5", 44: "%", 45: "6", 46: "^", 47: "7",
    48: "8", 49: "*", 50: "9", 51: "(", 52: "0", 53: "q", 54: "Q", 55: "w", 56: "W", 57: "e", 58: "E", 59: "r",
    60: "t", 61: "T", 62: "y", 63: "Y", 64: "u", 65: "i", 66: "I", 67: "o", 68: "O", 69: "p", 70: "P", 71: "a",
    72: "s", 73: "S", 74: "d", 75: "D", 76: "f", 77: "g", 78: "G", 79: "h", 80: "H", 81: "j", 82: "J", 83: "k",
    84: "l", 85: "L", 86: "z", 87: "Z", 88: "x", 89: "c", 90: "C", 91: "v", 92: "V", 93: "b", 94: "B", 95: "n",
    96: "m",
}


def midi_to_autopiano(midi: int) -> tuple[str, bool]:
    key = AUTOPIANO_MIDI_TO_KEY.get(midi)
    if key is not None:
        return key, True
    return OUT_OF_RANGE, False


def _section_name_at(sections, seconds: float) -> str:
    name = "主奏"
    for sec_time, sec_name, _ in sections:
        if sec_time <= seconds + 1e-4:
            name = sec_name or name
        else:
            break
    return name


def build_autopiano_sheet(plan, title: str, author: str = "", edition: str = "", bpm: float = 120.0,
                          transpose: int = 0, melody_only: bool = False, melody_available: bool = False) -> dict:
    """Format a compiled Plan into clean, section-grouped AutoPiano keyboard notation."""
    chord_window = 0.035  # Group human micro-staggered chord attacks within 35ms.
    raw_sections = plan.sections or ((0.0, "全曲", ""),)

    # 1. Merge micro-staggered attacks inside the same section into chord events.
    grouped = []
    total_notes = 0
    in_range_notes = 0
    out_of_range_notes = 0

    for attack in plan.attacks:
        sec_name = _section_name_at(raw_sections, attack.seconds)
        pitches = []
        for tone in attack.tones:
            pitched = int(tone.midi) + int(transpose)
            total_notes += 1
            if pitched in AUTOPIANO_MIDI_TO_KEY:
                in_range_notes += 1
            else:
                out_of_range_notes += 1
            pitches.append(pitched)

        if grouped and grouped[-1]["section"] == sec_name and attack.seconds - grouped[-1]["time"] <= chord_window:
            grouped[-1]["pitches"].extend(pitches)
        else:
            grouped.append({"time": attack.seconds, "section": sec_name, "pitches": list(pitches)})

    # 2. Convert each grouped chord event to an AutoPiano token.
    def format_event(pitches: list[int]) -> str:
        unique = sorted(set(pitches))
        mapped = [midi_to_autopiano(p)[0] for p in unique]
        # Collapse duplicate out-of-range markers inside one chord to keep notation clean.
        deduped = []
        has_oor = False
        for sym in mapped:
            if sym == OUT_OF_RANGE:
                if not has_oor:
                    deduped.append(sym)
                    has_oor = True
            else:
                deduped.append(sym)
        if len(deduped) == 1:
            return deduped[0]
        return "[" + "".join(deduped) + "]"

    # 3. Group into sections and wrap neatly into readable musical phrases.
    sections_out = []
    current_section = None
    line_buf = []
    line_chars = 0

    def flush_line():
        nonlocal line_buf, line_chars
        if current_section is not None and line_buf:
            text = "".join(line_buf).strip()
            if text:
                current_section["lines"].append(text)
        line_buf = []
        line_chars = 0

    for idx, ev in enumerate(grouped):
        if current_section is None or current_section["name"] != ev["section"]:
            flush_line()
            current_section = {"name": ev["section"], "lines": []}
            sections_out.append(current_section)

        token = format_event(ev["pitches"])
        line_buf.append(token)
        line_chars += len(token)

        nxt = grouped[idx + 1] if idx + 1 < len(grouped) else None
        if nxt is None or nxt["section"] != ev["section"]:
            flush_line()
            continue

        dt = nxt["time"] - ev["time"]
        if dt >= 1.15:
            line_buf.append("--")
            flush_line()
        elif dt >= 0.56:
            line_buf.append(" - ")
            line_chars += 3
            if line_chars >= 36:
                flush_line()
        elif dt >= 0.21:
            line_buf.append(" ")
            line_chars += 1
            if line_chars >= 42:
                flush_line()
        else:
            # Fast consecutive notes stay close together; break softly if line grows wide.
            if line_chars >= 46:
                flush_line()

    flush_line()
    sections_out = [s for s in sections_out if s["lines"]]

    coverage = round(100 * in_range_notes / total_notes) if total_notes else 100
    header_parts = [p for p in [edition, "纯旋律" if melody_only else "完整声部", f"{round(bpm)} BPM"] if p]
    if transpose:
        header_parts.append(f"移调 {transpose:+d}")
    plain_lines = [
        f"{title} · 自由钢琴键位谱（{' / '.join(header_parts)}）",
        f"说明：白键 1-0/q-m · 黑键 Shift(大写/符号) · 和弦 [abc] · 超出1~m范围 {OUT_OF_RANGE} · 停顿 -",
        "",
    ]
    for sec in sections_out:
        plain_lines.append(f"{sec['name']}：")
        plain_lines.extend(sec["lines"])
        plain_lines.append("")

    return {
        "title": title,
        "author": author,
        "edition": edition,
        "bpm": round(bpm),
        "transpose": int(transpose),
        "melodyOnly": bool(melody_only),
        "melodyAvailable": bool(melody_available),
        "totalNotes": total_notes,
        "inRangeNotes": in_range_notes,
        "outOfRangeNotes": out_of_range_notes,
        "coverage": coverage,
        "sections": sections_out,
        "plainText": "\n".join(plain_lines).rstrip(),
    }
