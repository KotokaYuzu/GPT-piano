import threading
import unittest

from piano.music import Attack, Plan, Tone, seek_plan, diagnostic_plan
from piano.player import perform


class FakeClock:
    def __init__(self):
        self.t = 0.0

    def now(self):
        return self.t

    def sleep(self, seconds):
        self.t += max(0.0, seconds)

    def wait_until(self, target, stop, interrupted, check):
        if stop.is_set() or interrupted():
            from piano.windows import Cancelled
            raise Cancelled()
        check()
        if target > self.t:
            self.t = target


class FakeOutput:
    def __init__(self, clock):
        self.clock = clock
        self.started = False
        self.closed = False
        self.serial = 0

    def prepare(self, plan, **options):
        pass

    def start(self):
        self.started = True

    def check(self):
        pass

    def on(self, midi, velocity):
        self.serial += 1
        return self.serial

    def off(self, midi, generation):
        pass

    def pedal(self, down):
        pass

    def close(self):
        self.closed = True


class SeekPlanTests(unittest.TestCase):
    def setUp(self):
        self.plan = Plan("seek", "定位测试", (
            Attack(0, 0, (Tone(48, 55, "bass", 4),)),
            Attack(2, 2, (Tone(60, 90, "melody", .5),)),
            Attack(5, 6, (Tone(67, 83, "melody", 1),)),
        ), 8, 0, ((0, "前奏", "柔和"), (4, "主歌", "流动")), dict(notes=3))

    def test_preserves_remaining_hold_then_future_onsets_and_velocities(self):
        result = seek_plan(self.plan, 3)
        self.assertEqual([a.seconds for a in result.attacks], [0, 2])
        self.assertEqual(result.attacks[0].tones[0], Tone(48, 55, "bass", 1))
        self.assertEqual(result.attacks[1].tones[0], Tone(67, 83, "melody", 1))
        self.assertEqual(result.duration, 5)
        self.assertEqual(result.sections, ((0, "前奏", "柔和"), (1, "主歌", "流动")))
        self.assertEqual(self.plan.attacks[0].tones[0].duration, 4)

    def test_seeking_into_rest_keeps_remaining_silence(self):
        result = seek_plan(self.plan, 4.5)
        self.assertEqual(result.attacks[0].seconds, .5)
        self.assertEqual(result.sections[0], (0, "主歌", "流动"))

    def test_exact_onset_and_end_boundaries(self):
        self.assertIs(seek_plan(self.plan, 0), self.plan)
        result = seek_plan(self.plan, 5)
        self.assertEqual(len(result.attacks), 1)
        self.assertEqual(result.attacks[0].seconds, 0)
        self.assertEqual(seek_plan(self.plan, 8).attacks, ())
        self.assertEqual(seek_plan(self.plan, 8).duration, 0)
        for value in (-1, 9, float("nan")):
            with self.assertRaises(ValueError):
                seek_plan(self.plan, value)

    def test_resume_still_prepares_and_closes_output_but_skips_countdown(self):
        clock = FakeClock()
        output = FakeOutput(clock)
        messages = []
        result = perform(diagnostic_plan(), 2, lambda: output, threading.Event(),
                         lambda tag, data: messages.append(tag), clock=clock, resume=True)
        self.assertEqual(result, 11)
        self.assertNotIn("countdown", messages)
        self.assertNotIn("manual_setup", messages)
        self.assertIn("started", messages)
        self.assertTrue(output.started)
        self.assertTrue(output.closed)


if __name__ == "__main__":
    unittest.main()
