import copy
import json
import math
import statistics
import io
import mido
import threading
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace

from piano.music import Attack, Plan, ScoreClock, Tone, compile_plan, diagnostic_plan, load_library
from piano.player import perform, MANUAL_SETUP_SECONDS
from piano.windows import Cancelled, WindowsAPI, FreePianoOutput
from piano.keymap import make_keymap, pitch_mapping
from piano.native_midi import render_midi, reset_midi, LEAD_IN
from piano.layout import MANUAL_KEYS

ROOT = Path(__file__).resolve().parents[1]


class FakeClock:
    def __init__(self, after_wait=None):
        self.seconds = 0.0
        self.after_wait = after_wait

    def now(self):
        return self.seconds

    def wait_until(self, deadline, stop, interrupted, check=None):
        if check:
            check()
        if stop.is_set() or interrupted():
            raise Cancelled()
        self.seconds = max(self.seconds, deadline)
        if self.after_wait:
            self.after_wait(self.seconds)
        if stop.is_set():
            raise Cancelled()


class FakeOutput:
    def __init__(self, clock, fail=False):
        self.clock, self.fail = clock, fail
        self.closed = False
        self.started = False
        self.started_at = None
        self.plan = None
        self.pedal_events = []

    def prepare(self, plan, **options):
        self.plan = plan
        self.data = render_midi(plan, **options)

    def start(self):
        if self.fail:
            raise RuntimeError("native import failed")
        self.started = True
        self.started_at = self.clock.now()

    def on(self, midi, velocity):
        if self.fail: raise RuntimeError("native input failed")
        self.serial = getattr(self, "serial", 0) + 1
        return self.serial

    def off(self, midi, generation):
        pass

    def pedal(self, down):
        self.pedal_events.append((self.clock.now(), down))

    def check(self):
        pass

    def close(self):
        self.closed = True


def midi_events(data):
    elapsed = 0.
    result = []
    for message in mido.MidiFile(file=io.BytesIO(data)):
        elapsed += message.time
        result.append((elapsed,message))
    return result


class MusicTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.songs = load_library(ROOT / "data/public-songs.json")
        cls.by_id = {s["id"]: s for s in cls.songs}

    def test_actual_freepiano_default_key_map(self):
        self.assertEqual(MANUAL_KEYS[60], "Q")
        self.assertEqual(MANUAL_KEYS[48], "A")
        self.assertEqual(MANUAL_KEYS[36], "Z")
        self.assertNotIn(61, MANUAL_KEYS)

    def test_all_reference_attacks_and_chord_tones_survive_transport(self):
        for song in self.songs:
            plan = compile_plan(song)
            expected = {(n["at"], n["midi"]) for n in song["score"]}
            actual = {(a.beat, n.midi) for a in plan.attacks for n in a.tones}
            self.assertEqual(actual, expected)
            self.assertEqual(plan.stats["notes"], len(song["score"]))
            self.assertEqual(plan.stats["close_support_omitted"], 0)

    def test_analytic_tempo_curve_and_boundary_breath(self):
        song = dict(bpm=120, tempo=[dict(beat=0, bpm=120), dict(beat=4, bpm=60)], breaths=[dict(beat=4, seconds=.2)])
        clock = ScoreClock(song)
        expected = -4 * math.log(.5)
        self.assertAlmostEqual(clock.at(4, True), expected)
        self.assertAlmostEqual(clock.at(4), expected + .2)
        self.assertAlmostEqual(ScoreClock(song, .8).at(4), (expected + .2) / .8)

    def test_plans_are_deterministic_and_options_work(self):
        for song in self.songs:
            self.assertEqual(compile_plan(song), compile_plan(song))
            slow = compile_plan(song, .8)
            normal = compile_plan(song)
            self.assertAlmostEqual(slow.duration, normal.duration / .8, places=4)
            if song["melodyAvailable"]:
                melody = compile_plan(song, melody_only=True)
                self.assertTrue(all(n.voice == "melody" for a in melody.attacks for n in a.tones))
        song = self.by_id["window-lights"]
        target_beat = song["sections"][2]["beat"]
        target = compile_plan(song, start_beat=target_beat)
        self.assertEqual(target.start_beat, target_beat)
        self.assertAlmostEqual(target.attacks[0].seconds, 0)

    def test_all_songs_can_schedule_full_length_without_real_keys(self):
        for song in self.songs:
            clock = FakeClock()
            output = FakeOutput(clock)
            plan = compile_plan(song)
            sent = perform(plan, 3, lambda: output, threading.Event(), lambda *_: None, clock=clock)
            self.assertEqual(sent, plan.stats["notes"])
            self.assertTrue(output.started)
            self.assertEqual(sum(m.type=="note_on" for _,m in midi_events(output.data)),sent)
            self.assertTrue(output.closed)


