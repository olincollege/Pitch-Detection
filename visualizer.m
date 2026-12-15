% Plots the results saved by YIN_Algorithm.py (run that first; it writes the
% CSV files into this folder).
%   Figure 1: FFT benchmark, our DFT and FFTs vs NumPy's FFT
%   Figure 2: pitch track, our YIN vs librosa's YIN

%% Figure 1: time per transform vs signal length
bench = readtable("benchmark.csv");

figure('Theme', 'light');  % white background for reports and slides
loglog(bench.size, bench.dft_s * 1000, '-o', 'LineWidth', 1.5, 'DisplayName', 'DFT, O(N^2)'); hold on;
loglog(bench.size, bench.fft_recursive_s * 1000, '-o', 'LineWidth', 1.5, 'DisplayName', 'Our recursive FFT');
loglog(bench.size, bench.fft_s * 1000, '-o', 'LineWidth', 1.5, 'DisplayName', 'Our iterative FFT');
loglog(bench.size, bench.numpy_s * 1000, '-o', 'LineWidth', 1.5, 'DisplayName', 'NumPy FFT');
hold off;

xlabel('signal length N (samples)');
ylabel('time per transform (ms)');
title('FFT benchmark: our implementations vs NumPy');
grid on;
legend('Location', 'northwest');
exportgraphics(gcf, "fft_benchmark.png");

%% Figure 2: pitch over time, our YIN vs librosa's YIN
pitch = readtable("yin_vs_librosa.csv");
show_seconds = [30 45];  % which part of the song to show

yin_hz = pitch.yin_hz;            yin_hz(yin_hz == 0) = NaN;    % 0 means no pitch heard
fast_hz = pitch.fast_yin_hz;      fast_hz(fast_hz == 0) = NaN;
librosa_hz = pitch.librosa_hz;    librosa_hz(isnan(yin_hz)) = NaN; % librosa always gives a pitch; hide it where ours hears none

figure('Theme', 'light');  % white background for reports and slides
plot(pitch.time_s, librosa_hz, '-', 'LineWidth', 4, 'Color', [0.8 0.8 0.8], 'DisplayName', 'librosa YIN'); hold on;
plot(pitch.time_s, yin_hz, '.', 'MarkerSize', 10, 'Color', [0 0.45 0.74], 'DisplayName', 'Our YIN');
plot(pitch.time_s, fast_hz, '.', 'MarkerSize', 5, 'Color', [0.85 0.33 0.1], 'DisplayName', 'Our fast YIN');
hold off;

xlim(show_seconds);
xlabel('time (s)');
ylabel('pitch (Hz)');
title("Pitch track: our YIN vs librosa's YIN");
grid on;
legend();
exportgraphics(gcf, "yin_vs_librosa.png");
