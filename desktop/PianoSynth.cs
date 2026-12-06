using System.Runtime.InteropServices;
using MeltySynth;
using NAudio.Wave;

// Built-in SoundFont2 piano synthesizer backed by MeltySynth + NAudio WASAPI.
// Channel 0 serves manual keyboard/mouse play; Channel 1 serves automatic score playback.
internal sealed class PianoSynth : IWaveProvider, IDisposable {
    private const int SampleRate = 44100;
    private const int Channels = 2;
    private const int ManualChannel = 0;
    private const int AutoChannel = 1;
    private const int ReverbSend = 44; // Subtle warm room ambience for SalC5Light.

    private readonly object synthLock = new();
    private readonly AudioSpectrum spectrum = new();
    private readonly Action<string> log;
    private Synthesizer? synth;
    private WasapiPlayer? player;
    private float[] left = Array.Empty<float>();
    private float[] right = Array.Empty<float>();
    private Action<int[]>? spectrumSink;
    private bool manualSustain = true;
    private bool autoSustainAllowed = true;
    private bool autoPedalActive;
    private int masterMidiVolume = 110;
    private float targetGain = 0.80f;
    private float currentGain = 0.80f;
    private int idleTailSamples;
    private bool activeAudio;
    private bool disposed;

    public WaveFormat WaveFormat { get; } = WaveFormat.CreateIeeeFloatWaveFormat(SampleRate, Channels);

    internal bool Ready { get; private set; }
    internal string? LoadError { get; private set; }
    internal string SoundFontName { get; private set; } = "SalC5Light";

    internal PianoSynth(Action<string> log) {
        this.log = log;
    }

    internal async Task InitializeAsync(string soundFontPath) {
        try {
            if (!File.Exists(soundFontPath))
                throw new FileNotFoundException("未找到内置钢琴音源文件。", soundFontPath);

            SoundFontName = Path.GetFileNameWithoutExtension(soundFontPath);
            var settings = new SynthesizerSettings(SampleRate) {
                BlockSize = 64,
                MaximumPolyphony = 128,
                EnableReverbAndChorus = true,
            };

            var loaded = await Task.Run(() => new Synthesizer(soundFontPath, settings));
            lock (synthLock) {
                if (disposed) return;
                synth = loaded;
                synth.MasterVolume = 0.78f;
                ConfigureChannel(ManualChannel, manualSustain);
                ConfigureChannel(AutoChannel, false);
            }

            WasapiPlayer created;
            try {
                created = await new WasapiPlayerBuilder()
                    .WithDefaultDeviceStreamRouting()
                    .WithSharedMode()
                    .WithEventSync()
                    .WithLatency(25)
                    .BuildAsync();
            } catch (Exception routingError) {
                log("WASAPI stream routing fallback: " + routingError.Message);
                created = new WasapiPlayerBuilder()
                    .WithSharedMode()
                    .WithEventSync()
                    .WithLatency(25)
                    .WithLowLatency(false)
                    .Build();
            }

            if (disposed) {
                await created.DisposeAsync();
                return;
            }

            created.PlaybackStopped += (_, e) => {
                if (e.Exception != null && !disposed) log("Built-in audio stopped: " + e.Exception.Message);
            };
            created.Init(this);
            created.Play();

            lock (synthLock) {
                if (disposed) {
                    created.Dispose();
                    return;
                }
                player = created;
                Ready = true;
                LoadError = null;
            }
        } catch (Exception error) {
            LoadError = error.Message;
            Ready = false;
            log("Built-in synth init failed: " + error);
        }
    }

    private void ConfigureChannel(int channel, bool sustain) {
        if (synth == null) return;
        synth.ProcessMidiMessage(channel, 0xC0, 0, 0); // Acoustic Grand Piano
        synth.ProcessMidiMessage(channel, 0xB0, 7, 115);
        synth.ProcessMidiMessage(channel, 0xB0, 11, 127);
        synth.ProcessMidiMessage(channel, 0xB0, 91, ReverbSend);
        synth.ProcessMidiMessage(channel, 0xB0, 64, sustain ? 127 : 0);
    }

    private static float VolumeToGain(int volume) {
        int clamped = Math.Clamp(volume, 0, 127);
        if (clamped == 0) return 0f;
        float norm = clamped / 127f;
        return MathF.Pow(norm, 1.45f) * 1.12f;
    }

    internal void SetSpectrumSink(Action<int[]>? sink) {
        Volatile.Write(ref spectrumSink, sink);
    }

    internal void NoteOn(int midi, int velocity, bool isAuto = false) {
        int key = Math.Clamp(midi, 0, 127);
        int vel = Math.Clamp(velocity, 1, 127);
        int channel = isAuto ? AutoChannel : ManualChannel;
        lock (synthLock) {
            if (synth == null) return;
            activeAudio = true;
            idleTailSamples = 0;
            synth.NoteOn(channel, key, vel);
        }
    }

