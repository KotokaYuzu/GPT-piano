"""Validated, non-executable MIDI/JSON imports with persistent local copies."""
from __future__ import annotations

import copy
import hashlib
import json
import math
import os
import tempfile
from collections import defaultdict, deque
from datetime import datetime
from pathlib import Path

from .keymap import pitch_mapping
from .music import compile_plan

MAX_FILE_BYTES = 32 * 1024 * 1024
MAX_NOTES = 200_000


def atomic_json(path: Path, value):
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = None
    try:
        with tempfile.NamedTemporaryFile(mode="w", encoding="utf-8", dir=path.parent,
                                         suffix=".tmp", delete=False) as handle:
            temporary = Path(handle.name)
            json.dump(value, handle, ensure_ascii=False, indent=2, allow_nan=False)
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(temporary, path)
    finally:
        if temporary and temporary.exists():
            temporary.unlink()


def number(value, label, minimum=0, maximum=None):
    if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value):
        raise ValueError(f"{label} 必须是有限数字。")
    if value < minimum or (maximum is not None and value > maximum):
        raise ValueError(f"{label} 超出允许范围。")
    return value


def normalize_song(raw, fallback_title):
    if not isinstance(raw, dict):
        raise ValueError("JSON 中每首曲子必须是对象。")
    title = raw.get("title", fallback_title)
    if not isinstance(title, str) or not title.strip() or len(title) > 160:
        raise ValueError("title 必须是 1～160 字的曲名。")
    score = raw.get("score")
    if not isinstance(score, list) or not score or len(score) > MAX_NOTES:
        raise ValueError("score 必须是非空音符数组，最多 200000 个音符。")
    notes = []
    for i, n in enumerate(score, 1):
        if not isinstance(n, dict):
            raise ValueError(f"第 {i} 个音符必须是对象。")
        at = number(n.get("at"), f"第 {i} 音 at")
        duration = number(n.get("duration"), f"第 {i} 音 duration")
        pitch = number(n.get("midi"), f"第 {i} 音 midi", 0, 127)
        velocity = number(n.get("velocity", 76), f"第 {i} 音 velocity", 1, 127)
        if duration <= 0 or not isinstance(pitch, int) or not isinstance(velocity, int):
            raise ValueError(f"第 {i} 音：duration 要大于 0，midi 和 velocity 要为整数。")
        voice = n.get("voice", "piano")
        if not isinstance(voice, str) or not voice or len(voice) > 80:
            raise ValueError(f"第 {i} 音 voice 必须是声部名称。")
        notes.append(dict(at=at, duration=duration, midi=pitch, velocity=velocity, voice=voice))
    notes.sort(key=lambda n: (n["at"], n["midi"]))
    bpm = number(raw.get("bpm", 120), "bpm", 15, 300)
    tempo = raw.get("tempo", [{"beat": 0, "bpm": bpm}])
    if not isinstance(tempo, list) or not tempo:
        raise ValueError("tempo 必须是非空数组。")
    marks, last = [], -1
    for mark in tempo:
        if not isinstance(mark, dict):
            raise ValueError("tempo 内的速度标记必须是对象。")
        beat = number(mark.get("beat"), "tempo.beat")
        if beat <= last:
            raise ValueError("tempo.beat 必须按时间严格递增。")
        curve = mark.get("curve", raw.get("tempoDefault", "step"))
        if curve not in ("step", "linear"):
            raise ValueError("速度 curve 只接受 step 或 linear。")
        marks.append(dict(beat=beat, bpm=number(mark.get("bpm"), "tempo.bpm", 15, 300), curve=curve))
        last = beat
    if marks[0]["beat"] != 0:
        marks.insert(0, dict(beat=0, bpm=bpm, curve="step"))
    start = number(raw.get("startBeat", notes[0]["at"]), "startBeat")
    end = max(n["at"] + n["duration"] for n in notes)
    if start > notes[0]["at"]:
        raise ValueError("startBeat 不能跳过开头音符。")
    end = number(raw.get("endBeat", end), "endBeat", end)
    sections = raw.get("sections", [dict(beat=start, name="从曲谱开头", direction="按导入曲谱演奏。")])
    if not isinstance(sections, list):
        raise ValueError("sections 必须是数组。")
    for section in sections:
        if not isinstance(section, dict):
            raise ValueError("sections 内的段落标记必须是对象。")
        number(section.get("beat"), "sections.beat", 0, end)
        if not isinstance(section.get("name"), str) or not isinstance(section.get("direction", ""), str):
            raise ValueError("段落需要 name 和 direction 文字。")
    breaths = raw.get("breaths", [])
    if not isinstance(breaths, list):
        raise ValueError("breaths 必须是数组。")
    for breath in breaths:
        if not isinstance(breath, dict):
            raise ValueError("breaths 内的标记必须是对象。")
        number(breath.get("beat"), "breaths.beat", 0, end)
        number(breath.get("seconds"), "breaths.seconds", 0, 30)
    source = raw.get("source", {})
    if not isinstance(source, dict):
        raise ValueError("source 必须是对象。")
    source = {k: v for k, v in source.items() if k in ("url", "author", "description") and isinstance(v, str)}
    if source.get("url") and not source["url"].startswith(("https://", "http://")):
        raise ValueError("谱源 url 只接受 http/https 网页链接。")
    song = dict(id="import-preview", title=title.strip(), subtitle="本地导入曲谱", score=notes,
                bpm=marks[0]["bpm"], tempo=marks, tempoDefault="step",
                startBeat=start, endBeat=end, breaths=breaths,
                sections=[dict(beat=s["beat"], name=s["name"], direction=s.get("direction", ""))
                          for s in sorted(sections, key=lambda s: s["beat"])],
                source=source, edition="本地导入谱", arrangement="保留文件中的音高、起音、时值和力度；不自动补写伴奏。",
                listSubtitle="本地导入 · 完整声部", melodyAvailable=any(n["voice"] == "melody" for n in notes))
    plan = compile_plan(song)
    pitch_mapping(plan)
    return song


