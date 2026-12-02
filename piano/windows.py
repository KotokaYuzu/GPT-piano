"""FreePiano transport through its visible keyboard hook and own synthesizer."""
from __future__ import annotations

import ctypes as C
import os
import struct
import subprocess
import time
from ctypes import wintypes as W
from pathlib import Path

from .keymap import make_keymap, key_vk
from .paths import default_freepiano, new_performance_map


class Cancelled(Exception):
    pass


DEFAULT_EXE = default_freepiano()


class WindowsAPI:
    def __init__(self):
        if os.name != "nt":
            raise OSError("FreePiano 接入需要 Windows。")
        self.user = C.WinDLL("user32", use_last_error=True)
        self.kernel = C.WinDLL("kernel32", use_last_error=True)
        declarations = [
            (self.user.GetWindowThreadProcessId, [W.HWND, C.POINTER(W.DWORD)], W.DWORD),
            (self.user.IsWindow, [W.HWND], W.BOOL),
            (self.user.IsHungAppWindow, [W.HWND], W.BOOL),
            (self.user.IsWindowVisible, [W.HWND], W.BOOL),
            (self.user.GetWindow, [W.HWND, W.UINT], W.HWND),
            (self.user.GetWindowTextW, [W.HWND, W.LPWSTR, C.c_int], C.c_int),
            (self.user.PostMessageW, [W.HWND, W.UINT, C.c_size_t, C.c_ssize_t], W.BOOL),
            (self.user.SetForegroundWindow, [W.HWND], W.BOOL),
            (self.user.GetForegroundWindow, [], W.HWND),
            (self.user.keybd_event, [W.BYTE, W.BYTE, W.DWORD, C.c_size_t], None),
            (self.user.MapVirtualKeyW, [W.UINT, W.UINT], W.UINT),
            (self.user.GetAsyncKeyState, [C.c_int], C.c_short),
            (self.kernel.OpenProcess, [W.DWORD, W.BOOL, W.DWORD], W.HANDLE),
            (self.kernel.QueryFullProcessImageNameW, [W.HANDLE, W.DWORD, W.LPWSTR, C.POINTER(W.DWORD)], W.BOOL),
            (self.kernel.CloseHandle, [W.HANDLE], W.BOOL),
            (self.kernel.GlobalAlloc, [W.UINT, C.c_size_t], W.HGLOBAL),
            (self.kernel.GlobalLock, [W.HGLOBAL], C.c_void_p),
            (self.kernel.GlobalUnlock, [W.HGLOBAL], W.BOOL),
            (self.kernel.GlobalFree, [W.HGLOBAL], W.HGLOBAL),
            (self.kernel.CreateMutexW, [C.c_void_p, W.BOOL, W.LPCWSTR], W.HANDLE),
            (self.kernel.ReleaseMutex, [W.HANDLE], W.BOOL),
        ]
        for function, args, result in declarations:
            function.argtypes, function.restype = args, result

    def interrupted(self):
        # Pause is FreePiano's own Stop key. F8/Esc change musical settings.
        return bool(self.user.GetAsyncKeyState(0x13) & 0x8000)

    def process_path(self, window):
        pid = W.DWORD()
        self.user.GetWindowThreadProcessId(window, C.byref(pid))
        handle = self.kernel.OpenProcess(0x1000, False, pid.value)
        if not handle:
            return ""
        try:
            name = C.create_unicode_buffer(32768)
            size = W.DWORD(len(name))
            return name.value if self.kernel.QueryFullProcessImageNameW(handle, 0, name, C.byref(size)) else ""
        finally:
            self.kernel.CloseHandle(handle)

    def windows(self):
        result = []
        callback_type = C.WINFUNCTYPE(W.BOOL, W.HWND, C.c_ssize_t)
        @callback_type
        def collect(hwnd, _):
            if self.user.IsWindowVisible(hwnd):
                result.append(hwnd)
            return True
        self.user.EnumWindows.argtypes = [callback_type, C.c_ssize_t]
        self.user.EnumWindows(collect, 0)
        return result

    def find(self, exe):
        matches = [h for h in self.windows() if not self.user.GetWindow(h, 4)
                   and self.process_path(h).casefold() == str(exe).casefold()]
        if len(matches) > 1:
            raise RuntimeError("检测到多个 FreePiano，请只保留一个实例。")
        return matches[0] if matches else None

    def drop_file(self, hwnd, path):
        payload = struct.pack("<IiiII", 20, 0, 0, 0, 1) + (str(path.resolve()) + "\0\0").encode("utf-16le")
        handle = self.kernel.GlobalAlloc(0x42, len(payload))
        if not handle:
            raise C.WinError(C.get_last_error())
        pointer = self.kernel.GlobalLock(handle)
        if not pointer:
            self.kernel.GlobalFree(handle)
            raise C.WinError(C.get_last_error())
        C.memmove(pointer, payload, len(payload))
        self.kernel.GlobalUnlock(handle)
        C.set_last_error(0)
        if not self.user.PostMessageW(hwnd, 0x233, handle, 0):
            error = C.get_last_error()
            self.kernel.GlobalFree(handle)
            detail = C.FormatError(error).strip() if error else "系统没有提供错误详情"
            raise RuntimeError(f"无法向 FreePiano 发送演奏映射（Windows 错误 {error}：{detail}）。")
        # Ownership passes to FreePiano/DragFinish on successful posting.


