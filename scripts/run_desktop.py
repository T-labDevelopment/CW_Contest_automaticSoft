"""Windows desktop entry point. '--self-check-out' checks packed runtime without RF."""
from __future__ import annotations

import json
from pathlib import Path
import sys


def main() -> None:
    if len(sys.argv) == 3 and sys.argv[1] == "--self-check-out":
        # No serial-port enumeration, microphone recording or TX on this path.
        import sqlite3
        import tkinter
        import serial             # bundled pyserial
        import sounddevice        # bundled optional Windows Audio dependency
        from cwcontest import audio_cw, core, desktop_data, receive_monitor
        Path(sys.argv[2]).write_text(json.dumps({
            "application": "ICOM_CW_AutoContest",
            "packed_modules": ["tkinter", "sqlite3", "serial", "sounddevice", "cwcontest"],
            "cw_decoder_available": callable(audio_cw.decode_wav),
            "receive_monitor_available": callable(receive_monitor.decode_file),
            "transmitter_enabled": False,
        }, ensure_ascii=False, indent=2), encoding="utf-8")
        return
    if len(sys.argv) == 3 and sys.argv[1] == "--virtual-self-check-out":
        # Exercise the same frozen-app virtual adapter without real devices.
        import tempfile
        from cwcontest.virtual_app_adapter import GuiRadioLab
        from cwcontest.virtual_loop import EXPECTED
        with tempfile.TemporaryDirectory() as tmp:
            results=[]
            for (mode,scenario),expected in EXPECTED.items():
                r=GuiRadioLab(mode,scenario,Path(tmp)/(mode+"-"+scenario)).run()
                results.append({"mode":mode,"scenario":scenario,"status":r["status"],
                    "passed":r["status"]==expected and not r["rf_enabled"] and not r["real_log_written"],
                    "preview":r["simulated_preview"]})
            ok=all(r["passed"] for r in results)
            Path(sys.argv[2]).write_text(json.dumps({"passed":ok,"cases":results,
                "rf_enabled":False,"real_log_written":False},indent=2),encoding="utf-8")
        if not ok:raise SystemExit(1)
        return
    if len(sys.argv) == 2 and sys.argv[1] == "--virtual-contest":
        from cwcontest.virtual_app_gui import main as launch_virtual
        launch_virtual()
        return
    if len(sys.argv) > 1 and sys.argv[1] == "--ic705-receive":
        import tkinter as tk
        from cwcontest.ic705_pilot_gui import IC705ReceivePilotWindow
        root = tk.Tk()
        root.withdraw()
        pilot = IC705ReceivePilotWindow(root)
        root.wait_window(pilot.window)
        root.destroy()
        return
    if len(sys.argv) > 1:
        raise SystemExit("Unsupported argument. Use --self-check-out PATH, --ic705-receive, --virtual-contest or --virtual-self-check-out PATH")
    from cwcontest.desktop import main as launch_desktop
    launch_desktop()


if __name__ == "__main__":
    main()
