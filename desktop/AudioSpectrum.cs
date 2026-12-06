using System.Diagnostics;
using System.Runtime.InteropServices;
using NAudio.CoreAudioApi;
using NAudio.Dsp;
using NAudio.Wave;

// A rolling FFT of the FreePiano output. PCM stays in the capture thread.
internal sealed class AudioSpectrum {
    private const int Rate = 44100, FftSize = 4096, BandCount = 64, Hop = Rate / 30;
    private readonly FftProcessor fft = new(FftSize, FftWindowType.Hann);
    private readonly Complex[] bins = new Complex[FftSize / 2 + 1];
    private readonly float[] ring = new float[FftSize], window = new float[FftSize];
    private readonly (int Start, int End, int Nearest)[] bands = new (int, int, int)[BandCount];
    private int nextSample, samplesSinceFft;
    private bool wasAudible;

    internal AudioSpectrum() {
        for (int i = 0; i < BandCount; i++) {
            double low = 27.5 * Math.Pow(12000 / 27.5, (double)i / BandCount) * FftSize / Rate;
            double high = 27.5 * Math.Pow(12000 / 27.5, (double)(i + 1) / BandCount) * FftSize / Rate;
            bands[i] = ((int)Math.Ceiling(low), (int)Math.Ceiling(high), (int)Math.Round(Math.Sqrt(low * high)));
        }
    }

    internal void Add(ReadOnlySpan<float> stereo, bool silent, Action<int[]> publish) {
        for (int i = 0; i + 1 < stereo.Length; i += 2) {
            ring[nextSample] = silent ? 0 : (stereo[i] + stereo[i + 1]) * 0.5f;
            nextSample = (nextSample + 1) & (FftSize - 1);
            if (++samplesSinceFft < Hop) continue;
            samplesSinceFft = 0;
            Analyze(publish);
        }
    }

    private void Analyze(Action<int[]> publish) {
        ring.AsSpan(nextSample).CopyTo(window);
        ring.AsSpan(0, nextSample).CopyTo(window.AsSpan(FftSize - nextSample));
        float peak = 0;
        foreach (float sample in window) peak = Math.Max(peak, Math.Abs(sample));
        if (peak < 0.000001f) {
            PublishSilence(publish);
            return;
        }
        fft.RealForward(window, bins);
        Span<float> bandPower = stackalloc float[BandCount];
        float strongest = 0;
        for (int i = 0; i < BandCount; i++) {
            var (start, end, nearest) = bands[i];
            float power = start >= end ? Power(bins[nearest]) : 0;
            for (int bin = start; bin < end; bin++) power = Math.Max(power, Power(bins[bin]));
            bandPower[i] = power;
            strongest = Math.Max(strongest, power);
        }
        const float silencePower = 1e-9f; // -90 dBFS
        if (strongest < silencePower) {
            PublishSilence(publish);
            return;
        }
        // Multiplying the audio by any uniform gain cancels in the ratio.
        const double displayRangeDb = 44;
        var levels = new int[BandCount];
        for (int i = 0; i < BandCount; i++) {
            double relativeDb = 10 * Math.Log10(bandPower[i] / strongest);
            levels[i] = (int)Math.Round(255 * Math.Max(0, 1 + relativeDb / displayRangeDb));
        }
        publish(levels);
        wasAudible = true;
    }

    private void PublishSilence(Action<int[]> publish) {
        if (wasAudible) publish(new int[BandCount]);
        wasAudible = false;
    }

    private static float Power(Complex value) => value.Real * value.Real + value.Imaginary * value.Imaginary;

    internal static async Task RunAsync(string executable, Action<int[]> publish, Action<string> log, CancellationToken stop) {
        if (!OperatingSystem.IsWindowsVersionAtLeast(10, 0, 20348)) return;
        try {
            while (!stop.IsCancellationRequested) {
                using var process = FindProcess(executable);
                if (process != null) {
                    try {
                        var fft = new AudioSpectrum();
                        await using var recorder = await new WasapiRecorderBuilder()
                            .WithProcessLoopback((uint)process.Id, ProcessLoopbackMode.IncludeTargetProcessTree)
                            .WithFormat(WaveFormat.CreateIeeeFloatWaveFormat(Rate, 2))
                            .BuildAsync();
                        if (stop.IsCancellationRequested) return;
                        var stopped = new TaskCompletionSource(TaskCreationOptions.RunContinuationsAsynchronously);
                        long lastPacket = 0;
                        recorder.DataAvailable += (pcm, flags, _, _) => {
                            try {
                                long now = Environment.TickCount64;
                                if (lastPacket != 0 && now - lastPacket > 150) {
                                    Array.Clear(fft.ring);
                                    fft.samplesSinceFft = 0;
                                }
                                lastPacket = now;
                                fft.Add(MemoryMarshal.Cast<byte, float>(pcm), (flags & AudioClientBufferFlags.Silent) != 0, publish);
                            } catch (Exception error) { stopped.TrySetException(error); }
                        };
                        recorder.RecordingStopped += (_, e) => {
                            if (e.Exception is { } error) stopped.TrySetException(error);
                            else stopped.TrySetResult();
                        };
                        recorder.StartRecording();
                        var completed = await Task.WhenAny(process.WaitForExitAsync(stop), stopped.Task).WaitAsync(stop);
                        await completed;
                    } catch (OperationCanceledException) when (stop.IsCancellationRequested) { return; }
                    catch (Exception error) { log("FreePiano spectrum: " + error.Message); }
                }
                await Task.Delay(process == null ? 750 : 2500, stop);
            }
        } catch (OperationCanceledException) when (stop.IsCancellationRequested) { }
    }

    private static Process? FindProcess(string executable) {
        Process? match = null;
        foreach (var process in Process.GetProcessesByName("freepiano")) {
            try {
                if (match == null && string.Equals(process.MainModule?.FileName, executable, StringComparison.OrdinalIgnoreCase)) {
                    match = process;
                    continue;
                }
            } catch (Exception error) when (error is InvalidOperationException or System.ComponentModel.Win32Exception) { }
            process.Dispose();
        }
        return match;
    }
}
