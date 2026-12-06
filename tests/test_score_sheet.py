import json
import pathlib
import unittest

from piano.music import Attack, Plan, Tone, compile_plan
from piano.sheet import OUT_OF_RANGE, build_autopiano_sheet, midi_to_autopiano

ROOT = pathlib.Path(__file__).resolve().parent.parent


class ScoreSheetTests(unittest.TestCase):
    def test_autopiano_boundaries_and_out_of_range_placeholder(self):
        self.assertEqual(midi_to_autopiano(36), ("1", True))
        self.assertEqual(midi_to_autopiano(37), ("!", True))
        self.assertEqual(midi_to_autopiano(60), ("t", True))
        self.assertEqual(midi_to_autopiano(61), ("T", True))
        self.assertEqual(midi_to_autopiano(96), ("m", True))
        self.assertEqual(midi_to_autopiano(35), (OUT_OF_RANGE, False))
        self.assertEqual(midi_to_autopiano(97), (OUT_OF_RANGE, False))

    def test_chord_merging_and_out_of_range_markers(self):
        plan = Plan(
            "demo",
            "Demo",
            (
                Attack(0.0, 0.0, (Tone(30, 70, "piano", 0.5),)),
                Attack(0.02, 0.04, (Tone(60, 80, "piano", 0.5), Tone(64, 80, "piano", 0.5))),
                Attack(0.5, 1.0, (Tone(100, 70, "piano", 0.4),)),
                Attack(1.8, 3.6, (Tone(61, 75, "piano", 0.5),)),
            ),
            2.5,
            0.0,
            ((0.0, "前奏", ""),),
            {},
        )
        sheet = build_autopiano_sheet(plan, title="测试曲", bpm=120)
        self.assertEqual(sheet["totalNotes"], 5)
        self.assertEqual(sheet["inRangeNotes"], 3)
        self.assertEqual(sheet["outOfRangeNotes"], 2)
        self.assertEqual(sheet["coverage"], 60)
        self.assertEqual(sheet["sections"][0]["name"], "前奏")
        # First chord merges 30 (out-of-range ○), 60 (t), 64 (u) -> [○tu]
        self.assertIn("[○tu]", sheet["sections"][0]["lines"][0])
        # Standalone out-of-range note 100 -> ○
        self.assertIn("○", sheet["sections"][0]["lines"][0])
        # Black key 61 -> T after phrase break
        self.assertEqual(sheet["sections"][0]["lines"][1], "T")

    def test_all_library_songs_generate_valid_sheets(self):
        songs = json.loads((ROOT / "data/songs.json").read_text(encoding="utf-8"))
        self.assertGreaterEqual(len(songs), 2)
        for song in songs:
            plan = compile_plan(song, 1.0, False, None, False)
            sheet = build_autopiano_sheet(plan, title=song["title"], bpm=song.get("bpm", 120))
            self.assertGreater(sheet["totalNotes"], 0, song["id"])
            self.assertGreater(len(sheet["sections"]), 0, song["id"])
            self.assertIn(song["title"], sheet["plainText"])

    def test_remove_imported_song_keeps_user_file_on_disk(self):
        import tempfile
        from piano.library import LocalLibrary

        with tempfile.TemporaryDirectory() as td:
            root = pathlib.Path(td)
            user_file = root / "my_song.json"
            user_file.write_text(json.dumps({
                "title": "测试导入曲",
                "bpm": 100,
                "score": [{"at": 0, "midi": 60, "duration": 1.0, "velocity": 80}],
            }), encoding="utf-8")
            lib = LocalLibrary(root / "imported")
            imported, _ = lib.import_file(user_file)
            self.assertEqual(len(imported), 1)
            song_id = imported[0]["id"]

            removed = lib.remove_song(song_id)
            self.assertEqual(removed["title"], "测试导入曲")
            self.assertEqual(lib.load(), [])
            # Original user file MUST remain untouched on disk and restorable
            self.assertTrue(user_file.is_file())
            history = lib.list_removed()
            self.assertEqual(len(history), 1)
            self.assertTrue(history[0]["canRestore"])

            restored, _ = lib.restore_removed(song_id)
            self.assertEqual(len(restored), 1)
            self.assertEqual(len(lib.load()), 1)
            self.assertEqual(lib.list_removed(), [])

            # Remove again, then delete the user's original file -> cannot restore
            lib.remove_song(restored[0]["id"])
            user_file.unlink()
            history2 = lib.list_removed()
            self.assertEqual(len(history2), 1)
            self.assertFalse(history2[0]["canRestore"])
            with self.assertRaises(ValueError):
                lib.restore_removed(restored[0]["id"])
            lib.forget_removed(restored[0]["id"])
            self.assertEqual(lib.list_removed(), [])

            with self.assertRaises(ValueError):
                lib.remove_song("window-lights")


if __name__ == "__main__":
    unittest.main()