class FreePianoOutput:
    """Drive FreePiano through its visible keyboard hook.

    Each performance gets a temporary map: every used pitch has a visible
    FreePiano key, Keydown sends note-on with that note's velocity and Keyup
    sends note-off. This deliberately uses FreePiano's own synth path.
    """
    def __init__(self, stop, exe=DEFAULT_EXE, api=None):
        self.api = api or WindowsAPI(); self.exe = Path(exe).resolve(); self.stop = stop
        self.window = None; self.started = False; self.held = {}; self.map_path = None
        C.set_last_error(0)
        self.mutex = self.api.kernel.CreateMutexW(None, True, "Local\\GPTFreePianoTransport")
        if not self.mutex: raise C.WinError(C.get_last_error())
        if C.get_last_error() == 183:
            self.api.kernel.CloseHandle(self.mutex); self.mutex=None
            raise RuntimeError("另一个自动演奏窗口正在使用 FreePiano。请先停止它。")
        try:
            if not self.exe.is_file(): raise RuntimeError(f"找不到 FreePiano：{self.exe}")
            self.window=self.api.find(self.exe)
            if not self.window:
                subprocess.Popen([str(self.exe)],cwd=str(self.exe.parent)); deadline=time.monotonic()+60
                while not self.window:
                    if self.stop.wait(.15): raise Cancelled()
                    if time.monotonic()>deadline: raise RuntimeError('FreePiano 启动超时，请手动打开后重试。')
                    self.window=self.api.find(self.exe)
            self.last_check=0.; self.wait_ready(90); self.check()
        except BaseException: self.close(); raise

    def wait_ready(self, seconds):
        deadline=time.monotonic()+seconds
        while self.api.user.IsHungAppWindow(self.window):
            if self.stop.wait(.2): raise Cancelled()
            if not self.api.user.IsWindow(self.window):
                raise RuntimeError('FreePiano 在加载音源时关闭。')
            if time.monotonic()>deadline:
                raise RuntimeError('FreePiano 音源加载超时，请检查 SF2 是否可用。')

    def prepare(self, plan, **options):
        self.map_path=new_performance_map()
        self.transpose=int(options.get('transpose',0))
        try:
            self.mapping=make_keymap(plan, self.map_path,
                                      velocity=options.get('velocity',100),
                                      transpose=self.transpose,
                                      volume=options.get('volume',100),
                                      pedal=options.get('pedal',False))
        except OSError as error:
            raise RuntimeError(f"演奏映射文件写入失败：{self.map_path}。可以重试；详细原因已记录。") from error
        self.serial=0

    def start(self):
        self.check()
        self.api.drop_file(self.window,self.map_path)
        self.started=True
        time.sleep(.12)
        self.wait_ready(30)
        self._activate()

    def _activate(self):
        if self.api.user.GetForegroundWindow()==self.window:
            return
        # Windows foreground-lock may reject a worker thread's activation.
        # A transient Alt input grants the next SetForegroundWindow call.
        self.api.user.keybd_event(0x12,0,0,0)
        try:
            self.api.user.SetForegroundWindow(self.window)
        finally:
            self.api.user.keybd_event(0x12,0,2,0)
        if self.api.user.GetForegroundWindow()!=self.window:
            raise RuntimeError('无法将 FreePiano 置于前台，已停止以避免输入到其他窗口。')

    def _send(self, key, up=False):
        vk=key_vk(key)
        scan=self.api.user.MapVirtualKeyW(vk,0)
        self.api.user.keybd_event(vk,scan & 0xff,2 if up else 0,0)

    def pedal(self, down):
        self._activate()
        key='F12' if down else 'F11'
        self._send(key); self._send(key,True)

    def on(self,midi,velocity):
        self.check()
        self._activate()
        key=self.mapping.get(midi+self.transpose)
        if key is None: raise RuntimeError(f'音符 {midi} 没有可用的 FreePiano 键位。')
        old=self.held.get(midi)
        if old: self._send(old[0],True)
        self._send(key,False)
        self.serial += 1
        token=(key,self.serial)
        self.held[midi]=token
        return token

    def off(self,midi,generation):
        token=self.held.get(midi)
        if token and token==generation:
            self._send(token[0],True); self.held.pop(midi,None)

    def check(self):
        if not self.window or not self.api.user.IsWindow(self.window): raise RuntimeError('FreePiano 已关闭。')
        if self.api.user.IsHungAppWindow(self.window): raise RuntimeError('FreePiano 暂时没有响应，请等待音源加载完成。')
        if time.monotonic()-getattr(self,'last_check',0)>.3:
            self.last_check=time.monotonic()
            if self.api.process_path(self.window).casefold()!=str(self.exe).casefold(): raise RuntimeError('FreePiano 窗口已失效。')

    def close(self):
        try:
            for token in list(self.held.values()):
                try:self._send(token[0],True)
                except Exception:pass
            self.held.clear()
            if self.started and self.window and self.api.user.IsWindow(self.window):
                if self.api.user.GetForegroundWindow()==self.window:
                    self.pedal(False)
                    self._send('F10'); self._send('F10',True)
                # Restore the shipped manual map after the performance.
                self.api.drop_file(self.window,self.exe.parent/'keymap'/'freepiano.map')
                self.started=False
        finally:
            if self.mutex:
                self.api.kernel.ReleaseMutex(self.mutex); self.api.kernel.CloseHandle(self.mutex); self.mutex=None
