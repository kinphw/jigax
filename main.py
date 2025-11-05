#!/usr/bin/env python3
# csv_extractor.py (clean single-window version)
import os
import sys
import tkinter as tk
from tkinter import filedialog, messagebox, ttk
from dataclasses import dataclass
from typing import Optional
import logging
from pathlib import Path
import io

import pandas as pd
from drop import PkCleanser


def detect_encoding(path: str, sample_size: int = 65536) -> str:
    """Best-effort encoding detection with fallback to utf-8-sig."""
    try:
        import chardet
        with open(path, "rb") as f:
            raw = f.read(sample_size)
        enc = chardet.detect(raw).get("encoding") or "utf-8-sig"
        return enc.replace("ascii", "utf-8")
    except Exception:
        return "utf-8-sig"


@dataclass
class Session:
    src_path: Optional[str] = None
    encoding: str = "utf-8-sig"
    df: Optional[pd.DataFrame] = None


class App(tk.Tk):
    def __init__(self) -> None:
        super().__init__()
        # window
        self.title("CSV Extractor")
        self.geometry("900x600")
        self.resizable(True, True)
        # logging
        Path("logs").mkdir(parents=True, exist_ok=True)
        self._logger = logging.getLogger("jigax")
        if not self._logger.handlers:
            h = logging.FileHandler("logs/xvba_debug.log", encoding="utf-8")
            fmt = logging.Formatter("%(asctime)s %(levelname)s %(message)s")
            h.setFormatter(fmt)
            self._logger.addHandler(h)
            self._logger.setLevel(logging.DEBUG)
        self._logger.debug("App.__init__ start")
        # state
        self.session = Session()
        self.current_result: Optional[pd.DataFrame] = None
        self.stash: list[pd.DataFrame] = []
        self.preview_win: Optional[tk.Toplevel] = None
        self.last_dir: str = os.getcwd()

        # left controls
        left = tk.Frame(self)
        left.pack(side="left", fill="y", padx=10, pady=10)

        self.column_label = tk.Label(left, text="1) 컬럼을 선택하세요")
        self.column_label.pack(anchor="w")
        self.list_frame = tk.Frame(left)
        self.list_frame.pack(fill="x", pady=(0, 6))
        self.column_list = tk.Listbox(self.list_frame, height=14, exportselection=False)
        self.column_list.pack(side="left", fill="y")
        self.scroll = tk.Scrollbar(self.list_frame, orient=tk.VERTICAL, command=self.column_list.yview)
        self.scroll.pack(side="right", fill="y")
        self.column_list.configure(yscrollcommand=self.scroll.set)

        self.query_label = tk.Label(left, text="2) 해당 컬럼에서 '포함'으로 검색할 값")
        self.query_label.pack(anchor="w")
        self.query_entry = tk.Entry(left, width=40)
        self.query_entry.pack(anchor="w", pady=(0, 6))
        self.case_var = tk.IntVar(value=0)
        self.case_check = tk.Checkbutton(left, text="대소문자 구분", variable=self.case_var)
        self.case_check.pack(anchor="w", pady=(0, 12))

        bottom = tk.Frame(left)
        bottom.pack(fill="x")
        self.row1 = tk.Frame(bottom); self.row1.pack(fill="x", pady=(4,2))
        self.row2 = tk.Frame(bottom); self.row2.pack(fill="x", pady=2)
        self.row3 = tk.Frame(bottom); self.row3.pack(fill="x", pady=(2,4))

        self.preview_btn = tk.Button(self.row1, text="미리보기(상위 20행)", command=self.preview, state="disabled")
        self.preview_btn.pack(side="left", padx=4)
        self.execute_btn = tk.Button(self.row1, text="실행", command=self.execute_selection, state="disabled")
        self.execute_btn.pack(side="left", padx=4)

        self.run_btn = tk.Button(self.row2, text="현재저장", command=self.save_current_choose, state="disabled")
        self.run_btn.pack(side="left", padx=4)
        self.stash_btn = tk.Button(self.row2, text="스택저장", command=self.stack_current, state="disabled")
        self.stash_btn.pack(side="left", padx=4)

        self.add_file_btn = tk.Button(self.row3, text="파일변경(추가)", command=self.add_file, state="disabled")
        self.add_file_btn.pack(side="left", padx=4)
        self.export_stash_btn = tk.Button(self.row3, text="누적스택내보내기", command=self.export_stash_choose, state="disabled")
        self.export_stash_btn.pack(side="left", padx=4)
        self.cleanse_btn = tk.Button(self.row3, text="스택클렌징(PK)", command=self.cleanse_stash_pk, state="disabled")
        self.cleanse_btn.pack(side="left", padx=4)

        self.stash_label = tk.Label(left, text="임시저장: 0건, 총행: 0")
        self.stash_label.pack(anchor="e", pady=(8,0))

        # right preview panel
        right = tk.Frame(self)
        right.pack(side="right", fill="both", expand=True, padx=10, pady=10)
        self.preview_tree = ttk.Treeview(right, show="headings")
        vsb = tk.Scrollbar(right, orient="vertical", command=self.preview_tree.yview)
        hsb = tk.Scrollbar(right, orient="horizontal", command=self.preview_tree.xview)
        self.preview_tree.configure(yscrollcommand=vsb.set, xscrollcommand=hsb.set)
        self.preview_tree.pack(side="left", fill="both", expand=True)
        vsb.pack(side="right", fill="y")
        hsb.pack(side="bottom", fill="x")

        # start
        self.after(50, self.pick_file)

    # ---------- progress helpers ----------
    def _open_progress(self, title: str) -> None:
        try:
            win = tk.Toplevel(self)
            win.title(title)
            win.geometry("380x110")
            win.transient(self)
            win.grab_set()
            frame = tk.Frame(win)
            frame.pack(fill="both", expand=True, padx=12, pady=12)
            lbl = tk.Label(frame, text="0%")
            lbl.pack(anchor="w", pady=(0, 6))
            p = ttk.Progressbar(frame, orient="horizontal", mode="determinate", length=340, maximum=100)
            p.pack(fill="x")
            self._progress_win = win
            self._progress_bar = p
            self._progress_lbl = lbl
            self._progress_percent = 0
            self._progress_text = "0%"
            self._progress_done = False
            self._progress_error = None
            self.update_idletasks()
        except Exception:
            self._progress_win = None
            self._progress_bar = None
            self._progress_lbl = None
            self._progress_percent = 0
            self._progress_text = "0%"
            self._progress_done = False
            self._progress_error = None

    def _update_progress(self, percent: int, text: str | None = None) -> None:
        self._progress_percent = percent
        if text is not None:
            self._progress_text = text
        # 실제 위젯 갱신은 _progress_poll에서 처리
    def _progress_poll(self):
        # 주기적으로 진행률을 갱신
        try:
            if self._progress_bar is not None:
                self._progress_bar['value'] = max(0, min(100, int(self._progress_percent)))
            if self._progress_lbl is not None:
                self._progress_lbl.configure(text=self._progress_text)
            self.update_idletasks()
        except Exception:
            pass
        if getattr(self, '_progress_done', False):
            self._close_progress()
            if self._progress_error:
                messagebox.showerror("읽기 오류", f"파일 읽기 중 오류 발생: {self._progress_error}")
        else:
            self.after(100, self._progress_poll)

    def _close_progress(self) -> None:
        try:
            if getattr(self, '_progress_win', None) is not None and self._progress_win.winfo_exists():
                self._progress_win.grab_release()
                self._progress_win.destroy()
        except Exception:
            pass
        self._progress_win = None
        self._progress_bar = None
        self._progress_lbl = None

    def _read_csv_with_progress(self, path: str, enc: str, chunksize: int = 100_000) -> pd.DataFrame:
        """Read CSV in chunks and show a determinate progress window based on bytes read. (threaded)"""
        import threading
        total = 0
        try:
            total = os.path.getsize(path)
        except Exception:
            total = 0

        # For very small files, fall back to single shot
        if not total or total < 8 * 1024 * 1024:  # < 8MB
            return pd.read_csv(path, dtype=str, keep_default_na=False, na_filter=False, encoding=enc, engine="python")

        self._open_progress("파일 읽는 중...")
        df_list: list[pd.DataFrame] = []
        self._progress_done = False
        self._progress_error = None

        def worker():
            try:
                with open(path, "rb") as fb:
                    text_stream = io.TextIOWrapper(fb, encoding=enc, newline="")
                    reader = pd.read_csv(
                        text_stream,
                        dtype=str,
                        keep_default_na=False,
                        na_filter=False,
                        engine="python",
                        chunksize=chunksize,
                    )
                    for chunk in reader:
                        df_list.append(chunk)
                        try:
                            bytes_read = fb.tell()
                            percent = int(bytes_read * 100 / total) if total else 0
                            mb_read = bytes_read / (1024 * 1024)
                            mb_total = total / (1024 * 1024)
                            self._update_progress(percent, f"{percent}%  ({mb_read:.1f}MB / {mb_total:.1f}MB)")
                        except Exception:
                            pass
                self._progress_done = True
            except Exception as e:
                self._progress_error = str(e)
                self._progress_done = True

        t = threading.Thread(target=worker, daemon=True)
        t.start()
        self.after(100, self._progress_poll)
        # 메인 루프를 잠시 돌려서 진행바가 갱신되도록 함
        while not getattr(self, '_progress_done', False):
            self.update()
        if self._progress_error:
            raise RuntimeError(self._progress_error)
        if not df_list:
            return pd.DataFrame()
        return pd.concat(df_list, ignore_index=True)

    # ---------- helpers ----------
    def get_selected_column(self) -> Optional[str]:
        try:
            sel = self.column_list.curselection()
            if not sel:
                return None
            return self.column_list.get(sel[0])
        except Exception:
            return None

    def get_filtered_df(self) -> Optional[pd.DataFrame]:
        if self.session.df is None:
            return None
        col = self.get_selected_column()
        if not col:
            return None
        query = self.query_entry.get()
        case = bool(self.case_var.get())
        try:
            if query == "":
                return self.session.df
            mask = self.session.df[col].astype(str).str.contains(query, case=case, na=False, regex=False)
            return self.session.df[mask]
        except Exception:
            return None

    # ---------- actions ----------
    def pick_file(self) -> None:
        # Use last directory if available
        init_dir = self.last_dir if os.path.isdir(self.last_dir) else os.getcwd()
        path = filedialog.askopenfilename(
            parent=self,
            title="CSV 파일을 선택하세요",
            initialdir=init_dir,
            filetypes=[("CSV files", "*.csv"), ("All files", "*.*")]
        )
        self._logger.debug(f"file dialog returned path: {path}")
        if not path:
            self._logger.debug("no file selected; exiting app")
            self.destroy()
            return

        # encoding candidates
        df = None
        tried: list[str] = []
        candidates = [detect_encoding(path)]
        for enc in ("cp949", "euc-kr", "utf-8", "utf-8-sig"):
            if enc not in candidates:
                candidates.append(enc)
        for enc in candidates:
            try:
                tried.append(enc)
                tmp = self._read_csv_with_progress(path, enc)
                if tmp is not None and len(tmp.columns) > 0:
                    df = tmp
                    self.session.encoding = enc
                    break
            except Exception:
                continue
        if df is None:
            messagebox.showerror("읽기 오류", f"파일을 읽을 수 없습니다. 시도한 인코딩: {', '.join(tried)}")
            return

        self.session.src_path = path
        self.session.df = df
        # remember last dir
        try:
            self.last_dir = os.path.dirname(path) or self.last_dir
        except Exception:
            pass

        # populate columns
        self.column_list.delete(0, tk.END)
        for c in list(df.columns):
            self.column_list.insert(tk.END, c)
        if df.columns.size:
            self.column_list.selection_set(0)

        # enable buttons
        for b in (self.preview_btn, self.execute_btn, self.run_btn, self.stash_btn, self.add_file_btn):
            b.configure(state="normal")
        self.export_stash_btn.configure(state=("normal" if self.stash else "disabled"))
        self.cleanse_btn.configure(state=("normal" if self.stash else "disabled"))
        self.title(f"CSV Extractor — {os.path.basename(path)}")
        # ensure single-window: close stray preview windows
        try:
            if self.preview_win is not None and self.preview_win.winfo_exists():
                self.preview_win.destroy()
        except Exception:
            pass
        self.preview_win = None
        self.show_in_right_preview(df.head(20))

    def show_in_right_preview(self, df: pd.DataFrame) -> None:
        # clear
        for col_id in self.preview_tree.get_children():
            self.preview_tree.delete(col_id)
        self.preview_tree["columns"] = list(df.columns)
        for c in df.columns:
            self.preview_tree.heading(c, text=str(c))
            try:
                maxlen = max([len(str(x)) for x in df[c].astype(str).tolist()] + [len(str(c))])
            except Exception:
                maxlen = len(str(c))
            self.preview_tree.column(c, width=min(max(80, maxlen * 7), 500), anchor="w")
        for _, row in df.iterrows():
            self.preview_tree.insert("", "end", values=[str(row[c]) for c in df.columns])

    def add_file(self) -> None:
        # Allow user to open another file and load it as the current session (keeps stash intact).
        init_dir = self.last_dir if os.path.isdir(self.last_dir) else os.getcwd()
        path = filedialog.askopenfilename(
            parent=self,
            title="추가할 CSV 파일을 선택하세요",
            initialdir=init_dir,
            filetypes=[("CSV files", "*.csv"), ("All files", "*.*")],
        )
        if not path:
            return

        # Try read similar to pick_file with encoding detection and fallbacks
        df = None
        tried: list[str] = []
        candidates = [detect_encoding(path)]
        for enc in ("cp949", "euc-kr", "utf-8", "utf-8-sig"):
            if enc not in candidates:
                candidates.append(enc)
        chosen_enc = None
        for enc in candidates:
            try:
                tried.append(enc)
                tmp = self._read_csv_with_progress(path, enc)
                if tmp is not None and len(tmp.columns) > 0:
                    df = tmp
                    chosen_enc = enc
                    break
            except Exception:
                continue
        if df is None:
            messagebox.showerror("읽기 오류", f"파일을 읽을 수 없습니다. 시도한 인코딩: {', '.join(tried)}")
            return

        # --- Header compatibility check with stash ---
        if self.stash:
            base_cols = list(self.stash[0].columns)
            # Ensure all stash items share the same header
            for sdf in self.stash[1:]:
                if list(sdf.columns) != base_cols:
                    messagebox.showerror(
                        "스택 헤더 불일치",
                        "임시저장(스택)된 결과들의 헤더가 서로 다릅니다.\n스택을 비운 뒤 다시 시도해 주세요.",
                    )
                    return
            new_cols = list(df.columns)
            if new_cols != base_cols:
                messagebox.showerror(
                    "헤더 불일치",
                    "새 파일의 헤더가 스택 헤더와 다릅니다.\n\n"
                    f"스택 헤더: {', '.join(map(str, base_cols))}\n"
                    f"새 파일: {', '.join(map(str, new_cols))}\n\n"
                    "파일 변경을 취소합니다.",
                )
                return

        # Set session
        self.session.src_path = path
        self.session.encoding = chosen_enc or candidates[0]
        self.session.df = df
        try:
            self.last_dir = os.path.dirname(path) or self.last_dir
        except Exception:
            pass

        # Update UI
        self.column_list.delete(0, tk.END)
        for c in list(df.columns):
            self.column_list.insert(tk.END, c)
        if df.columns.size:
            self.column_list.selection_set(0)
        for b in (self.preview_btn, self.execute_btn, self.run_btn, self.stash_btn, self.add_file_btn):
            b.configure(state="normal")
        self.export_stash_btn.configure(state=("normal" if self.stash else "disabled"))
        self.cleanse_btn.configure(state=("normal" if self.stash else "disabled"))
        self.title(f"CSV Extractor — {os.path.basename(path)}")

        # Close any external preview window to avoid multiple windows lingering
        try:
            if self.preview_win is not None and self.preview_win.winfo_exists():
                self.preview_win.destroy()
        except Exception:
            pass
        self.preview_win = None
        self.show_in_right_preview(df.head(20))

        # Confirmation alert and log
        try:
            rows, cols = len(df), len(df.columns)
            self._logger.info(
                f"file changed: {path} (rows={rows}, cols={cols}, enc={self.session.encoding})"
            )
            messagebox.showinfo("파일 로드 완료", f"{os.path.basename(path)}\n행: {rows}, 컬럼: {cols}")
        except Exception:
            pass

    def execute_selection(self) -> None:
        df = self.get_filtered_df()
        if df is None:
            messagebox.showwarning("실행 실패", "유효한 선택/검색 결과가 없습니다.")
            return
        self.current_result = df.copy()
        n = len(self.current_result)
        messagebox.showinfo("실행 완료", f"선택 결과 {n}행이 준비되었습니다.")
        self.run_btn.configure(state="normal")
        self.stash_btn.configure(state="normal")

    def preview(self) -> None:
        df = self.get_filtered_df()
        if df is None:
            messagebox.showwarning("미리보기 실패", "유효한 추출 결과가 없습니다.")
            return
        total_matches = len(df)
        total_all = len(self.session.df) if self.session.df is not None else 0
        # ensure only one preview window exists at a time
        try:
            if self.preview_win is not None and self.preview_win.winfo_exists():
                self.preview_win.destroy()
        except Exception:
            pass
        win = tk.Toplevel(self)
        self.preview_win = win
        win.title(f"미리보기 (상위 20행) — 일치 {total_matches}행")
        win.geometry("900x400")
        frame = tk.Frame(win)
        frame.pack(fill="both", expand=True)
        stats = tk.Label(win, text=f"일치: {total_matches}행 / 전체: {total_all}행")
        stats.pack(anchor="w", padx=8, pady=(6, 0))
        cols = list(df.columns)
        tree = ttk.Treeview(frame, columns=cols, show="headings")
        vsb = tk.Scrollbar(frame, orient="vertical", command=tree.yview)
        hsb = tk.Scrollbar(frame, orient="horizontal", command=tree.xview)
        tree.configure(yscrollcommand=vsb.set, xscrollcommand=hsb.set)
        vsb.pack(side="right", fill="y")
        hsb.pack(side="bottom", fill="x")
        tree.pack(side="left", fill="both", expand=True)
        for c in cols:
            tree.heading(c, text=str(c))
            try:
                maxlen = max([len(str(x)) for x in df[c].astype(str).tolist()] + [len(str(c))])
            except Exception:
                maxlen = len(str(c))
            tree.column(c, width=min(max(80, maxlen * 7), 500), anchor="w")
        for _i, row in df.head(20).iterrows():
            tree.insert("", "end", values=[str(row[c]) for c in cols])

    def save_current_csv(self, path: Optional[str] = None) -> None:
        if self.current_result is None:
            messagebox.showwarning("저장 실패", "실행으로 준비된 결과가 없습니다.")
            return
        if not path:
            src = self.session.src_path or "result"
            base, _ = os.path.splitext(src)
            default = f"{base}_current.csv"
            path = filedialog.asksaveasfilename(parent=self, defaultextension=".csv", initialfile=default, filetypes=[("CSV files","*.csv")])
            if not path:
                return
        try:
            self.current_result.to_csv(path, index=False, encoding="utf-8-sig")
        except Exception as e:
            messagebox.showerror("저장 오류", f"저장 실패: {e}")
            return
        messagebox.showinfo("완료", f"저장됨: {path}")

    def save_current_excel(self, path: Optional[str] = None) -> None:
        if self.current_result is None:
            messagebox.showwarning("저장 실패", "실행으로 준비된 결과가 없습니다.")
            return
        try:
            import openpyxl
        except Exception:
            messagebox.showerror("엑셀 저장 실패", "openpyxl가 설치되어 있지 않습니다. 'pip install openpyxl'을 실행해 주세요.")
            return
        if not path:
            src = self.session.src_path or "result"
            base, _ = os.path.splitext(src)
            default = f"{base}_current.xlsx"
            path = filedialog.asksaveasfilename(parent=self, defaultextension=".xlsx", initialfile=default, filetypes=[("Excel files","*.xlsx")])
            if not path:
                return
        try:
            self.current_result.to_excel(path, index=False, engine='openpyxl')
        except Exception as e:
            messagebox.showerror("저장 오류", f"엑셀 저장 실패: {e}")
            return
        messagebox.showinfo("완료", f"엑셀로 저장됨: {path}")

    def stack_current(self) -> None:
        if self.current_result is None:
            messagebox.showwarning("스택 실패", "실행으로 준비된 결과가 없습니다.")
            return
        self.stash.append(self.current_result.copy())
        total_rows = sum(len(x) for x in self.stash)
        self.stash_label.configure(text=f"임시저장: {len(self.stash)}건, 총행: {total_rows}")
        messagebox.showinfo("스택 완료", f"스택에 추가됨: 현재 스택 {len(self.stash)}건, 총행 {total_rows}")
        self.export_stash_btn.configure(state="normal")

    def stash_current(self) -> None:
        df = self.get_filtered_df()
        if df is None:
            messagebox.showwarning("임시저장 실패", "유효한 추출 결과가 없습니다.")
            return
        self.stash.append(df.copy())
        total_rows = sum(len(x) for x in self.stash)
        self.stash_label.configure(text=f"임시저장: {len(self.stash)}건, 총행: {total_rows}")
        self._logger.info(f"stashed current result: items={len(self.stash)}, total_rows={total_rows}")
        self.export_stash_btn.configure(state="normal")

    def export_stash(self) -> None:
        if not self.stash:
            messagebox.showwarning("내보내기 실패", "임시저장된 결과가 없습니다.")
            return
        out_path = filedialog.asksaveasfilename(parent=self, defaultextension=".csv", filetypes=[("CSV files","*.csv")], title="누적 결과 저장 경로 선택")
        if not out_path:
            return
        try:
            combined = pd.concat(self.stash, ignore_index=True)
            combined.to_csv(out_path, index=False, encoding="utf-8-sig")
        except Exception as e:
            messagebox.showerror("저장 오류", f"누적 결과 저장에 실패했습니다:\n{e}")
            return
        messagebox.showinfo("완료", f"누적 결과 저장됨:\n{out_path}")
        self.stash.clear()
        self.stash_label.configure(text="임시저장: 0건, 총행: 0")
        self.export_stash_btn.configure(state="disabled")
        self.cleanse_btn.configure(state="disabled")

    def cleanse_stash_pk(self) -> None:
        if not self.stash:
            messagebox.showwarning("클렌징", "스택이 비어 있습니다.")
            return
        try:
            combined = pd.concat(self.stash, ignore_index=True)
        except Exception as e:
            messagebox.showerror("클렌징 실패", f"스택 병합 오류: {e}")
            return

        cleanser = PkCleanser()
        try:
            cleaned, conflicts_df, conflicts_rows, conflicts_keys = cleanser.cleanse_df(
                combined,
                key_cols=("고유번호", "기준연도", "기준월"),
                snapshot_col="데이터기준일자",
            )
        except Exception as e:
            messagebox.showerror("클렌징 실패", f"오류: {e}")
            return

        # Replace stash with single cleaned df
        self.stash = [cleaned]
        before_rows = len(combined)
        total_rows = len(cleaned)
        reduced = max(0, before_rows - total_rows)
        self.stash_label.configure(text=f"임시저장: {len(self.stash)}건, 총행: {total_rows}")
        self.export_stash_btn.configure(state="normal")
        self.cleanse_btn.configure(state="normal")

        # Offer to save conflicts if any
        if conflicts_rows > 0:
            save = messagebox.askyesno(
                "클렌징 완료",
                (
                    f"클렌징 완료\n"
                    f"총행: {before_rows} → {total_rows} (−{reduced})\n"
                    f"충돌행 {conflicts_rows}행, 충돌키 {conflicts_keys}개 발견.\n"
                    "충돌 리포트를 저장하시겠습니까?"
                ),
            )
            if save:
                out_path = filedialog.asksaveasfilename(
                    parent=self,
                    defaultextension=".csv",
                    filetypes=[("CSV files", "*.csv")],
                    title="충돌 리포트 저장 경로",
                )
                if out_path:
                    try:
                        conflicts_df.to_csv(out_path, index=False, encoding="utf-8-sig")
                    except Exception as e:
                        messagebox.showerror("저장 오류", f"충돌 리포트 저장 실패:\n{e}")
                        return
                    messagebox.showinfo("완료", f"충돌 리포트 저장됨:\n{out_path}")
            else:
                messagebox.showinfo(
                    "클렌징 완료",
                    (
                        f"클렌징 완료\n"
                        f"총행: {before_rows} → {total_rows} (−{reduced})\n"
                        f"충돌행 {conflicts_rows}행, 충돌키 {conflicts_keys}개"
                    ),
                )
        else:
            messagebox.showinfo(
                "클렌징 완료",
                f"클렌징 완료\n총행: {before_rows} → {total_rows} (−{reduced})\n충돌 없음",
            )

    def save_current_choose(self) -> None:
        if self.current_result is None:
            messagebox.showwarning("저장 실패", "실행으로 준비된 결과가 없습니다.")
            return
        choice = messagebox.askquestion("포맷 선택", "CSV로 저장하려면 예, Excel(xlsx)로 저장하려면 아니오를 누르세요.\n예=CSV / 아니오=Excel")
        if choice == 'yes':
            self.save_current_csv()
        else:
            self.save_current_excel()

    def export_stash_choose(self) -> None:
        if not self.stash:
            messagebox.showwarning("내보내기 실패", "임시저장된 결과가 없습니다.")
            return
        choice = messagebox.askquestion("포맷 선택", "CSV로 내보내려면 예, Excel(xlsx)로 내보내려면 아니오를 누르세요.\n예=CSV / 아니오=Excel")
        if choice == 'yes':
            out_path = filedialog.asksaveasfilename(parent=self, defaultextension=".csv", filetypes=[("CSV files","*.csv")], title="누적 결과 저장 경로 선택")
            if not out_path:
                return
            try:
                combined = pd.concat(self.stash, ignore_index=True)
                combined.to_csv(out_path, index=False, encoding="utf-8-sig")
            except Exception as e:
                messagebox.showerror("저장 오류", f"누적 결과 저장에 실패했습니다:\n{e}")
                return
            messagebox.showinfo("완료", f"누적 결과 저장됨:\n{out_path}")
        else:
            try:
                import openpyxl
            except Exception:
                messagebox.showerror("엑셀 내보내기 실패", "openpyxl가 설치되어 있지 않습니다. 'pip install openpyxl'을 실행해 주세요.")
                return
            out_path = filedialog.asksaveasfilename(parent=self, defaultextension=".xlsx", filetypes=[("Excel files","*.xlsx")], title="누적 결과 저장 경로 선택")
            if not out_path:
                return
            try:
                combined = pd.concat(self.stash, ignore_index=True)
                combined.to_excel(out_path, index=False, engine='openpyxl')
            except Exception as e:
                messagebox.showerror("저장 오류", f"엑셀 저장 실패:\n{e}")
                return
            messagebox.showinfo("완료", f"엑셀로 저장됨:\n{out_path}")
        self.stash.clear()
        self.stash_label.configure(text="임시저장: 0건, 총행: 0")
        self.export_stash_btn.configure(state="disabled")

    def save_as_excel(self) -> None:
        try:
            import openpyxl
        except Exception:
            messagebox.showerror("엑셀 저장 실패", "openpyxl가 설치되어 있지 않습니다. 'pip install openpyxl'을 실행해 주세요.")
            return
        df = self.get_filtered_df()
        if df is None:
            messagebox.showwarning("엑셀 저장 실패", "유효한 추출 결과가 없습니다.")
            return
        src = self.session.src_path or "result.csv"
        base, _ = os.path.splitext(src)
        out_path = f"{base}_extracted.xlsx"
        if os.path.exists(out_path):
            overwrite = messagebox.askyesno("파일 존재", f"'{out_path}' 파일이 이미 존재합니다. 덮어쓰시겠습니까?")
            if not overwrite:
                i = 1
                while True:
                    candidate = f"{base}_extracted_{i}.xlsx"
                    if not os.path.exists(candidate):
                        out_path = candidate
                        break
                    i += 1
        try:
            df.to_excel(out_path, index=False, engine='openpyxl')
        except Exception as e:
            messagebox.showerror("엑셀 저장 실패", f"저장 중 오류: {e}")
            return
        messagebox.showinfo("완료", f"엑셀로 저장됨:\n{out_path}")


def main() -> None:
    try:
        app = App()
        app.mainloop()
    except tk.TclError:
        print("GUI를 사용할 수 없어 CLI로 동작합니다.", file=sys.stderr)
        path = input("CSV 경로: ").strip('"')
        enc = detect_encoding(path)
        df = pd.read_csv(path, dtype=str, keep_default_na=False, na_filter=False, encoding=enc, engine="python")
        print("컬럼 목록:", ", ".join(df.columns))
        col = input("선택할 컬럼명: ").strip()
        query = input("포함 검색어(빈칸=전체): ")
        case = input("대소문자 구분? (y/N): ").lower().startswith("y")
        mask = df[col].astype(str).str.contains(query, case=case, na=False, regex=False) if query else slice(None)
        out_df = df[mask]
        base, _ = os.path.splitext(path)
        out_path = f"{base}_extracted.csv"
        out_df.to_csv(out_path, index=False, encoding="utf-8-sig")
        print(f"저장 완료: {out_path}")


if __name__ == "__main__":
    main()
