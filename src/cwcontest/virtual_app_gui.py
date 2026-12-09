"""Virtual-only contest UI, isolated from DesktopStorage and physical I/O."""
from pathlib import Path
from datetime import datetime
from queue import Queue, Empty
from threading import Thread, Event
from uuid import uuid4
import os
import tkinter as tk
from tkinter import ttk
from .virtual_app_adapter import GuiRadioLab
from .virtual_loop import SCENARIOS

def default_output():
    # Not the production database/log/export directory.
    return Path(os.environ.get("LOCALAPPDATA",str(Path.home())))/"JARL_CW_VirtualLab"/"sessions"

class VirtualContestWindow:
    def __init__(self,root,output_root=None):
        self.root=root
        self.output_root=Path(output_root) if output_root is not None else default_output()
        self.events=Queue()
        self.worker=None
        self.cancel=None
        self.result=None
        self.closing=False
        self.after_id=None
        self.mode=tk.StringVar(value="RUN")
        self.scenario=tk.StringVar(value="normal")
        self.realtime=tk.BooleanVar(value=True)
        self.status=tk.StringVar(value="待機中")
        self.frequency=tk.StringVar(value="7.025.000 Hz (仮想)")
        self.summary=tk.StringVar(value="仮想QSO未成立")
        root.title("ICOM CWコンテスト — 仮想試験専用 / RF禁止")
        root.geometry("780x620")
        root.minsize(620,440)
        root.protocol("WM_DELETE_WINDOW",self.close)
        body=ttk.Frame(root,padding=14);body.pack(fill="both",expand=True)
        ttk.Label(body,text="仮想コンテスト試験 — 実機接続・RF送信・実ログ登録なし",
                  foreground="#9a3018",font=("",12,"bold")).pack(anchor="w")
        ttk.Label(body,textvariable=self.frequency,font=("",19,"bold")).pack(anchor="w",pady=8)
        ttk.Label(body,text="試験専用 T0TEST / 599 10M・20WPM・700Hz").pack(anchor="w")
        bar=ttk.Frame(body);bar.pack(fill="x",pady=8)
        self.mode_box=ttk.Combobox(bar,textvariable=self.mode,values=("RUN","SP"),state="readonly",width=8)
        self.mode_box.pack(side="left")
        self.mode_box.bind("<<ComboboxSelected>>",self.mode_changed)
        self.scenario_box=ttk.Combobox(bar,textvariable=self.scenario,values=SCENARIOS["RUN"],state="readonly",width=18)
        self.scenario_box.pack(side="left",padx=6)
        self.speed_box=ttk.Checkbutton(bar,text="実時間",variable=self.realtime)
        self.speed_box.pack(side="left",padx=6)
        self.start_button=ttk.Button(bar,text="開始",command=self.start)
        self.start_button.pack(side="left",padx=5)
        self.stop_button=ttk.Button(bar,text="STOP",command=self.stop,state="disabled")
        self.stop_button.pack(side="left",padx=5)
        ttk.Label(body,textvariable=self.status).pack(anchor="w")
        self.tree=ttk.Treeview(body,columns=("step","side","text"),show="headings",height=12)
        for key,label,width in (("step","ターン",55),("side","方向",85),("text","CW内容",470)):
            self.tree.heading(key,text=label)
            self.tree.column(key,width=width,stretch=key=="text")
        self.tree.pack(fill="both",expand=True,pady=8)
        ttk.Label(body,textvariable=self.summary,wraplength=710).pack(anchor="w")
        self.path_var=tk.StringVar(value=str(self.output_root))
        ttk.Label(body,textvariable=self.path_var,wraplength=710).pack(anchor="w",pady=6)
        self._schedule()
    def mode_changed(self,_event=None):
        self.scenario_box.configure(values=SCENARIOS[self.mode.get()])
        self.scenario.set("normal")
    def _busy(self,busy):
        for widget in (self.mode_box,self.scenario_box):
            widget.configure(state="disabled" if busy else "readonly")
        for widget in (self.speed_box,self.start_button):
            widget.configure(state="disabled" if busy else "normal")
        self.stop_button.configure(state="normal" if busy else "disabled")
    def start(self):
        if self.worker is not None:return
        mode,scenario=self.mode.get(),self.scenario.get()
        if scenario not in SCENARIOS.get(mode,()):
            self.status.set("試験条件が不正です");return
        realtime=self.realtime.get()
        out=self.output_root/(datetime.now().strftime("%Y%m%d_%H%M%S")+"_"+uuid4().hex[:8])
        self.path_var.set(str(out))
        self.cancel=Event()
        self.result=None
        self.tree.delete(*self.tree.get_children())
        self.summary.set("仮想QSO未成立")
        self.status.set("仮想試験実行中")
        self._busy(True)
        def work():
            try:
                lab=GuiRadioLab(mode,scenario,out,cancel=self.cancel,
                                notify=self.events.put,realtime=realtime)
                self.events.put({"kind":"done","result":lab.run()})
            except Exception as exc:
                self.events.put({"kind":"error","error":str(exc)})
        self.worker=Thread(target=work,daemon=False)
        self.worker.start()
    def stop(self):
        if self.cancel is not None:
            self.cancel.set()
            self.status.set("停止要求")
    def _schedule(self):
        self.after_id=self.root.after(50,self.poll)
    def poll(self):
        self.after_id=None
        while True:
            try:e=self.events.get_nowait()
            except Empty:break
            kind=e["kind"]
            if kind=="turn" and e["tx"] is not None:
                self.tree.insert("","end",values=(e["step"],"仮想TX",e["tx"]))
            elif kind=="rx":
                self.tree.insert("","end",values=(e["step"],"相手局確認",e["peer_decoded_tx"] or "無送信"))
                self.tree.insert("","end",values=(e["step"],"仮想RX",e["rx"] or "無信号"))
                self.frequency.set(f'{e["frequency_hz"]:,} Hz（仮想）')
            elif kind=="done":
                self.result=e["result"]
                self.status.set(self.result["status"]+(" / 期待動作一致" if self.result["passed"] else ""))
                q=self.result.get("simulated_preview")
                if q:self.summary.set("仮想QSO成立（未記録）: "+q["callsign"]+" / "+q["rcvd_rst"]+" "+q["rcvd_nr"])
            elif kind=="error":
                self.status.set("ERROR: "+e["error"])
        if self.worker is not None and not self.worker.is_alive():
            self.worker.join()
            self.worker=None
            self._busy(False)
        if self.closing and self.worker is None:
            self.root.destroy();return
        self._schedule()
    def close(self):
        self.closing=True
        self.stop()
        if self.worker is None:
            if self.after_id is not None:self.root.after_cancel(self.after_id)
            self.root.destroy()

def main():
    root=tk.Tk()
    VirtualContestWindow(root)
    root.mainloop()
