# Windows GUI virtual integration pilot
2026-12-09, host v0.15.0, separate virtual development branch. Existing actual IC-705 and main untouched.

Main settings window adds "仮想コンテスト試験（RF禁止）", starts the same app with --virtual-contest in a separate process. This path never creates DesktopApp/DesktopStorage, opens COM/audio devices, imports a contest log, or accesses external logging. The virtual UI uses synthetic T0TEST/10M and fixed 7.025 MHz. RUN/SP and eight original scenarios, realtime or accelerated, start/STOP, turn-by-turn transmitted/received text and peer's independent audio decode, preview only. Output %LOCALAPPDATA%/JARL_CW_VirtualLab/sessions/new unique directory. WAV and JSON separate from production data. Real mode is not modified beyond launcher addition.

For PyInstaller windowed mode, avoid sys.executable -m child and missing stdout/stdin. A local PCM queue adapter shares RadioStreamLab, StreamLab, VirtualLab, VirtualWire and reference peer decoding. Peer receives only PCM, independently validates actual TX. GUI process separate from real app; peer within GUI process, not separate process. Existing external-process labs stay unchanged. PCM block hooks check STOP and RUN state. No guarantee of interrupting arbitrary blocking I/O. Real-time switch paces both TX and RX approximately. Tests exercise source GUI, STOP, eight adapter scenarios, packed self-check, and unchanged receive-only self-check. No physical RF or real logging. Standard Goertzel only in this pilot; DeepCW external-model and narrow multi-lane labs remain separate. Recovery/multi-station GUI controls not yet integrated. Synthetic fixed settings only, no production callsign import. Existing CI-V driver remains unchanged. Portable build unsigned; Apex One and physical radio untested. Actual GUI interactions tested in source Windows CI, packed adapter checked without opening GUI (not a packed click-through test).

Run with normal launcher button or:
```powershell
.\ICOM_CW_AutoContest.exe --virtual-contest
```
No extra Python installation in portable build. Extract entire folder. For source, PYTHONPATH=src then python scripts/run_desktop.py --virtual-contest.
