"""Desktop IPC. The native transport owns timing and releases FreePiano on exit."""
import json
import math
import os
import subprocess
import sys
import threading
import time
import traceback
from pathlib import Path
from queue import Empty, Queue, SimpleQueue

from piano.keymap import pitch_mapping
from piano.library import LocalLibrary, atomic_json
from piano.music import compile_plan, diagnostic_plan, load_library, seek_plan
from piano.player import perform
from piano.sheet import build_autopiano_sheet
from piano.windows import Cancelled, FreePianoOutput, WindowsAPI

RESOURCE = Path(__file__).resolve().parent
ORIGINAL = '对照版本'
BEGINNING = '从头开始'


def number(value, low, high):
    if type(value) not in (int, float) or not math.isfinite(value) or not low <= value <= high:
        raise ValueError('演奏设置或进度超出范围。')
    return value


class BuiltinSynthOutput:
    """Routes performance note and pedal events directly to the C# MeltySynth host."""
    def __init__(self, send_fn):
        self.send = send_fn
        self.transpose = 0
        self.velocity_scale = 1.0
        self.volume = 110
        self.active_gen = {}
        self.serial = 0

    def prepare(self, plan, **options):
        self.transpose = int(options.get('transpose', 0))
        self.velocity_scale = float(options.get('velocity', 100)) / 100.0
        self.volume = max(0, min(127, int(options.get('volume', 110))))
        self.active_gen.clear()
        self.serial = 0

    def start(self):
        self.send(dict(synth='vol', vol=self.volume))
        self.send(dict(synth='pedal', on=False))

    def check(self):
        pass

    def on(self, midi, velocity):
        pitched = max(0, min(127, int(midi) + self.transpose))
        vel = max(1, min(127, round(velocity * self.velocity_scale)))
        self.serial += 1
        self.active_gen[pitched] = self.serial
        self.send(dict(synth='on', midi=pitched, vel=vel))
        return self.serial

    def off(self, midi, generation):
        pitched = max(0, min(127, int(midi) + self.transpose))
        if self.active_gen.get(pitched) == generation:
            self.active_gen.pop(pitched, None)
            self.send(dict(synth='off', midi=pitched))

    def pedal(self, down):
        self.send(dict(synth='pedal', on=bool(down)))

    def close(self):
        self.active_gen.clear()
        self.send(dict(synth='reset'))


