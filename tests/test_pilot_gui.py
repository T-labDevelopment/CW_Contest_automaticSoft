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

    def test_sp_rehearsal_from_settings_no_log(self):
        self.app.call_var.set("JA1AAA")
        self.app.nr_var.set("11M")
        self.app.start_var.set("2026-04-25 21:00")
        self.app.end_var.set("2026-04-26 21:00")
        self.app.operation_mode_var.set("S_AND_P")
        self.app._on_save()
        self.assertEqual(self.app.settings.operation_mode,"S_AND_P")
        dialog=self.app._open_pilot_simulation()
        labels=[];buttons=[]; outputs=[]
        def scan(widget):
            for c in widget.winfo_children():
                if isinstance(c, ttk.Label): labels.append(c.cget("text"))
                if isinstance(c, ttk.Button): buttons.append(c)
                if isinstance(c, tk.Text): outputs.append(c)
                scan(c)
        scan(dialog)
        self.assertTrue(any("呼び返し" in label for label in labels))
        go=next(b for b in buttons if "模擬QSO実行" in b.cget("text"))
        go.invoke()
        response=outputs[0].get("1.0","end")
        self.assertIn("S&P",response)
        self.assertIn("JA2BBB",response)
        self.assertIn("模擬交信が成立",response)
        self.assertFalse(self.app.storage.log_path(self.app.settings).exists())
        dialog.destroy()

if __name__=="__main__":unittest.main()
