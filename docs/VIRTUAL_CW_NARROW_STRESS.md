# Virtual CW Lab v0.5 — narrow model and repeated CQ
v0.4 remains unchanged. Two new independent experiments, no hardware access or actual logs.
 
## Narrow model
Actual upstream e04/deepcw-engine at 79104fbe1ea0abd09eb27c6ebf9c6bab364d0d7f, verified narrow model and metadata blob SHA. Fixed existing NumPy / ONNX Runtime pins. Use three FFT bins at each blind detected peak, shift metadata frequency bounds (no retraining), reuse one CPU ONNX session. Peak scan at 12.5Hz grid with 160ms Hann analysis. Per capture decode up to 5 tones. Existing repeated exact-call selector and <100Hz detected-neighbor hold rule retained. No real RF or automatic TX. 18 two-station cases (20/30/40WPM x 0/12.5/25/50/100/200Hz), two mixed-speed 3/5 station cases and one single-station control. Independent randomized start offsets in two captures. Evaluate correct/hold/wrong/ambiguous pick (same-pitch). Same-tone ambiguity can be invisible to a peak detector: never claim general identity proof; CI flags any same-pitch pick. No ground truth is passed to the selector. Results are diagnostic, not general recognition accuracy.
 
## CQ cycles
100 accelerated RUN cycles, deterministic seed 705, new Session each cycle, same in-memory worked set, mixed two-station fixture every fourth cycle, random normal/retry/wrong-lane/conflicting-number/silence on selected stations. Validate returned CW via independent peer decoder; report actual elapsed time, completed, no-candidate, hold and wrong. No real time pacing, no Windows GUI, no persistent process endurance claim. This is an accelerated state-reset/duplicate-rejection experiment; long wall-clock soak and actual RF remain unverified.
 
Run CI or locally Python 3.13.5 with existing pins:
```powershell
$env:PYTHONPATH = "$PWD/src"
python -m cwcontest.virtual_cq_stress --cycles 100 --seed 705 --out lab-cq-stress/report.json
python -m cwcontest.virtual_narrow_matrix --upstream upstream-deepcw --out lab-narrow/report.json
```
