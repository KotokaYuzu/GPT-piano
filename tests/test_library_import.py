import copy
import json
import tempfile
import unittest
from pathlib import Path

import mido

from piano.library import LocalLibrary, normalize_song
from piano.music import compile_plan


def example():
    return dict(title="导入测试", bpm=100, score=[
        dict(at=0, midi=60, duration=.8, velocity=64, voice="melody"),
        dict(at=1, midi=67, duration=1, velocity=83, voice="harmony")])


class LibraryImportTests(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory()
        self.root = Path(self.temporary.name)
        self.library = LocalLibrary(self.root / "曲库")

    def tearDown(self):
        self.temporary.cleanup()

    def write_json(self, value, name="曲谱.json"):
        path = self.root / name
        path.write_text(json.dumps(value, ensure_ascii=False), encoding="utf-8-sig")
        return path

    def test_json_persists_without_original_and_compiles(self):
        path = self.write_json(example())
        songs, warnings = self.library.import_file(path)
        self.assertFalse(warnings)
        self.assertEqual(songs[0]["score"][1]["velocity"], 83)
        original_bytes = path.read_bytes()
        path.unlink()
        reopened = LocalLibrary(self.library.directory).load()
        self.assertEqual(reopened, songs)
        copied = self.library.directory / reopened[0]["source"]["localFile"]
        self.assertEqual(copied.read_bytes(), original_bytes)
        self.assertEqual(compile_plan(reopened[0]).stats["notes"], 2)

    def test_duplicate_does_not_rewrite_index(self):
        path = self.write_json(example())
        self.library.import_file(path)
        before = self.library.index.read_bytes()
        songs, warnings = self.library.import_file(path)
        self.assertEqual(songs, [])
        self.assertTrue(warnings)
        self.assertEqual(self.library.index.read_bytes(), before)

    def test_batch_json_assigns_unique_ids_and_ignores_supplied_ids(self):
        raw = example()
        raw["id"] = "window-lights"
        songs, _ = self.library.import_file(self.write_json({"songs": [raw, raw]}))
        self.assertEqual(len(songs), 2)
        self.assertNotEqual(songs[0]["id"], songs[1]["id"])
        self.assertTrue(all(s["id"].startswith("local-") for s in songs))

    def test_invalid_song_leaves_existing_library_unchanged(self):
        self.library.import_file(self.write_json(example()))
        before = self.library.index.read_bytes()
        bad = example()
        bad["score"][0]["duration"] = 0
        with self.assertRaises(ValueError):
            self.library.import_file(self.write_json([example(), bad], "坏谱.json"))
        self.assertEqual(self.library.index.read_bytes(), before)

    def test_rejects_invalid_numbers_voices_tempos_and_sources(self):
        mutations = [
            lambda s: s["score"][0].update(at=float("nan")),
            lambda s: s["score"][0].update(midi=True),
            lambda s: s["score"][0].update(velocity=0),
            lambda s: s["score"][0].update(voice=[]),
            lambda s: s.update(tempo=[dict(beat=0, bpm=100), dict(beat=0, bpm=90)]),
            lambda s: s.update(bpm=0),
            lambda s: s.update(startBeat=1),
            lambda s: s.update(endBeat=1),
            lambda s: s.update(source=dict(url="file:///C:/Windows/notepad.exe")),
        ]
        for mutate in mutations:
            with self.subTest(mutation=mutate):
                raw = copy.deepcopy(example())
                mutate(raw)
                with self.assertRaises(ValueError):
                    normalize_song(raw, "测试")

    def test_rejects_score_exceeding_keyboard_capacity(self):
        raw = example()
        raw["score"] = [dict(at=i, midi=i+21, duration=.5, velocity=76) for i in range(55)]
        with self.assertRaisesRegex(ValueError, "键位不足"):
            normalize_song(raw, "范围")

    def test_midi_preserves_notes_velocities_tempo_and_skips_drums(self):
        midi = mido.MidiFile(type=1, ticks_per_beat=480)
        tempo = mido.MidiTrack([mido.MetaMessage("set_tempo", tempo=500000, time=0),
                                mido.MetaMessage("set_tempo", tempo=600000, time=480)])
        track = mido.MidiTrack([
            mido.Message("control_change", control=64, value=127, time=0),
            mido.Message("note_on", note=60, velocity=57, time=0),
            mido.Message("note_on", channel=9, note=36, velocity=90, time=0),
            mido.Message("note_off", note=60, time=240),
            mido.Message("note_on", note=67, velocity=89, time=240),
            mido.Message("note_on", note=67, velocity=0, time=480)])
        midi.tracks.extend([tempo, track])
        path = self.root / "速度与力度.MID"
        midi.save(path)
        songs, warnings = self.library.import_file(path)
        score = songs[0]["score"]
        self.assertEqual([(n["at"], n["duration"], n["velocity"]) for n in score],
                         [(0, .5, 57), (1, 1, 89)])
        self.assertEqual([t["bpm"] for t in songs[0]["tempo"]], [120, 100])
        plan = compile_plan(songs[0])
        self.assertAlmostEqual(plan.attacks[1].seconds, .5)
        self.assertAlmostEqual(plan.attacks[1].tones[0].duration, .6)
        self.assertEqual(len(warnings), 2)
        self.assertFalse(songs[0]["melodyAvailable"])

    def test_midi_missing_note_off_is_rejected(self):
        midi = mido.MidiFile()
        midi.tracks.append(mido.MidiTrack([mido.Message("note_on", note=60, velocity=70)]))
        path = self.root / "未松键.mid"
        midi.save(path)
        with self.assertRaisesRegex(ValueError, "Note Off"):
            self.library.import_file(path)
        self.assertFalse(self.library.index.exists())

    def test_type_two_and_non_score_files_are_rejected(self):
        midi = mido.MidiFile(type=2)
        midi.tracks.append(mido.MidiTrack())
        path = self.root / "异步.mid"
        midi.save(path)
        with self.assertRaisesRegex(ValueError, "Type 2"):
            self.library.import_file(path)
        with self.assertRaisesRegex(ValueError, "PDF"):
            self.library.import_file(self.root / "谱.pdf")

    def test_corrupt_local_index_is_preserved_and_not_overwritten(self):
        self.library.directory.mkdir()
        self.library.index.write_text("corrupt", encoding="utf-8")
        with self.assertRaises(ValueError):
            self.library.import_file(self.write_json(example()))
        self.assertEqual(self.library.index.read_text("utf-8"), "corrupt")


if __name__ == "__main__":
    unittest.main()
