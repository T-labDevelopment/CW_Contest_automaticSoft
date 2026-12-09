# Virtual CW Lab v0.4 — selective caller and exchange recovery
Additive virtual experiment, previous successful v0.3 and actual model tests retained. No changes to production FSM, real serial/GUI, or real logs.
 
- Coarse blind audio pitch scan (400–1100 Hz, 25 Hz grid, 100 ms window), existing Goertzel decode per detected peak, maximum five peaks. Select one exact repeated call from two captures, exclude worked calls, rank by observed tone strength, refuse close detected peaks (<100 Hz). No callsign lookup or forced correction. Pitch is not proof of physical identity; same-pitch overlap or a false valid decode may not be detected. Synthetic scan test uses 650/950 Hz and repeats a clean two-tone fixture; this is not a general pileup solution.
- After selecting one station, require one detected lane within 25 Hz and unchanged epoch for exchange. Other lane or wrong addressed call requests AGN?; epoch change aborts. No cross-lane merge. Unaddressed valid NR requires a second matching complete copy, otherwise NR?. Explicit addressed full valid NR accepted in this isolated lab. Two retries maximum by default; failure aborts with no preview. The extra copy requirement is deliberately conservative and is not a final operating latency target.
- Only numeric fields map T=0, N=9, A=1; RST variants of 599 only. Power letter H/M/L/P unchanged, no guessing missing characters. Existing ALL JA or ACAG shape validation (not actual code roster). Other RST values and other cut letters are not implemented. Outgoing RST 599 preserved.
- Existing Session/SPSession and CI-V frame generation reused. Independent peer decoder checks returned audio. Nine cases: normal, worked, partial NR retry, wrong tone, wrong call, conflict, epoch change, silence, S&P retry. These fixtures are burst-fed Goertzel, not the DeepCW narrow model or real-time live GUI.
 
Windows PowerShell / Python 3.13.5:
```powershell
$env:PYTHONPATH = "$PWD/src"
python -m unittest discover -s tests -p test_virtual_contest_recovery.py -v
python -m cwcontest.virtual_contest_recovery --out lab-recovery/report.json
```
Report contains selected station, measured tone candidates, virtual TX trace and preview only. No real QSO or RF. 
