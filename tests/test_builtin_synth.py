import threading
import unittest

from desktop_backend import BuiltinSynthOutput
from piano.music import diagnostic_plan
from piano.player import perform


class FakeClock:
    def __init__(self):
        self.t = 0.0

    def now(self):
        return self.t

    def wait_until(self, deadline, stop, interrupted, check=None):
        if stop.is_set() or interrupted():
            raise RuntimeError("cancelled")
        if check:
            check()
        if deadline > self.t:
            self.t = deadline


class BuiltinSynthOutputTests(unittest.TestCase):
    def test_builtin_output_emits_synth_events_and_immediate_perform(self):
        sent = []
        output = BuiltinSynthOutput(sent.append)
        events = []
        clock = FakeClock()

        count = perform(
            diagnostic_plan(),
            3,
            lambda: output,
            threading.Event(),
            lambda tag, data: events.append(tag),
            clock=clock,
            immediate=True,
            velocity=100,
            volume=105,
            transpose=2,
            pedal=True,
        )

        self.assertGreater(count, 0)
        self.assertNotIn("countdown", events)
        self.assertNotIn("manual_setup", events)
        self.assertIn("started", events)
        ops = [msg["synth"] for msg in sent]
        self.assertEqual(ops[0], "vol")
        self.assertEqual(sent[0]["vol"], 105)
        self.assertIn("on", ops)
        self.assertIn("off", ops)
        self.assertEqual(ops[-1], "reset")
        # Verify transpose (+2) was applied to C4 (60) -> D4 (62)
        on_midis = [msg["midi"] for msg in sent if msg["synth"] == "on"]
        self.assertIn(62, on_midis)

    def test_stale_generation_does_not_turn_off_retriggered_note(self):
        sent = []
        output = BuiltinSynthOutput(sent.append)
        output.prepare(diagnostic_plan(), velocity=100, volume=100, transpose=0)
        g1 = output.on(60, 80)
        g2 = output.on(60, 90)
        output.off(60, g1)
        self.assertEqual([m for m in sent if m["synth"] == "off"], [])
        output.off(60, g2)
        self.assertEqual(len([m for m in sent if m["synth"] == "off"]), 1)

    def test_short_black_key_bass_pickup_keeps_sustain_until_next_chord(self):
        from piano.music import Attack, Plan, Tone
        from piano.native_midi import pedal_intervals

        plan = Plan(
            "pickup",
            "Pickup",
            (
                Attack(0.0, 0.0, (Tone(44, 45, "piano", 0.06), Tone(51, 49, "piano", 0.06))),
                Attack(0.55, 1.0, (Tone(54, 40, "piano", 1.2), Tone(82, 50, "piano", 0.25))),
                Attack(2.24, 4.0, (Tone(46, 42, "piano", 1.5), Tone(87, 55, "piano", 0.3))),
            ),
            4.0,
            0.0,
            (),
            {},
        )
        peds = pedal_intervals(plan)
        self.assertEqual(len(peds), 2)
        self.assertAlmostEqual(peds[0][0], 0.0, places=3)
        self.assertAlmostEqual(peds[0][1], 2.24, places=3)
        self.assertAlmostEqual(peds[1][0], 2.24, places=3)


if __name__ == "__main__":
    unittest.main()
