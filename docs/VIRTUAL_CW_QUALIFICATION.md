# Virtual CW Lab v0.3 — qualification
Existing v0.1/v0.2 retained. No real radio I/O, no real log writes.
- VirtualWire implements SerialLike in memory, CI-V A4h, dynamic BCD telemetry, echo, fragmented replies, wrong ID, disconnect, optional NG, 17h/abort, TX status. Existing IC7300 driver and IC705 read code are used; actual COM and radio firmware are not tested.
- RadioStreamLab routes accepted fake CI-V 17h text to existing PCM stream. TX state is modeled, not measured RF. Lab sends only with valid CW, frequency, BK-IN and RX state.
- Channel matrix: 20 cases, synthetic 15–40 WPM, tone offsets, seeded white Gaussian noise, fading, two-tone QRM; report exact and character error rate. Non-baseline accuracy is measurement, not a pass claim. No live QRM/pileup classifier is added.
- Tournament: 8 rounds x 6 sequential calls, 5 expected completions, 35 duplicates, 8 incomplete holds. Existing S&P FSM and candidate selection, in-memory worked index only. This is accelerated repeated attempts, not a wall-clock endurance test. No simultaneous full QSO tracking.
- DeepCW actual ONNX comparison using upstream commit 79104fbe1ea0abd09eb27c6ebf9c6bab364d0d7f (MIT), verified blob hashes, same PCM fixtures, existing worker, existing pyproject pins. No model redistribution; CI checkout only. Accuracy is recorded, not proof of automatic QSO eligibility. Each case starts a new worker; timing includes model load and processing. Live GUI/real audio transport and RF remain outside scope.
 
Run from project root with Python 3.13.5:
```powershell
$env:PYTHONPATH = "$PWD/src"
python -m cwcontest.virtual_qualification --out lab-qualification --rounds 8
python -m unittest discover -s tests -v
```
CI also runs real model evaluation separately. Outputs contain synthetic WAV and JSON only. Tests must not be interpreted as JARL/legal authorization.

## Real-model virtual QSO extension
A persistent actual DeepCW worker now decodes each collected virtual PCM burst after reset/flush. Its result alone is used by the existing RUN/S&P FSM; Goertzel output is retained for diagnostics but is never a fallback. A separate physical no-signal gate suppresses hallucinations on empty bursts. The peer independently checks the returned CW waveform. All eight original normal/abnormal scenarios run with the real model; exact expected outcomes are required for CI success, even if a genuine recognition failure causes a safe hold. A failure must be recorded, not corrected by substituting the fixture text. Processing time excludes actual RF but includes worker reset, chunk ingestion, and flush. This is burst-fed real-model testing, not live incremental GUI decoding. No actual radio control or real log saving.