class KeyboardMapTests(unittest.TestCase):
    def test_same_key_repeats_with_distinct_freepiano_velocities(self):
        plan=diagnostic_plan()
        with tempfile.TemporaryDirectory() as folder:
            path=Path(folder)/'performance.map'
            mapping=make_keymap(plan,path,volume=82)
            data=path.read_text(encoding='utf-8')
        key=mapping[60]
        self.assertIn('GroupCount\t1',data)
        self.assertIn('Volume\tSet\t82',data)
        self.assertIn('Octave\tIn_0\tSet\t0',data)
        self.assertIn('Transpose\tIn_0\tSet\t0',data)
        self.assertIn('FollowKey\tIn_0\tSet\t0',data)
        self.assertIn('Sustain\tIn_0\tSet\t0',data)
        self.assertEqual([int(line.rsplit('\t',1)[1]) for line in data.splitlines()
                          if line.startswith(f'Keydown\t{key}\tVelocity\tIn_0\tSet\t')][:5],
                         [40,60,80,100,120])
        self.assertEqual(data.count(f'Keydown\t{key}\tNote\tIn_0\tC4'),6)
        self.assertNotIn('Keyup\t',data)

    def test_score_range_and_flat_source_has_neutral_touch(self):
        songs = load_library(ROOT / "data/public-songs.json")
        demo = next(song for song in songs if song["id"] == "four-note-demo")
        for note in demo["score"]:
            note["velocity"] = 60
        flat = compile_plan(demo)
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "flat.map"
            make_keymap(flat, path)
            values=[int(line.rsplit('\t',1)[1]) for line in path.read_text(encoding='utf-8').splitlines()
                    if '\tVelocity\tIn_0\tSet\t' in line and line.startswith('Keydown\t')]
        self.assertEqual(set(values), {76})
        edge=Plan('edge','edge',(Attack(0,0,(Tone(0,80,'piano',1),)),),2,0,(),{})
        with self.assertRaises(ValueError):pitch_mapping(edge,-1)

    def test_repeated_pitch_stale_release_does_not_cut_new_note(self):
        output=FreePianoOutput.__new__(FreePianoOutput)
        output.api=SimpleNamespace(user=SimpleNamespace(GetForegroundWindow=lambda:123))
        output.window=123;output.mapping={60:'A'};output.transpose=0
        output.held={};output.serial=0;output.check=lambda:None
        sent=[];output._send=lambda key,up=False:sent.append((key,up))
        old=output.on(60,40);new=output.on(60,100)
        output.off(60,old);output.off(60,new)
        self.assertEqual(sent,[('A',False),('A',True),('A',False),('A',True)])


class TransportTests(unittest.TestCase):
    def test_delay_range_and_native_launch_time(self):
        for delay in range(2,16):
            clock=FakeClock();output=FakeOutput(clock);seen=[]
            perform(diagnostic_plan(),delay,lambda:output,threading.Event(),lambda tag,data:seen.append((tag,data)),clock=clock)
            self.assertEqual([data for tag,data in seen if tag=="countdown"],list(range(delay,0,-1)))
            tags = [tag for tag, _ in seen]
            self.assertLess(tags.index("countdown"), tags.index("switching"))
            self.assertLess(tags.index("switching"), tags.index("manual_setup"))
            self.assertLess(tags.index("manual_setup"), tags.index("started"))
            self.assertEqual(output.started_at,delay)
            self.assertAlmostEqual(next(data for tag,data in seen if tag=="started"),delay+MANUAL_SETUP_SECONDS+LEAD_IN)
            self.assertTrue(output.closed)

    def test_invalid_delay_cannot_connect(self):
        for delay in (1,16,3.5,True,"3"):
            with self.assertRaises(ValueError):
                perform(diagnostic_plan(),delay,lambda:self.fail("opened"),threading.Event(),lambda *_:None)

    def test_optional_pedal_repedals_and_releases_in_keyboard_transport(self):
        clock=FakeClock();output=FakeOutput(clock)
        perform(diagnostic_plan(),3,lambda:output,threading.Event(),lambda *_:None,clock=clock,pedal=True)
        self.assertTrue(any(down for _,down in output.pedal_events))
        self.assertFalse(output.pedal_events[-1][1])

    def test_countdown_cancel_does_not_launch_music(self):
        stop=threading.Event();clock=FakeClock(lambda _:stop.set());output=FakeOutput(clock)
        with self.assertRaises(Cancelled):
            perform(diagnostic_plan(),3,lambda:output,stop,lambda *_:None,clock=clock)
        self.assertFalse(output.started)
        self.assertTrue(output.closed)

    def test_cancel_during_music_always_closes(self):
        stop=threading.Event();clock=FakeClock();output=FakeOutput(clock)
        def report(tag,_):
            if tag=="progress":stop.set()
        with self.assertRaises(Cancelled):
            perform(diagnostic_plan(),3,lambda:output,stop,report,clock=clock)
        self.assertTrue(output.started)
        self.assertTrue(output.closed)

    def test_import_failure_always_closes(self):
        clock=FakeClock();output=FakeOutput(clock,True)
        with self.assertRaises(RuntimeError):
            perform(diagnostic_plan(),3,lambda:output,threading.Event(),lambda *_:None,clock=clock)
        self.assertTrue(output.closed)