def read_midi(path):
    import mido
    midi = mido.MidiFile(path)
    if midi.type == 2:
        raise ValueError("暂不支持异步 MIDI Type 2，请先导出为 Type 0 或 Type 1。")
    if midi.ticks_per_beat <= 0:
        raise ValueError("暂不支持 SMPTE MIDI，请导出为按拍计时的 MIDI。")
    tick, notes = 0, []
    active = defaultdict(deque)
    tempos = {0: 120}
    ignored_drums = ignored_controls = 0
    for msg in mido.merge_tracks(midi.tracks):
        tick += msg.time
        beat = tick / midi.ticks_per_beat
        if msg.type == "set_tempo":
            tempos[beat] = mido.tempo2bpm(msg.tempo)
        elif msg.type in ("note_on", "note_off"):
            if msg.channel == 9:
                ignored_drums += msg.type == "note_on" and msg.velocity > 0
                continue
            key = msg.channel, msg.note
            if msg.type == "note_on" and msg.velocity > 0:
                active[key].append((beat, msg.velocity))
            elif active[key]:
                at, velocity = active[key].popleft()
                if beat <= at:
                    raise ValueError("MIDI 含零时值音符，请在制谱软件中修正后导出。")
                notes.append(dict(at=at, midi=msg.note, duration=beat-at, velocity=velocity, voice="piano"))
                if len(notes) > MAX_NOTES:
                    raise ValueError("MIDI 超过 200000 个音符。")
        elif msg.type in ("control_change", "pitchwheel", "aftertouch", "polytouch"):
            ignored_controls += 1
    if any(active.values()):
        raise ValueError("MIDI 有缺少 Note Off 的音符，请在制谱软件中修正后重新导出。")
    warnings = []
    if ignored_drums:
        warnings.append(f"已跳过 {ignored_drums} 个打击乐音符")
    if ignored_controls:
        warnings.append("控制器/踏板/弯音消息未导入；踏板使用播放器现有开关")
    song = normalize_song(dict(title=path.stem, score=notes, bpm=tempos[0],
                               tempo=[dict(beat=b, bpm=v) for b, v in sorted(tempos.items())]), path.stem)
    song["listSubtitle"] = "MIDI 导入 · 钢琴声部"
    song["source"]["description"] = "全部非打击乐音轨合并为钢琴；保留起音、松键和力度，不推断旋律声部。"
    return [song], warnings


