"""Score timing in beats; attack timing is deterministic, releases may vary."""
from __future__ import annotations

import bisect
import json
import math
from dataclasses import dataclass, replace
from pathlib import Path

def note_name(midi: int) -> str:
    return ("C", "C♯", "D", "E♭", "E", "F", "F♯", "G", "A♭", "A", "B♭", "B")[midi % 12] + str(midi // 12 - 1)


def load_library(path: Path) -> list[dict]:
    songs = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(songs, list) or not songs:
        raise ValueError("曲库为空。")
    for song in songs:
        if not song.get("score") or not song.get("title"):
            raise ValueError("歌曲缺少名称或音符。")
        last = -1.0
        for mark in song["tempo"]:
            if not math.isfinite(mark["beat"]) or mark["beat"] <= last or not 15 <= mark["bpm"] <= 300:
                raise ValueError("速度曲线无效。")
            last = mark["beat"]
        for n in song["score"]:
            if not isinstance(n["midi"], int) or not 0 <= n["midi"] <= 127 or not all(math.isfinite(n[x]) for x in ("at", "duration")) or n["at"] < 0 or n["duration"] <= 0:
                raise ValueError(f"{song['title']} 包含无效音符。")
    return songs


class ScoreClock:
    """Analytic integration of a common tempo curve for both hands."""
    def __init__(self, song: dict, speed: float = 1, expressive: bool = True):
        if not .6 <= speed <= 1.15:
            raise ValueError("速度范围为 60%～115%。")
        self.speed = speed
        self.tempo_default = song.get("tempoDefault", "linear")
        self.marks = song["tempo"] if expressive else [{"beat": 0, "bpm": song["bpm"]}]
        self.breaths = song.get("breaths", []) if expressive else []
        if self.marks[0]["beat"] > 0:
            self.marks = [{"beat": 0, "bpm": song["bpm"]}] + self.marks

    def at(self, beat: float, before_breath: bool = False) -> float:
        total = 0.0
        for i, mark in enumerate(self.marks):
            a, bpm = mark["beat"], mark["bpm"]
            if a >= beat:
                break
            nxt = self.marks[i + 1] if i + 1 < len(self.marks) else None
            end = min(beat, nxt["beat"]) if nxt else beat
            span = end - a
            # Online Sequencer's blend flag belongs to the incoming marker.
            ramp = nxt and nxt.get("curve", self.tempo_default) == "linear"
            slope = (nxt["bpm"] - bpm) / (nxt["beat"] - a) if ramp else 0
            total += 60 * span / bpm if abs(slope) < 1e-10 else 60 / slope * math.log((bpm + slope * span) / bpm)
        total += sum(b["seconds"] for b in self.breaths if b["beat"] < beat or (not before_breath and b["beat"] == beat))
        return total / self.speed


@dataclass(frozen=True)
class Tone:
    midi: int
    velocity: int
    voice: str
    duration: float


@dataclass(frozen=True)
class Attack:
    seconds: float
    beat: float
    tones: tuple[Tone, ...]


@dataclass(frozen=True)
class Plan:
    song_id: str
    title: str
    attacks: tuple[Attack, ...]
    duration: float
    start_beat: float
    sections: tuple[tuple[float, str, str], ...]
    stats: dict

    def section_at(self, seconds: float) -> tuple[str, str]:
        if not self.sections:
            return "演奏中", "保持旋律清楚，让伴奏退后。"
        idx = bisect.bisect_right([s[0] for s in self.sections], seconds) - 1
        entry = self.sections[max(0, idx)]
        return entry[1], entry[2]


def compile_plan(song: dict, speed: float = 1, short_intro: bool = True,
                 start_beat: float | None = None, melody_only: bool = False,
                 expressive: bool = True) -> Plan:
    clock = ScoreClock(song, speed, expressive)
    offset = song.get("shortIntroBeat", song.get("startBeat", 0)) if short_intro else song.get("startBeat", 0)
    if start_beat is not None:
        offset = start_beat
    origin = clock.at(offset)
    groups: dict[float, list[dict]] = {}
    for n in song["score"]:
        if n["at"] + 1e-6 < offset or (melody_only and n["voice"] != "melody"):
            continue
        groups.setdefault(n["at"], []).append(n)
    attacks = []
    for beat, notes in sorted(groups.items()):
        seconds = max(0, clock.at(beat) - origin)
        tones = tuple(Tone(n["midi"], n["velocity"], n["voice"],
                           max(.001, clock.at(beat + n["duration"], True) - clock.at(beat)))
                      for n in sorted(notes, key=lambda n: n["midi"]))
        if tones:
            attacks.append(Attack(seconds, beat, tones))
    if not attacks:
        raise ValueError("所选位置之后没有音符。")
    sections = [(max(0, clock.at(s["beat"]) - origin), s["name"], s["direction"])
                for s in song["sections"] if s["beat"] >= offset]
    current = [s for s in song["sections"] if s["beat"] <= offset]
    if current:
        sections.insert(0, (0, current[-1]["name"], current[-1]["direction"]))
    duration = max(attacks[-1].seconds + 2.3 / speed, max(a.seconds+t.duration for a in attacks for t in a.tones), clock.at(song["endBeat"]) - origin)
    return Plan(song["id"], song["title"], tuple(attacks), duration, offset,
                tuple(sorted(sections, key=lambda s: s[0])),
                {"notes": sum(len(a.tones) for a in attacks), "attacks": len(attacks),
                 "max_chord": max(len(a.tones) for a in attacks), "close_support_omitted": 0})


def diagnostic_plan() -> Plan:
    pitches = [(60,)] * 5 + [(60, 64, 67), (61, 65, 68)]
    attacks = tuple(Attack(i * .75, i, tuple(Tone(p, (40,60,80,100,120,78,92)[i], "melody", .35) for p in ps)) for i, ps in enumerate(pitches))
    return Plan("diagnostic", "FreePiano 力度与和弦试音", attacks, 6.5, 0,
                ((0, "弱奏 → 强奏 · 黑键 · 完整和弦", "前五音逐渐增强，再测试两组和弦；FreePiano 原生播放。"),), {})


def seek_plan(plan: Plan, seconds: float) -> Plan:
    """Slice an already timed plan, retaining rests, tempo and remaining holds."""
    if not math.isfinite(seconds) or not 0 <= seconds <= plan.duration:
        raise ValueError("播放位置超出曲目时长。")
    if seconds == 0:
        return plan
    groups = {}
    beats = {}
    for attack in plan.attacks:
        for tone in attack.tones:
            end = attack.seconds + tone.duration
            if end <= seconds:
                continue
            at = max(0.0, attack.seconds-seconds)
            groups.setdefault(at, {})[tone.midi] = replace(tone, duration=end-max(seconds, attack.seconds))
            beats[at] = attack.beat
    attacks = tuple(Attack(at, beats[at], tuple(sorted(tones.values(), key=lambda t: t.midi)))
                    for at, tones in sorted(groups.items()))
    previous = [s for s in plan.sections if s[0] <= seconds]
    sections = [(0, previous[-1][1], previous[-1][2])] if previous else []
    sections.extend((at-seconds, name, direction) for at, name, direction in plan.sections if at > seconds)
    stats = dict(plan.stats)
    stats.update(notes=sum(len(a.tones) for a in attacks), attacks=len(attacks),
                 max_chord=max((len(a.tones) for a in attacks), default=0), seek_seconds=seconds)
    return replace(plan, attacks=attacks, duration=plan.duration-seconds, sections=tuple(sections), stats=stats)