class NativeMidiTests(unittest.TestCase):
    def test_every_song_retains_notes_velocities_and_millisecond_timing(self):
        for song in load_library(ROOT/"data/public-songs.json"):
            plan=compile_plan(song)
            actual=[(at,m) for at,m in midi_events(render_midi(plan)) if m.type=="note_on"]
            expected=[(a.seconds+LEAD_IN,t) for a in plan.attacks for t in a.tones]
            self.assertEqual(len(actual),len(expected))
            for (at,msg),(target,tone) in zip(actual,expected):
                self.assertLessEqual(abs(at-target),.000501)
                self.assertEqual((msg.note,msg.velocity),(tone.midi,tone.velocity))

    def test_velocity_volume_transpose_and_pedal_are_independent(self):
        events=midi_events(render_midi(diagnostic_plan(),velocity=50,volume=80,transpose=-2,pedal=True))
        notes=[m for _,m in events if m.type=="note_on"]
        self.assertEqual(notes[0].note,58)
        self.assertEqual(notes[0].velocity,20)
        self.assertTrue(any(m.type=="control_change" and m.control==7 and m.value==80 for _,m in events))
        pedals=[(t,m.value) for t,m in events if m.type=="control_change" and m.channel==0 and m.control==64]
        self.assertTrue(any(v>0 for _,v in pedals))
        self.assertEqual(pedals[-1][1],0)

    def test_overlapping_repeated_pitch_has_no_stale_release(self):
        plan=Plan('repeat','Repeat',(Attack(0,0,(Tone(60,80,'piano',2),)),Attack(.5,1,(Tone(60,70,'piano',3),))),4,0,(),{})
        notes=[(round(t,3),m.type) for t,m in midi_events(render_midi(plan)) if m.type in ('note_on','note_off')]
        self.assertEqual(notes,[(.2,'note_on'),(.7,'note_off'),(.7,'note_on'),(3.7,'note_off')])

    def test_true_rests_release_generated_pedal(self):
        plan=Plan('rest','Rest',(Attack(0,0,(Tone(60,80,'piano',.4),)),Attack(2,2,(Tone(64,80,'piano',.4),))),3,0,(),{})
        values=[(round(t,3),m.value) for t,m in midi_events(render_midi(plan,pedal=True)) if m.type=='control_change' and m.control==64 and m.channel==0]
        self.assertIn((.6,0),values)
        self.assertFalse(any(.6<t<2.2 and v>0 for t,v in values))

    def test_full_midi_range_and_out_of_range_transpose(self):
        plan=Plan('range','Range',(Attack(0,0,(Tone(0,20,'piano',1),Tone(127,127,'piano',1))),),2,0,(),{})
        self.assertEqual([m.note for _,m in midi_events(render_midi(plan)) if m.type=='note_on'],[0,127])
        with self.assertRaises(ValueError):render_midi(plan,transpose=1)

    def test_stop_file_clears_all_channels_without_notes_on(self):
        messages=[m for _,m in midi_events(reset_midi())]
        self.assertFalse(any(m.type=='note_on' for m in messages))
        for channel in range(16):
            for controller in (64,120,123):
                self.assertTrue(any(m.type=='control_change' and m.channel==channel and m.control==controller and m.value==0 for m in messages))
        self.assertEqual(sum(m.type=='note_off' for m in messages),128)


if __name__ == '__main__':
    unittest.main(verbosity=2)