class Desktop:
    def __init__(self, data_root):
        self.lock = threading.Lock()
        self.worker = None
        self.stop_event = None
        self.session = None
        self.pending = None
        self.holding = False
        self.running = None
        self.closing = False
        self.last_play_id = 0
        self.overlay_root = None
        self.floating_piano = None
        self.overlay_visible = False
        self.overlay_notes = ()
        self.overlay_events = SimpleQueue()
        self.data = Path(data_root).resolve()
        self.settings_file = self.data / 'settings.json'
        self.library = LocalLibrary(self.data / 'imported')
        self.songs = {song['id']: song for song in load_library(RESOURCE / 'data/songs.json')}
        orig_path = RESOURCE / 'data/original-songs.json'
        self.originals = {}
        if orig_path.is_file():
            try:
                self.originals = {song['id']: song for song in load_library(orig_path)}
            except ValueError:
                self.originals = {}
        self.warning = ''
        try:
            self.songs.update((song['id'], song) for song in self.library.load())
        except (OSError, KeyError, TypeError, ValueError) as error:
            self.warning = f'本地曲库读取失败：{error}'
        try:
            self.settings = json.loads(self.settings_file.read_text(encoding='utf-8-sig'))
            if not isinstance(self.settings, dict):
                self.settings = {}
        except (OSError, ValueError):
            self.settings = {}
        candidates = [self.data.parent / 'FreePiano/freepiano.exe', self.data.parent.parent / 'FreePiano/freepiano.exe']
        initial = self.settings.get('freepiano_path')
        self.freepiano = Path(initial) if isinstance(initial, str) and initial else next((p for p in candidates if p.is_file()), candidates[0])
        self.guide = (RESOURCE / '曲谱文件编写说明.txt').read_text(encoding='utf-8-sig')
        self.handlers = {'init': self.init, 'plan': self.plan, 'start': self.start, 'seek': self.seek,
                         'hold': self.hold, 'stop': self.stop, 'import': self.import_files, 'path': self.set_path, 'open': self.open_output,
                         'toggleFloatingPiano': self.toggle_floating_piano, 'manualNotes': self.manual_notes,
                         'scoreSheet': self.score_sheet, 'removeSong': self.remove_song,
                         'listRemoved': self.list_removed, 'restoreRemoved': self.restore_removed,
                         'forgetRemoved': self.forget_removed}

    def send(self, payload):
        with self.lock:
            try:
                print(json.dumps(payload, ensure_ascii=False, allow_nan=False), flush=True)
            except (OSError, ValueError):
                if self.stop_event:
                    self.stop_event.set()

    def toggle_floating_piano(self, args):
        if self.floating_piano is None:
            import ctypes
            import tkinter as tk
            from piano.floating_piano import FloatingPiano

            if self.overlay_root is None:
                ctypes.windll.shcore.SetProcessDpiAwareness(1)
                self.overlay_root = tk.Tk()
                self.overlay_root.withdraw()
            self.floating_piano = FloatingPiano(
                self.overlay_root, self.settings.get('floating_piano'),
                on_change=self.save_floating_piano, on_visibility=self.floating_visibility_changed)

        piano = self.floating_piano
        if piano.visible:
            piano.hide()
        else:
            piano.set_active(())
            piano.show()
            piano.set_active(self.overlay_notes)
        return piano.visible

    def floating_visibility_changed(self, visible):
        self.overlay_visible = visible
        self.send(dict(event='floatingPianoVisibility', data=visible))

    def save_floating_piano(self):
        settings = {**self.settings, 'floating_piano': self.floating_piano.export_settings()}
        try:
            atomic_json(self.settings_file, settings)
            self.settings = settings
        except OSError as error:
            print(f'悬浮钢琴的设置无法保存：{error}', file=sys.stderr)

    def update_floating_notes(self, notes):
        # The playback thread only queues data. The native window lives on the main thread.
        self.overlay_notes = notes
        if self.overlay_visible:
            self.overlay_events.put(notes)

    def pump_floating_piano(self):
        if self.overlay_root is None:
            return
        try:
            while True:
                notes = self.overlay_events.get_nowait()
                if self.overlay_visible:
                    self.floating_piano.set_active(notes)
        except Empty:
            pass
        self.overlay_root.update()

    def close_floating_piano(self):
        if self.floating_piano is not None:
            try:
                self.save_floating_piano()
            finally:
                self.floating_piano.destroy()
        if self.overlay_root is not None:
            self.overlay_root.destroy()

    def edition_data(self, song):
        reference = song.get('edition') or '网上参考谱'
        original = self.originals.get(song.get('originalId', song['id']))
        return {reference: song, **({ORIGINAL: original} if original else {})}

    def catalog(self):
        result = []
        for song in self.songs.values():
            source = song.get('source', {})
            result.append(dict(id=song['id'], title=song['title'], author=source.get('author') or '',
                               sub=song.get('listSubtitle') or song.get('subtitle') or '', url=source.get('url') or '',
                               imported=bool(song.get('importInfo')),
                               editions=list(self.edition_data(song))))
        return result

    def output_state(self):
        exists = self.freepiano.is_file() and self.freepiano.name.lower() == 'freepiano.exe'
        return dict(path=str(self.freepiano), exists=exists, opened=bool(exists and WindowsAPI().find(self.freepiano.resolve())))

    def init(self, args):
        try:
            output = self.output_state()
        except RuntimeError:
            output = dict(path=str(self.freepiano), exists=True, opened=False)
        return dict(songs=self.catalog(), settings=self.settings, output=output, guide=self.guide, warning=self.warning)

    def compile(self, args):
        if args.get('diagnostic'):
            return diagnostic_plan(), None
        song = self.songs[args['song']]
        editions = self.edition_data(song)
        score = editions.get(args.get('edition'), song)
        section_lookup = {section['name']: section['beat'] for section in score['sections']}
        section = section_lookup.get(args.get('section'))
        plan = compile_plan(score, number(args['speed'], 60, 115) / 100, bool(args['skip']),
                            section, bool(args['melody'] and score.get('melodyAvailable')))
        return plan, score

    def manual_notes(self, args):
        if self.running is not None:
            return False
        raw = args.get('notes') or ()
        notes = tuple(sorted({int(n) for n in raw if isinstance(n, int) and 0 <= n <= 127}))
        self.update_floating_notes(notes)
        return True

    def describe(self, plan, score, transpose, output_mode='builtin'):
        pitches = sorted({tone.midi for attack in plan.attacks for tone in attack.tones})
        problem = ''
        try:
            keys = {midi - transpose: key for midi, key in pitch_mapping(plan, transpose).items()}
        except ValueError as error:
            keys = {}
            problem = '' if output_mode == 'builtin' else str(error)
        return dict(duration=plan.duration, pitches=pitches, map=keys, sections=plan.sections,
                    sectionNames=[s['name'] for s in score['sections']] if score else [],
                    shortIntro=bool(score and score.get('shortIntroBeat')),
                    melody=bool(score and score.get('melodyAvailable')),
                    bpm=score.get('bpm', 120) if score else 120,
                    count=sum(len(attack.tones) for attack in plan.attacks), problem=problem)

    def score_sheet(self, args):
        song = self.songs[args['song']]
        editions = self.edition_data(song)
        edition = args.get('edition') if args.get('edition') in editions else next(iter(editions))
        score = editions[edition]
        melody_available = bool(score.get('melodyAvailable'))
        melody_only = bool(args.get('melody') and melody_available)
        speed = number(args.get('speed', 100), 60, 115) / 100
        transpose = int(number(args.get('transpose', 0), -12, 12))
        plan = compile_plan(score, speed, False, None, melody_only)
        author = (score.get('source') or {}).get('author') or (song.get('source') or {}).get('author') or ''
        return build_autopiano_sheet(
            plan,
            title=song['title'],
            author=author,
            edition=edition,
            bpm=(score.get('bpm', 120) or 120) * speed,
            transpose=transpose,
            melody_only=melody_only,
            melody_available=melody_available,
        )

    def plan(self, args):
        plan, score = self.compile(args)
        mode = 'freepiano' if args.get('outputMode') == 'freepiano' else 'builtin'
        result = self.describe(plan, score, int(number(args['transpose'], -12, 12)), output_mode=mode)
        result['bpm'] *= number(args['speed'], 60, 115) / 100
        return result

    def validate_path(self):
        if self.freepiano.name.lower() != 'freepiano.exe' or not self.freepiano.is_file():
            raise ValueError('请在「曲谱与输出」选择有效的 freepiano.exe。')

    def start(self, args):
        if self.running is not None:
            raise ValueError('上一轮正在收尾，请稍候。')
        mode = 'freepiano' if args.get('outputMode') == 'freepiano' else 'builtin'
        if mode == 'freepiano':
            self.validate_path()
        plan, score = self.compile(args)
        options = {name: int(number(args[name], low, high)) for name, low, high in
                   [('velocity', 40, 140), ('volume', 0, 127), ('transpose', -12, 12)]}
        options['pedal'] = bool(args.get('pedal'))
        delay = int(number(args['delay'], 2, 15))
        offset = number(args['offset'], 0, plan.duration) if plan.song_id != 'diagnostic' else 0
        if offset >= plan.duration:
            raise ValueError('已到曲目结尾，请先拖动进度条选择位置。')
        if mode == 'freepiano':
            pitch_mapping(plan, options['transpose'])
        self.last_play_id += 1
        self.running = (plan, delay, options, self.freepiano, mode)
        self.session = self.last_play_id
        self.launch(offset, resume=False)
        return dict(session=self.session, plan=self.describe(plan, score, options['transpose'], output_mode=mode))

    def launch(self, offset, resume):
        selected, delay, options, exe, mode = self.running
        plan = seek_plan(selected, offset)
        stop = self.stop_event = threading.Event()
        session = self.session

        class StableMappingOutput(FreePianoOutput):
            def prepare(self, _plan, **options):
                super().prepare(selected, **options)

        output = None

        def emit(tag, data):
            if tag == 'keys':
                self.update_floating_notes(tuple(note + options['transpose'] for note in data) if not stop.is_set() else ())
            if tag == 'switching' and output and hasattr(output, 'window') and not stop.is_set():
                self.send(dict(event=tag, session=session, data=data, focusWindow=output.window))
                return
            if not stop.is_set() and tag != 'started':
                self.send(dict(event=tag, session=session, data=data))
            if not stop.is_set() and tag == 'started':
                self.send(dict(event='started', session=session, data=offset + time.perf_counter() - data))

        def work():
            status, detail = 'completed', ''
            try:
                if mode == 'builtin':
                    def make_output():
                        nonlocal output
                        output = BuiltinSynthOutput(self.send)
                        return output

                    perform(plan, delay, make_output, stop, emit,
                            lambda: False, resume=resume, immediate=True, **options)
                else:
                    api = WindowsAPI()

                    def make_output():
                        nonlocal output
                        output = StableMappingOutput(stop, exe, api)
                        return output

                    perform(plan, delay, make_output, stop, emit,
                            api.interrupted, resume=resume, **options)
            except Cancelled:
                status = 'cancelled'
            except Exception as error:
                status, detail = 'error', str(error)
                print(traceback.format_exc(), file=sys.stderr, flush=True)
            self.update_floating_notes(())
            self.outcome = status, detail

        self.worker = threading.Thread(target=work, name='PianoPerformance')
        self.worker.start()

    def collect(self):
        if not self.worker or self.worker.is_alive():
            return
        self.worker.join()
        self.worker = None
        if self.holding:
            return
        if self.pending is not None and not self.closing:
            offset, self.pending = self.pending, None
            if offset < self.running[0].duration:
                self.launch(offset, resume=True)
                return
            self.outcome = 'completed', ''
        self.complete(*self.outcome)

    def complete(self, status, detail=''):
        session, self.session = self.session, None
        self.running = None
        self.stop_event = None
        self.send(dict(event='finished', session=session, data=dict(status=status, detail=detail)))

    def can_seek(self, args):
        return self.running is not None and args.get('session') == self.session and self.running[0].song_id != 'diagnostic'

    def hold(self, args):
        if not self.can_seek(args):
            return False
        self.holding = True
        self.pending = None
        if self.stop_event:
            self.stop_event.set()
        return True

    def seek(self, args):
        if not self.can_seek(args):
            return False
        duration = self.running[0].duration
        offset = number(args['offset'], 0, duration)
        self.holding = False
        if self.worker:
            self.pending = offset
            self.stop_event.set()
        elif offset >= duration:
            self.complete('completed')
        else:
            self.launch(offset, resume=True)
        return True

    def stop(self, args):
        self.pending = None
        self.holding = False
        if self.worker:
            self.stop_event.set()
        elif self.running:
            self.complete('cancelled')
        return True

    def import_files(self, args):
        warnings = []
        count = 0
        for filename in args['paths']:
            path = Path(filename)
            try:
                songs, notices = self.library.import_file(path)
                self.songs.update((song['id'], song) for song in songs)
                count += len(songs)
                warnings.extend(f'{path.name}：{notice}' for notice in notices)
            except (OSError, ValueError, KeyError, TypeError, EOFError) as error:
                warnings.append(f'{path.name}：{error}')
        return dict(songs=self.catalog(), count=count, warnings=warnings)

    def remove_song(self, args):
        song_id = args.get('id')
        if not isinstance(song_id, str) or not song_id:
            raise ValueError('无效的曲目编号。')
        if self.running is not None and self.running[0].song_id == song_id:
            raise ValueError('请先停止当前演奏，再从歌单中移除该曲目。')
        removed = self.library.remove_song(song_id, fallback_root=self.data.parent)
        self.songs.pop(song_id, None)
        return dict(songs=self.catalog(), removedId=song_id, title=removed['title'], removed=self.library.list_removed())

    def list_removed(self, args):
        return self.library.list_removed()

    def restore_removed(self, args):
        song_id = args.get('id')
        if not isinstance(song_id, str) or not song_id:
            raise ValueError('无效的记录编号。')
        restored, warnings = self.library.restore_removed(song_id)
        self.songs.update((song['id'], song) for song in restored)
        return dict(songs=self.catalog(), restoredCount=len(restored), warnings=warnings, removed=self.library.list_removed())

    def forget_removed(self, args):
        song_id = args.get('id')
        if isinstance(song_id, str) and song_id:
            self.library.forget_removed(song_id)
        return self.library.list_removed()

    def set_path(self, args):
        path = Path(args['path']).resolve(strict=True)
        if path.name.lower() != 'freepiano.exe' or not path.is_file():
            raise ValueError('请选择 freepiano.exe。')
        settings = {**self.settings, 'freepiano_path': str(path)}
        atomic_json(self.settings_file, settings)
        self.settings, self.freepiano = settings, path
        return self.output_state()

    def open_output(self, args):
        self.validate_path()
        api = WindowsAPI()
        window = api.find(self.freepiano.resolve())
        if window:
            api.user.SetForegroundWindow(window)
        else:
            subprocess.Popen([str(self.freepiano.resolve())], cwd=str(self.freepiano.resolve().parent))
        return dict(path=str(self.freepiano), exists=True, opened=True)


