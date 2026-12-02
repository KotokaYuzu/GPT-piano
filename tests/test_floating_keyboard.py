import threading
import unittest
from collections import deque
from types import SimpleNamespace
from unittest.mock import Mock

from piano.floating_keyboard import (ROWS, FloatingKeyboard, clean_settings,
                                    desktop_bounds, fit_position, recover_position)
from piano.keymap import KEYS
from piano.music import Attack, Plan, Tone
from piano.player import perform
from piano.windows import Cancelled
from test_piano import FakeClock, FakeOutput


class FloatingTransportTests(unittest.TestCase):
    def test_three_monitors_allow_negative_and_right_screen_positions(self):
        areas = ((0, 0, 1920, 1080), (-1920, 7, 0, 1087), (1920, 8, 3456, 872))
        bounds = desktop_bounds(areas)
        for position in ((-1800, 200), (2200, 250), (-500, 350)):
            self.assertEqual(fit_position(*position, 1000, 400, bounds), position)
            self.assertEqual(recover_position(*position, 1000, 400, areas), position)
        f = FloatingKeyboard.__new__(FloatingKeyboard)
        f.settings = clean_settings({'x': -1800, 'y': 200})
        f.x, f.y, f.width = -1800, 200, 1000
        self.assertEqual(f.export_settings()['x'], -1800)

    def test_above_monitor_and_disconnected_saved_screen_recover(self):
        areas = ((0, 0, 1920, 1080), (0, -1080, 1920, 0))
        self.assertEqual(fit_position(300, -900, 1000, 400, desktop_bounds(areas)), (300, -900))
        self.assertEqual(recover_position(-1800, 200, 1000, 400, areas), (0, 200))
        # An empty corner of an L-shaped desktop must not strand the overlay.
        self.assertEqual(recover_position(-1800, -900, 1000, 400,
                         ((-1920, 0, 0, 1080), (0, -1080, 1920, 0))), (-1800, 0))

    def test_native_mouse_callback_never_calls_tk_and_coalesces_motion(self):
        f = FloatingKeyboard.__new__(FloatingKeyboard)
        f._native_user = Mock()
        f._native_events, f._native_errors = deque(), deque()
        f.root = Mock()
        for _ in range(500):
            f._dispatch(1, 0x200, 1, 100)
        self.assertEqual(len(f._native_events), 1)
        self.assertFalse(f._native_errors)
        self.assertEqual(f.root.mock_calls, [])
        f._dispatch(1, 0x202, 0, 100)
        self.assertEqual([e[0] for e in f._native_events], [0x200, 0x202])

    def test_cached_highlights_keep_static_pixels_and_controls(self):
        from PIL import Image, ImageDraw, ImageFont, ImageFilter
        f = FloatingKeyboard.__new__(FloatingKeyboard)
        f.Image, f.Draw, f.Font, f.Filter = Image, ImageDraw, ImageFont, ImageFilter
        f.root = SimpleNamespace(state=lambda: 'normal')
        f.width, f.height, f.settings, f._fonts = 1000, 400, clean_settings(None), {}
        f.work_areas = ((0, 0, 1920, 1080),)
        f.hover, f.panel, f.active_keys = True, False, set()
        base = f.render()
        f.active_keys = {'D'}
        pressed = f.render()
        cached_tile = f._key_tiles['D'][1]
        self.assertNotEqual(base.tobytes(), pressed.tobytes())
        f.render()
        self.assertIs(f._key_tiles['D'][1], cached_tile)
        f.active_keys = set()
        self.assertEqual(base.tobytes(), f.render().tobytes())
        f.panel = True
        f.render()
        self.assertEqual(set(f.sliders), {'brightness', 'stroke', 'scale'})
        f.settings['stroke'] = 3
        f.render()
        self.assertFalse(f._key_tiles)

    def plan(self, attacks, duration=3):
        return Plan('overlay-test', 'Overlay test', tuple(attacks), duration, 0,
                    ((0, 'test', ''),), {})

    def run_plan(self, plan, report=None):
        clock = FakeClock()
        output = FakeOutput(clock)
        events = []
        stop = threading.Event()
        def emit(tag, data):
            events.append((tag, data, clock.now()))
            if report:
                report(tag, data, stop)
        perform(plan, 2, lambda: output, stop, emit, clock=clock)
        return events, output

    def test_all_actual_freepiano_keys_exist_in_overlay(self):
        keys = [key for row in ROWS for key, *_ in row]
        self.assertEqual(len(keys), 61)
        self.assertEqual(len(set(keys)), 61)
        self.assertTrue(set(KEYS) <= set(keys))
        self.assertTrue(all(sum(item[2] for item in row) == 15 for row in ROWS))

    def test_chord_releases_independently_and_long_tone_stays_lit(self):
        plan = self.plan([Attack(0, 0, (Tone(60, 90, 'melody', 2), Tone(64, 70, 'bass', .5)))])
        events, output = self.run_plan(plan)
        keys = [(data, when) for tag, data, when in events if tag == 'keys']
        self.assertEqual([data for data, _ in keys], [(60, 64), (60,), (), ()])
        self.assertAlmostEqual(keys[1][1] - keys[0][1], .485)
        self.assertAlmostEqual(keys[2][1] - keys[0][1], 1.94)
        self.assertTrue(output.closed)

    def test_stale_release_does_not_clear_repeated_note(self):
        plan = self.plan([Attack(0, 0, (Tone(60, 90, 'melody', 2),)),
                          Attack(.5, 1, (Tone(60, 80, 'melody', 2),))])
        events, _ = self.run_plan(plan)
        keys = [(data, when) for tag, data, when in events if tag == 'keys']
        self.assertEqual([data for data, _ in keys], [(60,), (), ()])
        self.assertAlmostEqual(keys[1][1] - keys[0][1], 2.44)

    def test_cancellation_clears_all_keys(self):
        plan = self.plan([Attack(0, 0, (Tone(60, 90, 'melody', 2),))])
        seen = []
        stop, clock = threading.Event(), FakeClock()
        output = FakeOutput(clock)
        def emit(tag, data):
            seen.append((tag, data))
            if tag == 'keys' and data:
                stop.set()
        with self.assertRaises(Cancelled):
            perform(plan, 2, lambda: output, stop, emit, clock=clock)
        self.assertEqual(seen[-1], ('keys', ()))
        self.assertTrue(output.closed)

    def test_saved_visual_options_are_bounded_and_recover_from_invalid_values(self):
        values = clean_settings({'brightness': -100, 'stroke': 'bad', 'scale': float('nan'), 'x': None})
        self.assertEqual(values['brightness'], 0)
        self.assertEqual(values['stroke'], 1.8)
        self.assertEqual(values['scale'], 100)
        self.assertEqual(values['x'], -1)
        self.assertEqual(clean_settings(None)['brightness'], 46)


if __name__ == '__main__':
    unittest.main()
