"""Double-clickable offline viewer for zfc_check. Requires Python 3.10+ with Tk."""
from __future__ import annotations

from pathlib import Path
import queue
import shutil
import sys
import threading
import tkinter as tk
from tkinter import filedialog, ttk

from zfc_check import format_report, inspect_path

BG, CARD, INK, MUTED = "#f1f3f6", "#ffffff", "#162232", "#4d6177"
ACCENT, DARK, WARN = "#12614f", "#153d36", "#9f401b"
FONT = "Microsoft YaHei UI" if sys.platform == "win32" else "TkDefaultFont"


class Viewer:
    def __init__(self, root: tk.Tk):
        self.root = root
        self.pending = queue.Queue()
        self.path: Path | None = None
        self.busy = False
        self.can_extract = False
        self.report = ""
        self.decode = tk.BooleanVar(value=False)
        self.has_ffmpeg = bool(shutil.which("ffmpeg"))
        root.title("Z fc Prism  /  离线检查")
        root.configure(bg=BG)
        root.option_add("*Font", (FONT, 10))
        root.columnconfigure(0, weight=1)
        root.rowconfigure(2, weight=1)
        header = tk.Frame(root, bg=DARK, padx=23, pady=16)
        header.grid(row=0, column=0, sticky="ew")
        tk.Label(header, text="Z fc Prism", font=(FONT, 16, "bold"), bg=DARK, fg="white").pack(side="left")
        tk.Label(header, text="取景与实况检查", bg=DARK, fg="#ccede4").pack(side="left", padx=16)
        tk.Label(header, text="离线  ·  只读检查", bg=DARK, fg="#ccede4").pack(side="right")

        actions = tk.Frame(root, bg=BG)
        actions.grid(row=1, column=0, sticky="ew", padx=22, pady=15)
        self.folder = self.button(actions, "选择文件夹", self.pick_folder, True)
        self.file = self.button(actions, "打开日志或照片", self.pick_file)
        self.verify = tk.Checkbutton(
            actions, text="逐帧解码视频" if self.has_ffmpeg else "逐帧解码需 FFmpeg",
            bg=BG, activebackground=BG, fg=INK, variable=self.decode, command=self.refresh,
        )
        self.verify.pack(side="right")
        card = tk.Frame(root, bg=CARD, padx=17, pady=14)
        card.grid(row=2, column=0, sticky="nsew", padx=22)
        card.columnconfigure(0, weight=1)
        card.rowconfigure(1, weight=1)
        self.status = tk.Label(card, anchor="w", fg=ACCENT, bg=CARD, font=(FONT, 11, "bold"))
        self.status.grid(row=0, column=0, sticky="ew", pady=(0, 8))
        self.body = tk.Text(card, width=74, height=15, bg=CARD, fg=INK, bd=0, highlightthickness=0,
                            font=(FONT, 11), spacing1=5, spacing3=5, wrap="char", padx=1)
        self.body.grid(row=1, column=0, sticky="nsew")
        scroll = ttk.Scrollbar(card, orient="vertical", command=self.body.yview)
        scroll.grid(row=1, column=1, sticky="ns")
        self.body.configure(yscrollcommand=scroll.set)
        footer = tk.Frame(root, bg=BG)
        footer.grid(row=3, column=0, sticky="ew", padx=22, pady=15)
        self.save = self.button(footer, "另存 MP4", self.extract)
        self.copy = self.button(footer, "复制报告", self.copy_report)
        self.note = tk.Label(footer, text="仅另存视频时创建新文件", bg=BG, fg=MUTED)
        self.note.pack(side="right")
        self.show("选择一次拍摄的资料",
                  "检查一组文件\n选择存储卡根目录或备份文件夹。工具会读取 ZFC 中的日志和配置，"
                  "并检查最近 5 张 LVP 副本。\n\n"
                  "检查一张实况照片\n单独打开以 LVP_ 开头的 JPG。确认视频结构完整后，可以另存 MP4。"
                  "原始 DSC 照片通常只含静态图。\n\n"
                  "检查取景器遮罩\n打开 VIEWLOG.BIN。记录能说明遮罩绘制到了哪一步，实际画面仍需在取景器里确认。")
        self.controls()
        root.update_idletasks()
        root.minsize(min(620, root.winfo_screenwidth()), min(400, root.winfo_screenheight()))
        root.protocol("WM_DELETE_WINDOW", self.close)

    @staticmethod
    def button(parent, title, command, primary=False):
        b = tk.Button(parent, text=title, command=command, bg=ACCENT if primary else CARD,
                      fg=CARD if primary else INK, activebackground=DARK, activeforeground=CARD,
                      relief="flat", padx=14, pady=6, bd=0, cursor="hand2")
        b.pack(side="left", padx=(0, 10))
        return b

    def controls(self):
        for b in (self.folder, self.file):
            b["state"] = "disabled" if self.busy else "normal"
        self.verify["state"] = "normal" if self.has_ffmpeg and not self.busy else "disabled"
        self.save["state"] = "normal" if self.can_extract and not self.busy else "disabled"
        self.copy["state"] = "normal" if self.report and not self.busy else "disabled"

    def show(self, title, body, warning=False):
        self.status.configure(text=title, fg=WARN if warning else ACCENT)
        self.body.configure(state="normal")
        self.body.delete("1.0", "end")
        self.body.insert("1.0", body)
        self.body.configure(state="disabled")
        self.body.yview_moveto(0)

    def pick_folder(self):
        path = filedialog.askdirectory(parent=self.root, title="选择存储卡根目录或导出目录", mustexist=True)
        if path:
            self.open(Path(path))

    def pick_file(self):
        path = filedialog.askopenfilename(parent=self.root, title="选择日志、配置或照片",
                                          filetypes=[("日志与照片", "*.bin *.jpg *.jpeg"), ("全部文件", "*")])
        if path:
            self.open(Path(path))

    def refresh(self):
        if self.path and not self.busy:
            self.open(self.path)

    def extract(self):
        if not self.can_extract or not self.path or self.busy:
            return
        target = filedialog.asksaveasfilename(parent=self.root, title="另存视频，请使用新文件名",
                                             initialdir=str(Path.home()), initialfile=self.path.stem + ".mp4",
                                             defaultextension=".mp4", filetypes=[("MP4 视频", "*.mp4")],
                                             confirmoverwrite=False)
        if target:
            self.open(self.path, Path(target))

    def open(self, path: Path, target: Path | None = None):
        if self.busy:
            return
        retry = target is not None and self.path == path and self.can_extract
        self.path, self.busy = path, True
        self.note.configure(text="正在读取文件…")
        self.controls()
        decode = self.decode.get()

        def work():
            try:
                report = inspect_path(path, decode=decode, extract=target)
                valid = path.is_file() and any(p["kind"] == "lvp" for p in report["photos"])
                self.pending.put((report, valid or retry))
            except Exception as exc:
                self.pending.put((dict(logs={}, photos=[], errors={"读取": str(exc)}, hints=[]), False))

        threading.Thread(target=work, daemon=False).start()
        self.root.after(60, self.finish)

    def finish(self):
        try:
            result, self.can_extract = self.pending.get_nowait()
        except queue.Empty:
            self.root.after(60, self.finish)
            return
        self.busy = False
        self.report = format_report(result)
        label = self.path.name or self.path.drive or str(self.path)
        if len(label) > 30:
            label = label[:15] + "…" + label[-12:]
        errors = len(result["errors"])
        summary = f"{label}    ·    日志和设置 {len(result['logs'])}    照片 {len(result['photos'])}"
        if errors:
            summary += f"    异常 {errors}"
        self.show(summary, self.report, bool(errors))
        self.note.configure(text="原文件未修改" if not errors else "请查看报告中的检查失败项")
        self.controls()

    def close(self):
        if self.busy:
            self.note.configure(text="检查完成后即可关闭窗口")
            return
        self.root.destroy()

    def copy_report(self):
        if self.report:
            self.root.clipboard_clear()
            self.root.clipboard_append(self.report)
            self.note.configure(text="已复制报告，请检查后再分享")


def main():
    root = tk.Tk()
    app = Viewer(root)
    if len(sys.argv) == 2:
        app.open(Path(sys.argv[1]))
    root.mainloop()


if __name__ == "__main__":
    main()
