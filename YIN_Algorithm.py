"""
YIN pitch detection built on a from-scratch FFT.

Fourier transforms (input length must be a power of two):
    fft_recursive  O(N log N)   Cooley-Tukey, top-down divide and conquer
    fft            O(N log N)   Cooley-Tukey, bottom-up and iterative (fast; used by YIN)
    ifft           O(N log N)   inverse transform, reusing fft

YIN, for one audio frame (de Cheveigne & Kawahara, 2002):
    1-2. difference_function    how different the frame is from itself shifted by tau
    3.   cmndf                  normalize so one threshold fits loud and quiet frames
    4.   absolute_thresholding  first lag whose dip goes below the threshold
    5.   parabolic_interp       refine that lag to a fraction of a sample
    pitch (Hz) = sample_rate / lag

Fast YIN
    1-2. fast_difference_function   how different the frame is from itself shifted by tau
    3.   cmndf                      normalize so one threshold fits loud and quiet frames
    4.   absolute_thresholding      first lag whose dip goes below the threshold
    5.   parabolic_interp           refine that lag to a fraction of a sample
    pitch (Hz) = sample_rate / lag
"""

import csv
import time
from pathlib import Path

import librosa
import matplotlib.pyplot as plt
import numpy as np

# ---------------------------------------------------------------------------
# Fourier transforms
# ---------------------------------------------------------------------------


def check_power_of_two(n: int) -> None:
    """Radix-2 FFTs halve the problem at every step, so n must be 1, 2, 4, 8, ..."""
    if n == 0 or n & (n - 1):  # a power of two has exactly one bit set
        raise ValueError(f"length must be a power of two, got {n}")


def next_power_of_two(n: int) -> int:
    """Smallest power of two that is >= n."""
    return 1 << (n - 1).bit_length()


def dft(signal) -> np.ndarray:
    """
    Discrete Fourier Transform from the definition, O(N^2):
    """
    x = np.asarray(signal, dtype=complex)
    n = len(x)
    k = np.arange(n).reshape(n, 1)  # column: output frequency index
    t = np.arange(n)  # row: input time index
    return np.exp(-2j * np.pi * k * t / n) @ x