def main():
    for stream in (sys.stdin, sys.stdout, sys.stderr):
        stream.reconfigure(encoding='utf-8')
    desktop = Desktop(sys.argv[1])
    # Reading the pipe must stay independent of the performance's cancellation loop.
    inbox = Queue()

    def read():
        try:
            for line in sys.stdin:
                inbox.put(line)
        finally:
            inbox.put(None)

    threading.Thread(target=read, daemon=True).start()
    while True:
        desktop.pump_floating_piano()
        piano = desktop.floating_piano
        overlay_pending = piano is not None and (desktop.overlay_visible or piano._save_timer is not None)
        try:
            if overlay_pending:
                line = inbox.get_nowait()
            else:
                line = inbox.get(timeout=.03 if desktop.worker else None)
        except Empty:
            desktop.collect()
            if overlay_pending:
                # On this Windows runtime, timed queue waits can round up to a
                # full 15.6 ms tick. Sleep uses a high-resolution wait instead.
                time.sleep(.002 if piano.trails or piano.gesture else .008)
            continue
        if line is None:
            break
        request = json.loads(line)
        if request['op'] == 'shutdown':
            break
        request_id = request['id']
        try:
            value = desktop.handlers[request['op']](request.get('args') or {})
            desktop.send(dict(id=request_id, result=value))
        except Exception as error:
            desktop.send(dict(id=request_id, error=str(error)))
        desktop.collect()
    desktop.closing = True
    desktop.stop({})
    if desktop.worker:
        desktop.worker.join()
    desktop.close_floating_piano()
    os._exit(0)  # stdin can still be blocked in the daemon reader on explicit shutdown.


if __name__ == '__main__':
    main()
