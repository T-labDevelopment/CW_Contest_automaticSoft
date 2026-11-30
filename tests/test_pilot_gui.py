import tempfile
from pathlib import Path
import tkinter as tk
from tkinter import ttk
import unittest

from cwcontest.desktop import DesktopApp
from cwcontest.desktop_data import DesktopStorage


class OfflinePilotGuiTests(unittest.TestCase):
    def setUp(self):
        try:
            self.root=tk.Tk()
        except tk.TclError as exc:
            self.skipTest(f"display unavailable: {exc}")
        self.temp=tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.app=DesktopApp(self.root,DesktopStorage(Path(self.temp.name),year=2026))
        self.addCleanup(self.destroy)

    def destroy(self):
        try:
            for win in list(self.root.winfo_children()):
                if isinstance(win,tk.Toplevel) and win.winfo_exists():
                    win.destroy()
            if self.root.winfo_exists():
                self.app._on_close()
        except tk.TclError: pass

    def test_mock_qso_dialog_does_not_write_actual_log(self):
        self.app.call_var.set("JA1AAA")
        self.app.nr_var.set("11M")
        self.app.start_var.set("2026-04-25 21:00")
        self.app.end_var.set("2026-04-26 21:00")
        self.app._on_save()
        dialog=self.app._open_pilot_simulation()
        buttons=[]; textboxes=[]
        def scan(widget):
            for child in widget.winfo_children():
                if isinstance(child,ttk.Button): buttons.append(child)
                if isinstance(child,tk.Text): textboxes.append(child)
                scan(child)
        scan(dialog)
        self.assertEqual(len(textboxes),1)
        go=next(b for b in buttons if "模擬QSO実行" in b.cget("text"))
        go.invoke()
        output=textboxes[0].get("1.0","end")
        self.assertIn("JA2BBB",output)
        self.assertIn("TX_PLAN",output)
        self.assertIn("実交信ログへの登録なし",output)
        self.assertFalse(self.app.storage.log_path(self.app.settings).exists())
        dialog.destroy()

if __name__=="__main__":unittest.main()