class LocalLibrary:
    def __init__(self, directory: Path):
        self.directory = Path(directory)
        self.index = self.directory / "library.json"
        self.removed_index = self.directory / "removed.json"

    def load(self):
        if not self.index.exists():
            return []
        raw = json.loads(self.index.read_text(encoding="utf-8-sig"))
        if not isinstance(raw, list):
            raise ValueError("本地曲库索引格式损坏，请保留文件并从备份恢复。")
        songs = []
        for item in raw:
            song = normalize_song(item, "导入曲目")
            song["id"] = item["id"]
            song["importInfo"] = item["importInfo"]
            song["source"].update(localFile=item["source"]["localFile"])
            song["listSubtitle"] = item.get("listSubtitle", song["listSubtitle"])
            songs.append(song)
        return songs

    def load_removed(self):
        if not self.removed_index.exists():
            return []
        try:
            raw = json.loads(self.removed_index.read_text(encoding="utf-8-sig"))
            return raw if isinstance(raw, list) else []
        except (OSError, ValueError):
            return []

    def list_removed(self):
        items = []
        for entry in self.load_removed():
            orig = entry.get("originalPath") or ""
            can_restore = bool(orig and Path(orig).is_file())
            items.append({
                "id": entry.get("id", ""),
                "title": entry.get("title", "已移除曲目"),
                "filename": entry.get("filename", ""),
                "originalPath": orig,
                "removedAt": entry.get("removedAt", ""),
                "canRestore": can_restore,
            })
        return items

    def import_file(self, path):
        path = Path(path)
        resolved = path.resolve()
        if path.suffix.lower() not in (".json", ".mid", ".midi"):
            raise ValueError("请选择 .mid、.midi 或 .json 曲谱；PDF、图片和音频不能直接弹奏。")
        if path.stat().st_size > MAX_FILE_BYTES:
            raise ValueError("单个曲谱文件不能超过 32 MB。")
        payload = path.read_bytes()
        digest = hashlib.sha256(payload).hexdigest()
        existing = self.load()
        if any(s["importInfo"]["sha256"] == digest for s in existing):
            return [], ["文件已经在曲库中，已跳过重复导入"]
        if path.suffix.lower() == ".json":
            raw = json.loads(payload.decode("utf-8-sig"))
            raw = raw.get("songs", raw) if isinstance(raw, dict) else raw
            raw = raw if isinstance(raw, list) else [raw]
            if not raw or len(raw) > 500:
                raise ValueError("一个 JSON 需要包含 1～500 首曲子。")
            songs = [normalize_song(item, path.stem) for item in raw]
            warnings = []
        else:
            songs, warnings = read_midi(path)
        sources = self.directory / "sources"
        sources.mkdir(parents=True, exist_ok=True)
        destination = sources / (digest + path.suffix.lower())
        destination.write_bytes(payload)
        for index, song in enumerate(songs):
            song["id"] = f"local-{digest[:20]}-{index}"
            song["importInfo"] = dict(sha256=digest, filename=path.name,
                                       originalPath=str(resolved),
                                       importedAt=datetime.now().astimezone().isoformat(timespec="seconds"))
            song["source"]["localFile"] = str(destination.relative_to(self.directory))
        atomic_json(self.index, existing + songs)
        # Clear any matching removed history entry for this file path / sha256.
        removed = self.load_removed()
        kept_removed = [r for r in removed if r.get("sha256") != digest and r.get("originalPath") != str(resolved)]
        if len(kept_removed) != len(removed):
            atomic_json(self.removed_index, kept_removed)
        return copy.deepcopy(songs), warnings

    def remove_song(self, song_id: str, fallback_root: Path | None = None) -> dict:
        """Remove an imported song entry from library.json without deleting any files on disk."""
        existing = self.load()
        target = next((s for s in existing if s["id"] == song_id), None)
        if target is None:
            raise ValueError("仅支持移除通过「添加文件」手动导入的曲目。")
        remaining = [s for s in existing if s["id"] != song_id]
        atomic_json(self.index, remaining)
        info = target.get("importInfo") or {}
        orig_path = info.get("originalPath") or ""
        if not orig_path and fallback_root and info.get("filename"):
            candidate = Path(fallback_root) / info["filename"]
            if candidate.is_file():
                orig_path = str(candidate.resolve())
        removed = [r for r in self.load_removed() if r.get("id") != song_id]
        removed.insert(0, {
            "id": song_id,
            "title": target["title"],
            "filename": info.get("filename", ""),
            "sha256": info.get("sha256", ""),
            "originalPath": orig_path,
            "removedAt": datetime.now().astimezone().isoformat(timespec="seconds"),
        })
        atomic_json(self.removed_index, removed[:50])
        return target

    def restore_removed(self, song_id: str):
        removed = self.load_removed()
        entry = next((r for r in removed if r.get("id") == song_id), None)
        if entry is None:
            raise ValueError("未找到该已移除记录。")
        orig = entry.get("originalPath") or ""
        if not orig or not Path(orig).is_file():
            raise ValueError("原文件已被删除或路径已变更，无法恢复。")
        songs, warnings = self.import_file(Path(orig))
        kept = [r for r in self.load_removed() if r.get("id") != song_id]
        atomic_json(self.removed_index, kept)
        return songs, warnings

    def forget_removed(self, song_id: str):
        removed = [r for r in self.load_removed() if r.get("id") != song_id]
        atomic_json(self.removed_index, removed)