    internal void NoteOff(int midi, bool isAuto = false) {
        int key = Math.Clamp(midi, 0, 127);
        int channel = isAuto ? AutoChannel : ManualChannel;
        lock (synthLock) {
            synth?.NoteOff(channel, key);
        }
    }

    internal void SetSustain(bool on, bool isAuto = false, bool affectAuto = false) {
        lock (synthLock) {
            if (isAuto) {
                autoPedalActive = on;
                if (synth == null) return;
                bool effective = on && autoSustainAllowed;
                if (effective) {
                    activeAudio = true;
                    idleTailSamples = 0;
                }
                synth.ProcessMidiMessage(AutoChannel, 0xB0, 64, effective ? 127 : 0);
                return;
            }
            manualSustain = on;
            if (affectAuto) autoSustainAllowed = on;
            if (synth == null) return;
            if (on) {
                activeAudio = true;
                idleTailSamples = 0;
            }
            synth.ProcessMidiMessage(ManualChannel, 0xB0, 64, on ? 127 : 0);
            if (affectAuto) {
                synth.ProcessMidiMessage(AutoChannel, 0xB0, 64, (on && autoPedalActive) ? 127 : 0);
            }
        }
    }

    internal void SetVolume(int volume, bool? onlyAuto = null) {
        int clamped = Math.Clamp(volume, 0, 127);
        float gain = VolumeToGain(clamped);
        lock (synthLock) {
            masterMidiVolume = clamped;
            targetGain = gain;
        }
    }

    internal void ResetAutoPlay() {
        lock (synthLock) {
            autoPedalActive = false;
            if (synth == null) return;
            synth.ProcessMidiMessage(AutoChannel, 0xB0, 64, 0);
            synth.NoteOffAll(AutoChannel, false);
        }
    }

    internal void ReleaseAllManual() {
        lock (synthLock) {
            if (synth == null) return;
            synth.NoteOffAll(ManualChannel, false);
        }
    }

    internal void AllNotesOff(bool immediate = false) {
        lock (synthLock) {
            if (synth == null) return;
            if (immediate) {
                synth.Reset();
                ConfigureChannel(ManualChannel, manualSustain);
                ConfigureChannel(AutoChannel, false);
                activeAudio = false;
                idleTailSamples = 0;
                return;
            }
            synth.ProcessMidiMessage(AutoChannel, 0xB0, 64, 0);
            synth.NoteOffAll(AutoChannel, false);
            synth.NoteOffAll(ManualChannel, false);
        }
    }

    public int Read(Span<byte> buffer) {
        int frames = buffer.Length / (Channels * sizeof(float));
        if (frames <= 0) return 0;

        Span<float> output = MemoryMarshal.Cast<byte, float>(buffer.Slice(0, frames * Channels * sizeof(float)));
        bool silent;

        lock (synthLock) {
            if (synth == null || !activeAudio) {
                output.Clear();
                silent = true;
            } else {
                if (left.Length < frames) {
                    left = new float[frames];
                    right = new float[frames];
                }
                Span<float> l = left.AsSpan(0, frames);
                Span<float> r = right.AsSpan(0, frames);
                synth.Render(l, r);

                float peak = 0f;
                float g = currentGain;
                float tg = targetGain;
                const float smoothStep = 0.004f; // ~5ms smooth ramp to prevent zipper clicks
                for (int i = 0; i < frames; i++) {
                    g += (tg - g) * smoothStep;
                    float sl = SoftLimit(l[i] * g);
                    float sr = SoftLimit(r[i] * g);
                    output[i * 2] = sl;
                    output[i * 2 + 1] = sr;
                    float a = MathF.Abs(sl);
                    float b = MathF.Abs(sr);
                    if (a > peak) peak = a;
                    if (b > peak) peak = b;
                }
                currentGain = g;

                silent = peak < 0.00001f;
                if (synth.ActiveVoiceCount == 0 && silent) {
                    idleTailSamples += frames;
                    if (idleTailSamples > SampleRate * 2) activeAudio = false;
                } else {
                    idleTailSamples = 0;
                }
            }
        }

        if (Volatile.Read(ref spectrumSink) is { } sink) {
            spectrum.Add(output, silent, sink);
        }

        return frames * Channels * sizeof(float);
    }

    private static float SoftLimit(float sample) {
        float abs = MathF.Abs(sample);
        if (abs <= 0.82f) return sample;
        float limited = 0.82f + 0.18f * MathF.Tanh((abs - 0.82f) * 5.0f);
        return sample >= 0f ? limited : -limited;
    }

    public void Dispose() {
        WasapiPlayer? toDispose;
        lock (synthLock) {
            if (disposed) return;
            disposed = true;
            Ready = false;
            toDispose = player;
            player = null;
            synth = null;
        }
        Volatile.Write(ref spectrumSink, null);
        try { toDispose?.Stop(); } catch { }
        try { toDispose?.Dispose(); } catch { }
    }
}