def fft_recursive(signal) -> np.ndarray:
    """
    Cooley-Tukey FFT by divide and conquer.
    """
    x = np.asarray(signal, dtype=complex)
    n = len(x)
    check_power_of_two(n)
    if n == 1:  # base case: the DFT of a single sample is that sample
        return x

    even = fft_recursive(x[0::2])
    odd = fft_recursive(x[1::2])
    twiddle = np.exp(-2j * np.pi * np.arange(n // 2) / n)  # w^k
    return np.concatenate([even + twiddle * odd, even - twiddle * odd])


# Hash map (memo): n -> (bit-reversed idx, twiddle factors).
_FFT_CACHE = {}


def fft_tables(n: int):
    """Return the bit-reversal order and twiddle factors for size n, building them once."""
    if n not in _FFT_CACHE:
        check_power_of_two(n)
        rev = reverse_bit(n)
        twiddle = np.exp(-2j * np.pi * np.arange(n >> 1) / n)
        _FFT_CACHE[n] = (rev, twiddle)
    return _FFT_CACHE[n]


def reverse_bit(n: int) -> np.ndarray:
    """
    Compute the bit-reversal array and return the idx.

    Reverses the bits of every index at once: each pass peels the lowest bit
    off idx and pushes it onto rev_idx. e.g. with 3 bits, 1 = 001 -> 100 = 4.
    """
    num_bits = n.bit_length() - 1
    idx = np.arange(n, dtype=np.int64)
    rev_idx = np.zeros(n, dtype=np.int64)
    for _ in range(num_bits):
        rev_idx = (rev_idx << 1) | (idx & 1)
        idx = idx >> 1
    return rev_idx


def fft(signal) -> np.ndarray:
    """
    Cooley-Tukey FFT, bottom-up iteratively.

    1. Put the samples in bit-reversed order. That is the order of the
       recursion's base cases (size-1 blocks), left to right.
    2. Merge neighbouring blocks with the butterfly, doubling the block size
        each stage: 1 -> 2 -> 4 -> ... -> N. That is log2(N) stages of O(N)
        work, and NumPy does each stage for every block at once.
    """

    x = np.asarray(signal, dtype=np.complex128)
    n = x.shape[0]
    if n == 0:
        return x.copy()

    rev, twiddle = fft_tables(n)
    x = x[rev]

    half = 1
    while half < n:
        step = half << 1
        w = twiddle[:: n // step]

        blocks = x.reshape(-1, step)
        even = blocks[:, :half]
        odd = blocks[:, half:] * w

        blocks[:, half:] = even - odd
        blocks[:, :half] = even + odd

        half = step

    return x


def ifft(spectrum) -> np.ndarray:
    """
    Inverse FFT by the conjugate trick: ifft(X) = conj(fft(conj(X))) / N.

    The inverse transform is the forward one with the exponent's sign flipped,
    divided by N. Conjugating before and after flips that sign, so no second
    algorithm is needed.
    """
    x = np.asarray(spectrum, dtype=complex)
    return np.conj(fft(np.conj(x))) / len(x)


# ---------------------------------------------------------------------------
# YIN pitch detection
# ---------------------------------------------------------------------------


def difference_function(frame: np.ndarray, max_lag: int) -> np.ndarray:
    """
    Steps 1-2:

    d(tau) = sum over j of (x[j] - x[j + tau])^2, for tau < max_lag.
    d(tau) = energy(x[0 : n-tau]) + energy(x[tau : n]) - 2 * r(tau)
    """
    n = len(frame)

    # Zero-pad so the FFT's circular correlation equals the ordinary
    # (linear) correlation, which has 2n - 1 lags.
    padded = np.zeros(next_power_of_two(2 * n - 1))
    padded[:n] = frame
    power = np.abs(fft(padded)) ** 2
    acf = ifft(power).real[:max_lag]

    prefix = np.concatenate(([0.0], np.cumsum(frame**2)))  # prefix[i] = sum of x[:i]^2
    tau = np.arange(max_lag)
    energy_start = prefix[n - tau]  # sum of x[0 : n-tau]^2
    energy_end = prefix[n] - prefix[tau]  # sum of x[tau : n]^2

    diff = energy_start + energy_end - 2.0 * acf
    diff[0] = 0.0
    return np.maximum(diff, 0.0)  # clip tiny negatives caused by rounding


def cmndf(diff: np.ndarray) -> np.ndarray:
    """
    Step 3: cumulative mean normalized difference.

        d'(0) = 1,    d'(tau) = d(tau) / mean(d[1 .. tau])

    Dividing by the running mean removes the trivial dip at tau = 0 and
    scales every frame the same way, loud or quiet.
    """
    d_prime = np.ones(len(diff))
    running_sum = np.cumsum(diff[1:])
    tau = np.arange(1, len(diff))
    safe = running_sum > 0  # silent frame: leave d' = 1 rather than divide by 0
    d_prime[1:][safe] = diff[1:][safe] * tau[safe] / running_sum[safe]
    return d_prime


def absolute_thresholding(
    d_prime: np.ndarray, min_lag: int, max_lag: int, threshold: float = 0.1
) -> int:
    """
    Step 4: find the first lag where d' goes below threshold, then walk down
    to the bottom of that dip.

    Taking the first dip instead of the lowest one avoids octave errors:
    2x and 3x the true period also make dips, sometimes slightly deeper ones.
    If no lag goes below the threshold, fall back to the lowest point.
    """
    for tau in range(min_lag, max_lag):
        if d_prime[tau] < threshold:
            while tau + 1 < max_lag and d_prime[tau + 1] < d_prime[tau]:
                tau += 1
            return tau
    return min_lag + int(np.argmin(d_prime[min_lag:max_lag]))


def parabolic_interp(d_prime: np.ndarray, tau: int) -> float:
    """
    Step 5: fit a parabola through the dip and its two neighbours and return
    the position of its lowest point, which can fall between whole samples.
    """
    if tau <= 0 or tau >= len(d_prime) - 1:
        return float(tau)

    left, mid, right = d_prime[tau - 1], d_prime[tau], d_prime[tau + 1]
    curvature = left - 2.0 * mid + right
    if curvature == 0:  # three points on a line: no vertex to find
        return float(tau)
    return tau + 0.5 * (left - right) / curvature


def yin(
    frame: np.ndarray,
    sample_rate: int,
    fmin: float = 65.0,
    fmax: float = 2000.0,
    threshold: float = 0.15,
) -> float:
    """Estimate the pitch (Hz) of one audio frame. Returns 0.0 if it is unvoiced."""
    frame = np.asarray(frame, dtype=float)
    min_lag = max(1, int(sample_rate / fmax))  # high pitch = short period
    max_lag = min(len(frame) // 2, int(sample_rate / fmin))
    if max_lag <= min_lag:
        raise ValueError("Frame length is too short for the specified fmin.")

    # One extra lag so step 5 can look at the neighbour of max_lag - 1.
    diff = difference_function(frame, max_lag + 1)
    d_prime = cmndf(diff)
    tau = absolute_thresholding(d_prime, min_lag, max_lag, threshold)

    if d_prime[tau] > 0.5:  # dip not deep enough: noise or silence
        return 0.0
    return sample_rate / parabolic_interp(d_prime, tau)


def yin_track(
    audio: np.ndarray,
    sample_rate: int,
    frame_length: int = 2048,
    hop_length: int = 512,
    fmin: float = 65.0,
    fmax: float = 2000.0,
    threshold: float = 0.15,
) -> np.ndarray:
    """
    Pitch over time: slide a window of frame_length samples along the audio,
    hop_length samples per step, and run yin() on each window.

    Returns one pitch per frame in Hz, 0.0 where unvoiced. Frame i starts at
    sample i * hop_length.
    """
    starts = range(0, len(audio) - frame_length + 1, hop_length)
    return np.array(
        [
            yin(audio[s : s + frame_length], sample_rate, fmin, fmax, threshold)
            for s in starts
        ]
    )


# ---------------------------------------------------------------------------
# Fast YIN pitch detection
# ---------------------------------------------------------------------------


def fast_difference_function(frame: np.ndarray, max_lag: int) -> np.ndarray:
    """
    Fast YIN difference function using a fixed integration window W = len(frame) - max_lag:
        d(tau) = sum_{j=0}^{W-1} (x[j] - x[j + tau])^2, for 0 <= tau < max_lag

    Expanded into fixed-window energy terms and cross-correlation:
        d(tau) = energy(x[0 : W]) + energy(x[tau : W + tau]) - 2 * r(tau)
    """
    n = len(frame)
    w = n - max_lag
    if w <= 0:
        raise ValueError("len(frame) must be strictly greater than max_lag")

    # Zero-pad to at least n. A size-N circular correlation adds lags tau - N and
    # tau + N onto lag tau. r is zero outside -(W-1) .. n-1, so with N >= n nothing
    # lands on the lags we keep (0 .. max_lag-1). No need for the full n + W - 1.
    fft_size = next_power_of_two(n)

    # Pad the fixed base window x[0:W] and the full frame x[0:n]
    padded_win = np.zeros(fft_size, dtype=frame.dtype)
    padded_win[:w] = frame[:w]

    padded_frame = np.zeros(fft_size, dtype=frame.dtype)
    padded_frame[:n] = frame

    # Cross-correlation via FFT: r(tau) = sum_{j=0}^{W-1} x[j] * x[j + tau]
    cross_spec = np.conj(fft(padded_win)) * fft(padded_frame)
    r_tau = ifft(cross_spec).real[:max_lag]

    # Prefix sums of squared frame for O(1) sliding window energy lookups
    prefix = np.concatenate(([0.0], np.cumsum(frame**2)))
    tau = np.arange(max_lag)

    energy_start = prefix[w]  # Constant scalar: sum of x[0 : W]^2
    energy_end = (
        prefix[w + tau] - prefix[tau]
    )  # Sliding window: sum of x[tau : W+tau]^2

    diff = energy_start + energy_end - 2.0 * r_tau
    diff[0] = 0.0
    return np.maximum(diff, 0.0)


def fast_yin(
    frame: np.ndarray,
    sample_rate: int,
    fmin: float = 65.0,
    fmax: float = 2000.0,
    threshold: float = 0.15,
) -> float:
    """Estimate the pitch (Hz) of one audio frame. Returns 0.0 if it is unvoiced."""
    frame = np.asarray(frame, dtype=float)
    min_lag = max(1, int(sample_rate / fmax))  # high pitch = short period
    max_lag = min(len(frame) // 2, int(sample_rate / fmin))
    if max_lag <= min_lag:
        raise ValueError("Frame length is too short for the specified fmin.")

    # One extra lag so step 5 can look at the neighbour of max_lag - 1.
    diff = fast_difference_function(frame, max_lag + 1)
    d_prime = cmndf(diff)
    tau = absolute_thresholding(d_prime, min_lag, max_lag, threshold)

    if d_prime[tau] > 0.5:  # dip not deep enough: noise or silence
        return 0.0
    return sample_rate / parabolic_interp(d_prime, tau)


def fast_yin_track(
    audio: np.ndarray,
    sample_rate: int,
    frame_length: int = 2048,
    hop_length: int = 512,
    fmin: float = 65.0,
    fmax: float = 2000.0,
    threshold: float = 0.15,
) -> np.ndarray:
    """
    Pitch over time: slide a window of frame_length samples along the audio,
    hop_length samples per step, and run yin() on each window.

    Returns one pitch per frame in Hz, 0.0 where unvoiced. Frame i starts at
    sample i * hop_length.
    """
    starts = range(0, len(audio) - frame_length + 1, hop_length)
    return np.array(
        [
            fast_yin(audio[s : s + frame_length], sample_rate, fmin, fmax, threshold)
            for s in starts
        ]
    )


# ---------------------------------------------------------------------------
# Check: our YIN vs librosa's YIN
# ---------------------------------------------------------------------------


def librosa_yin_track(audio, sample_rate, hop_length=512):
    """librosa's YIN with the same settings as our yin_track."""
    return librosa.yin(
        audio,
        fmin=65.0,
        fmax=2000.0,
        sr=sample_rate,
        frame_length=2048,
        hop_length=hop_length,
        trough_threshold=0.15,
        center=False,  # frame i starts at sample i * hop_length, like ours
    )


def compare_with_librosa(audio, sample_rate, filename="yin_vs_librosa.csv", hop_length=512):
    """
    Run our yin_track, our fast_yin_track and librosa's YIN on the same audio.
    Print how long each takes and how closely ours match librosa, then save the
    three pitch tracks to a CSV for visualizer.m.
    """
    tracks = {}
    for name, track in (
        ("yin", yin_track),
        ("fast_yin", fast_yin_track),
        ("librosa", librosa_yin_track),
    ):
        start = time.perf_counter()
        tracks[name] = track(audio, sample_rate, hop_length=hop_length)
        seconds = time.perf_counter() - start
        print(f"{name:>8}: {seconds:6.2f} s for {len(tracks[name]):,} frames")

    librosa_hz = tracks["librosa"]
    for name in ("yin", "fast_yin"):
        # librosa always returns a pitch, so compare only where ours hears one.
        voiced = tracks[name] > 0
        cents = 1200 * np.abs(np.log2(tracks[name][voiced] / librosa_hz[voiced]))
        print(
            f"{name:>8} vs librosa: {np.mean(cents < 50):.1%} of voiced frames within "
            f"half a semitone, median difference {np.median(cents):.1f} cents"
        )

    times = np.arange(len(librosa_hz)) * hop_length / sample_rate
    with open(filename, "w", newline="") as f:
        writer = csv.writer(f)
        writer.writerow(["time_s", "yin_hz", "fast_yin_hz", "librosa_hz"])
        writer.writerows(zip(times, tracks["yin"], tracks["fast_yin"], librosa_hz))
    print(f"Saved pitch tracks to {filename}")
    return times, tracks


# ---------------------------------------------------------------------------
# Benchmark: O(N^2) vs O(N log N)
# ---------------------------------------------------------------------------


def time_it(func, signal, repeats=5):
    """Average time in seconds for func(signal) over several runs."""
    func(signal)  # warm-up: builds cached tables, so only the transform is timed
    start = time.perf_counter()
    for _ in range(repeats):
        func(signal)
    return (time.perf_counter() - start) / repeats


def benchmark(sizes=(16, 32, 64, 128, 256, 512, 1024, 2048)):
    """
    Time the DFT, both of our FFTs and NumPy's FFT on random signals.
    Returns rows of [size, dft_s, fft_recursive_s, fft_s, numpy_s].
    """
    rows = []
    print(f"{'N':>6} | {'DFT':>9} | {'FFT rec':>9} | {'FFT iter':>9} | {'NumPy':>9}  (ms)")
    for size in sizes:
        signal = np.random.rand(size)
        times = [time_it(f, signal) for f in (dft, fft_recursive, fft, np.fft.fft)]
        rows.append([size] + times)
        print(f"{size:>6} | " + " | ".join(f"{t * 1000:>9.3f}" for t in times))
    return rows


def save_benchmark_csv(rows, filename="benchmark.csv"):
    """Save benchmark rows to a CSV file."""
    with open(filename, "w", newline="") as f:
        writer = csv.writer(f)
        writer.writerow(["size", "dft_s", "fft_recursive_s", "fft_s", "numpy_s"])
        writer.writerows(rows)
    print(f"Saved results to {filename}")


if __name__ == "__main__":
    here = Path(__file__).resolve().parent  # save CSVs next to visualizer.m
    save_benchmark_csv(benchmark(), here / "benchmark.csv")

    audio, sample_rate = librosa.load("Itim_Perfect.wav")  # mono

    # Spectrum of the whole song: pad with silence to a power of two.
    size = next_power_of_two(len(audio))
    padded = np.pad(audio, (0, size - len(audio)))
    start = time.perf_counter()
    spectrum = np.abs(fft(padded))
    print(f"FFT of {size:,} samples took {time.perf_counter() - start:.2f} seconds")

    half = size // 2
    freqs = np.arange(half) * sample_rate / size
    print(f"Loudest frequency: {freqs[np.argmax(spectrum[:half])]:.0f} Hz")

    # Pitch of the voice over time, checked against librosa's YIN.
    times, tracks = compare_with_librosa(audio, sample_rate, here / "yin_vs_librosa.csv")
    pitches = tracks["fast_yin"]

    fig, (top, bottom) = plt.subplots(2, 1, figsize=(10, 7))
    top.plot(freqs, spectrum[:half])
    top.set(
        xlim=(0, 2000),
        xlabel="Frequency (Hz)",
        ylabel="Strength",
        title="FFT of the whole song",
    )
    bottom.plot(times, np.where(pitches > 0, pitches, np.nan), ".", markersize=2)
    bottom.set(xlabel="Time (s)", ylabel="Pitch (Hz)", title="YIN pitch track")
    fig.tight_layout()
    plt.show()
