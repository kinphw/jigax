#!/usr/bin/env python3
# csv_extractor.py (reconstructed clean version)
import os
import sys
import tkinter as tk
from tkinter import filedialog, messagebox, ttk
from dataclasses import dataclass
from typing import Optional
import logging
from pathlib import Path

import pandas as pd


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
    def __init__(self):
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
        # session
        self.session = Session()
        self.current_result: Optional[pd.DataFrame] = None
        self.stash: list[pd.DataFrame] = []

        # UI: left controls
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

        # bottom buttons area (three rows)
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

        self.stash_label = tk.Label(left, text="임시저장: 0건, 총행: 0")
        self.stash_label.pack(anchor="e", pady=(8,0))

        # right preview area
        right = tk.Frame(self)
        right.pack(side="right", fill="both", expand=True, padx=10, pady=10)
        self.preview_tree = ttk.Treeview(right, show="headings")
        vsb = tk.Scrollbar(right, orient="vertical", command=self.preview_tree.yview)
        hsb = tk.Scrollbar(right, orient="horizontal", command=self.preview_tree.xview)
        self.preview_tree.configure(yscrollcommand=vsb.set, xscrollcommand=hsb.set)
        self.preview_tree.pack(side="left", fill="both", expand=True)
        vsb.pack(side="right", fill="y")
        hsb.pack(side="bottom", fill="x")

        # start: ask file
        self.after(50, self.pick_file)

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
    def pick_file(self):
        path = filedialog.askopenfilename(
            parent=self,
            title="CSV 파일을 선택하세요",
            initialdir=os.getcwd(),
            filetypes=[("CSV files", "*.csv"), ("All files", "*.*")]
        )
        self._logger.debug(f"file dialog returned path: {path}")
        if not path:
            self._logger.debug("no file selected; exiting app")
            self.destroy()
            return

        # encoding candidates
        df = None
        tried = []
        candidates = [detect_encoding(path)]
        for enc in ("cp949", "euc-kr", "utf-8", "utf-8-sig"):
            if enc not in candidates:
                candidates.append(enc)
        for enc in candidates:
            try:
                tried.append(enc)
                tmp = pd.read_csv(path, dtype=str, keep_default_na=False, na_filter=False, encoding=enc, engine="python")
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
        self.title(f"CSV Extractor — {os.path.basename(path)}")

        # show initial preview of top 20 rows (unfiltered)
        self.show_in_right_preview(df.head(20))

    def show_in_right_preview(self, df: pd.DataFrame):
        # clear
        for col in self.preview_tree.get_children():
            self.preview_tree.delete(col)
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

    def add_file(self):
        path = filedialog.askopenfilename(parent=self, title="추가할 CSV 파일을 선택하세요", initialdir=os.getcwd(), filetypes=[("CSV files", "*.csv"), ("All files", "*.*")])
        if not path:
            return
        # try read like pick_file
        df = None
        tried = []
        candidates = [detect_encoding(path)]
        for enc in ("cp949", "euc-kr", "utf-8", "utf-8-sig"):
            if enc not in candidates:
                candidates.append(enc)
        for enc in candidates:
            try:
                tried.append(enc)
                tmp = pd.read_csv(path, dtype=str, keep_default_na=False, na_filter=False, encoding=enc, engine="python")
                if tmp is not None and len(tmp.columns) > 0:
                    df = tmp
                    break
            except Exception:
                continue
        if df is None:
            messagebox.showerror("읽기 오류", f"파일을 읽을 수 없습니다. 시도한 인코딩: {', '.join(tried)}")
            return

        # set session
        self.session.src_path = path
        self.session.encoding = enc
        self.session.df = df
        # update UI
        self.column_list.delete(0, tk.END)
        for c in list(df.columns):
            self.column_list.insert(tk.END, c)
        if df.columns.size:
            self.column_list.selection_set(0)
        for b in (self.preview_btn, self.execute_btn, self.run_btn, self.stash_btn, self.add_file_btn):
            b.configure(state="normal")
        self.export_stash_btn.configure(state=("normal" if self.stash else "disabled"))
        self.title(f"CSV Extractor — {os.path.basename(path)}")
        self.show_in_right_preview(df.head(20))

    def execute_selection(self):
        df = self.get_filtered_df()
        if df is None:
            messagebox.showwarning("실행 실패", "유효한 선택/검색 결과가 없습니다.")
            return
        self.current_result = df.copy()
        n = len(self.current_result)
        messagebox.showinfo("실행 완료", f"선택 결과 {n}행이 준비되었습니다.")
        self.run_btn.configure(state="normal")
        self.stash_btn.configure(state="normal")

    def preview(self):
        df = self.get_filtered_df()
        if df is None:
            messagebox.showwarning("미리보기 실패", "유효한 추출 결과가 없습니다.")
            return
        total_matches = len(df)
        total_all = len(self.session.df) if self.session.df is not None else 0
        win = tk.Toplevel(self)
        win.title(f"미리보기 (상위 20행) — 일치 {total_matches}행")
        win.geometry("900x400")
        frame = tk.Frame(win); frame.pack(fill="both", expand=True)
        stats = tk.Label(win, text=f"일치: {total_matches}행 / 전체: {total_all}행"); stats.pack(anchor="w", padx=8, pady=(6, 0))
        cols = list(df.columns)
        tree = ttk.Treeview(frame, columns=cols, show="headings")
        vsb = tk.Scrollbar(frame, orient="vertical", command=tree.yview)
        hsb = tk.Scrollbar(frame, orient="horizontal", command=tree.xview)
        tree.configure(yscrollcommand=vsb.set, xscrollcommand=hsb.set)
        vsb.pack(side="right", fill="y"); hsb.pack(side="bottom", fill="x"); tree.pack(side="left", fill="both", expand=True)
        for c in cols:
            tree.heading(c, text=str(c))
            try:
                maxlen = max([len(str(x)) for x in df[c].astype(str).tolist()] + [len(str(c))])
            except Exception:
                maxlen = len(str(c))
            tree.column(c, width=min(max(80, maxlen * 7), 500), anchor="w")
        for _i, row in df.head(20).iterrows():
            tree.insert("", "end", values=[str(row[c]) for c in cols])

    def save_current_csv(self, path: Optional[str] = None):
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

    def save_current_excel(self, path: Optional[str] = None):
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

    def stack_current(self):
        if self.current_result is None:
            messagebox.showwarning("스택 실패", "실행으로 준비된 결과가 없습니다.")
            return
        self.stash.append(self.current_result.copy())
        total_rows = sum(len(x) for x in self.stash)
        self.stash_label.configure(text=f"임시저장: {len(self.stash)}건, 총행: {total_rows}")
        messagebox.showinfo("스택 완료", f"스택에 추가됨: 현재 스택 {len(self.stash)}건, 총행 {total_rows}")
        self.export_stash_btn.configure(state="normal")

    def stash_current(self):
        df = self.get_filtered_df()
        if df is None:
            messagebox.showwarning("임시저장 실패", "유효한 추출 결과가 없습니다.")
            return
        self.stash.append(df.copy())
        total_rows = sum(len(x) for x in self.stash)
        self.stash_label.configure(text=f"임시저장: {len(self.stash)}건, 총행: {total_rows}")
        self._logger.info(f"stashed current result: items={len(self.stash)}, total_rows={total_rows}")
        self.export_stash_btn.configure(state="normal")

    def export_stash(self):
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

    def save_current_choose(self):
        if self.current_result is None:
            messagebox.showwarning("저장 실패", "실행으로 준비된 결과가 없습니다.")
            return
        choice = messagebox.askquestion("포맷 선택", "CSV로 저장하려면 예, Excel(xlsx)로 저장하려면 아니오를 누르세요.\n예=CSV / 아니오=Excel")
        if choice == 'yes':
            self.save_current_csv()
        else:
            self.save_current_excel()

    def export_stash_choose(self):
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

    def save_as_excel(self):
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


def main():
    try:
        app = App()
        app.mainloop()
    except tk.TclError:
        # CLI fallback for non-GUI env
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

    def add_file(self):
        """Allow user to open another file and load it as the current session (keeps stash intact)."""
        self._logger.debug("add_file: opening dialog to add another CSV")
        path = filedialog.askopenfilename(parent=self, title="추가할 CSV 파일을 선택하세요", initialdir=os.getcwd(), filetypes=[("CSV files", "*.csv"), ("All files", "*.*")])
        if not path:
            return
        # read with same encoding fallback logic
        df = None
        tried = []
        candidates = [detect_encoding(path)]
        for enc in ("cp949", "euc-kr", "utf-8", "utf-8-sig"):
            if enc not in candidates:
                candidates.append(enc)
        for enc in candidates:
            try:
                tried.append(enc)
                tmp = pd.read_csv(path, dtype=str, keep_default_na=False, na_filter=False, encoding=enc, engine="python")
                if tmp is not None and len(tmp.columns) > 0:
                    df = tmp
                    break
            except Exception:
                continue

        if df is None:
            messagebox.showerror("읽기 오류", f"파일을 읽을 수 없습니다. 시도한 인코딩: {', '.join(tried)}")
            return

        # set session to new file (user works on this file next)
        self.session.src_path = path
        self.session.encoding = enc
        self.session.df = df
        # update UI column list
        self.column_list.delete(0, tk.END)
        for c in list(df.columns):
            self.column_list.insert(tk.END, c)
        self.column_list.selection_set(0)
        self.preview_btn.configure(state="normal")
        self.run_btn.configure(state="normal")
        self.excel_btn.configure(state="normal")
        self.add_file_btn.configure(state="normal")
        self.stash_btn.configure(state="normal")
        self.export_stash_btn.configure(state=("normal" if len(self.stash) > 0 else "disabled"))
        self.execute_btn.configure(state="normal")
        self.title(f"CSV Extractor — {os.path.basename(path)}")

    def execute_selection(self):
        """Execute the current selection and buffer the resulting DataFrame in memory."""
        df = self.get_filtered_df()
        if df is None:
            messagebox.showwarning("실행 실패", "유효한 선택/검색 결과가 없습니다.")
            return
        self.current_result = df.copy()
        n = len(self.current_result)
        messagebox.showinfo("실행 완료", f"선택 결과 {n}행이 준비되었습니다.")
        # enable save/stack buttons
        self.run_btn.configure(state="normal")
        self.excel_btn.configure(state="normal")
        self.stash_btn.configure(state="normal")

    def save_current_csv(self, path=None):
        """Save the buffered current_result to CSV. If path omitted, ask user."""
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

    def save_current_excel(self, path=None):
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

    def stack_current(self):
        if self.current_result is None:
            messagebox.showwarning("스택 실패", "실행으로 준비된 결과가 없습니다.")
            return
        self.stash.append(self.current_result.copy())
        total_rows = sum(len(x) for x in self.stash)
        self.stash_label.configure(text=f"임시저장: {len(self.stash)}건, 총행: {total_rows}")
        messagebox.showinfo("스택 완료", f"스택에 추가됨: 현재 스택 {len(self.stash)}건, 총행 {total_rows}")
        self.export_stash_btn.configure(state="normal")

    def stash_current(self):
        """Push the current filtered result onto the stash (stack)."""
        df = self.get_filtered_df()
        if df is None:
            messagebox.showwarning("임시저장 실패", "유효한 추출 결과가 없습니다.")
            return
        # store a copy to avoid mutation
        self.stash.append(df.copy())
        total_rows = sum(len(x) for x in self.stash)
        self.stash_label.configure(text=f"임시저장: {len(self.stash)}건, 총행: {total_rows}")
        self._logger.info(f"stashed current result: items={len(self.stash)}, total_rows={total_rows}")
        self.export_stash_btn.configure(state="normal")

    def export_stash(self):
        """Export concatenated stash to a CSV file chosen by the user."""
        if not self.stash:
            messagebox.showwarning("내보내기 실패", "임시저장된 결과가 없습니다.")
            return
        # ask where to save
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
        # clear stash after successful export
        self.stash.clear()
        self.stash_label.configure(text="임시저장: 0건, 총행: 0")
        self.export_stash_btn.configure(state="disabled")

    def save_current_choose(self):
        """Ask user whether to save current result as CSV or Excel, then call the appropriate saver."""
        if self.current_result is None:
            messagebox.showwarning("저장 실패", "실행으로 준비된 결과가 없습니다.")
            return
        choice = messagebox.askquestion("포맷 선택", "CSV로 저장하려면 예, Excel(xlsx)로 저장하려면 아니오를 누르세요.\n예=CSV / 아니오=Excel")
        if choice == 'yes':
            self.save_current_csv()
        else:
            self.save_current_excel()

    def export_stash_choose(self):
        """Ask user whether to export stash as CSV or Excel, then call exporter."""
        if not self.stash:
            messagebox.showwarning("내보내기 실패", "임시저장된 결과가 없습니다.")
            return
        choice = messagebox.askquestion("포맷 선택", "CSV로 내보내려면 예, Excel(xlsx)로 내보내려면 아니오를 누르세요.\n예=CSV / 아니오=Excel")
        if choice == 'yes':
            # reuse existing CSV exporter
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
        # clear stash after successful export
        self.stash.clear()
        self.stash_label.configure(text="임시저장: 0건, 총행: 0")
        self.export_stash_btn.configure(state="disabled")

    def preview(self):
        col = self.get_selected_column()
        if not col:
            messagebox.showwarning("선택 필요", "컬럼을 하나 선택하세요.")
            return
        query = self.query_entry.get()
        case = bool(self.case_var.get())
        try:
            mask = self.session.df[col].str.contains(query, case=case, na=False, regex=False)
            head = self.session.df[mask].head(20)
            total_matches = int(mask.sum())
            total_all = len(self.session.df)
        except Exception as e:
            messagebox.showerror("필터 오류", f"필터링 중 오류: {e}")
            return

        # Table preview using Treeview for better readability
        win = tk.Toplevel(self)
        win.title(f"미리보기 (상위 20행) — 일치 {total_matches}행")
        win.geometry("900x400")

        frame = tk.Frame(win)
        frame.pack(fill="both", expand=True)

        # Small stats label
        stats = tk.Label(win, text=f"일치: {total_matches}행 / 전체: {total_all}행")
        stats.pack(anchor="w", padx=8, pady=(6, 0))

        cols = list(head.columns)
        tree = ttk.Treeview(frame, columns=cols, show="headings")

        # Scrollbars
        vsb = tk.Scrollbar(frame, orient="vertical", command=tree.yview)
        hsb = tk.Scrollbar(frame, orient="horizontal", command=tree.xview)
        tree.configure(yscrollcommand=vsb.set, xscrollcommand=hsb.set)

        vsb.pack(side="right", fill="y")
        hsb.pack(side="bottom", fill="x")
        tree.pack(side="left", fill="both", expand=True)

        # Headings and column widths
        for c in cols:
            tree.heading(c, text=str(c))
            # estimate width from content and header
            try:
                maxlen = max([len(str(x)) for x in head[c].astype(str).tolist()] + [len(str(c))])
            except Exception:
                maxlen = len(str(c))
            tree.column(c, width=min(max(80, maxlen * 7), 500), anchor="w")

        # Insert rows
        for _idx, row in head.iterrows():
            vals = [str(row[c]) for c in cols]
            tree.insert("", "end", values=vals)

    def extract_and_save(self):
        col = self.get_selected_column()
        if not col:
            messagebox.showwarning("선택 필요", "컬럼을 하나 선택하세요.")
            return
        query = self.query_entry.get()
        if query == "":
            if not messagebox.askyesno("확인", "검색어가 비어 있습니다. 전체 행을 저장할까요?"):
                return

        case = bool(self.case_var.get())
        try:
            mask = self.session.df[col].str.contains(query, case=case, na=False, regex=False)
            out_df = self.session.df[mask] if query != "" else self.session.df
        except Exception as e:
            messagebox.showerror("필터 오류", f"필터링 중 오류: {e}")
            return

        src = self.session.src_path
        base, ext = os.path.splitext(src)
        out_path = f"{base}_extracted.csv"  # Step 5: auto name

        # If file exists, ask user whether to overwrite; otherwise find a new name
        if os.path.exists(out_path):
            overwrite = messagebox.askyesno(
                "파일 존재",
                f"'{out_path}' 파일이 이미 존재합니다.\n덮어쓰시겠습니까?\n아니오를 선택하면 새 이름으로 저장합니다."
            )
            if not overwrite:
                i = 1
                while True:
                    candidate = f"{base}_extracted_{i}.csv"
                    if not os.path.exists(candidate):
                        out_path = candidate
                        break
                    i += 1

        try:
            # 저장 시에도 최대한 안전하게: utf-8-sig는 엑셀 호환이 좋음
            out_df.to_csv(out_path, index=False, encoding="utf-8-sig")
        except Exception as e:
            messagebox.showerror("저장 오류", f"저장에 실패했습니다:\n{e}")
            return

        messagebox.showinfo("완료", f"추출 결과 저장됨:\n{out_path}")

    def save_as_excel(self):
        # Export same selection as Excel (.xlsx)
        try:
            import openpyxl  # ensure engine available
        except Exception:
            messagebox.showerror("엑셀 저장 실패", "openpyxl가 설치되어 있지 않습니다. 'pip install openpyxl'을 실행해 주세요.")
            return

        col = self.get_selected_column()
        if not col:
            messagebox.showwarning("선택 필요", "컬럼을 하나 선택하세요.")
            return
        query = self.query_entry.get()
        case = bool(self.case_var.get())
        try:
            mask = self.session.df[col].str.contains(query, case=case, na=False, regex=False)
            out_df = self.session.df[mask] if query != "" else self.session.df
        except Exception as e:
            messagebox.showerror("필터 오류", f"필터링 중 오류: {e}")
            return

        src = self.session.src_path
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
            out_df.to_excel(out_path, index=False, engine='openpyxl')
        except Exception as e:
            messagebox.showerror("엑셀 저장 실패", f"저장 중 오류: {e}")
            return

        messagebox.showinfo("완료", f"엑셀로 저장됨:\n{out_path}")


def main():
    try:
        app = App()
        app.mainloop()
    except tk.TclError:
        # GUI 불가 환경에서 간단한 CLI 폴백
        print("GUI를 사용할 수 없어 CLI로 동작합니다.", file=sys.stderr)
        path = input("CSV 경로: ").strip('"')
        enc = detect_encoding(path)
        df = pd.read_csv(path, dtype=str, keep_default_na=False, na_filter=False, encoding=enc, engine="python")
        print("컬럼 목록:", ", ".join(df.columns))
        col = input("선택할 컬럼명: ").strip()
        query = input("포함 검색어(빈칸=전체): ")
        case = input("대소문자 구분? (y/N): ").lower().startswith("y")
        mask = df[col].str.contains(query, case=case, na=False, regex=False) if query else slice(None)
        out_df = df[mask]
        base, _ = os.path.splitext(path)
        out_path = f"{base}_extracted.csv"
        out_df.to_csv(out_path, index=False, encoding="utf-8-sig")
        print(f"저장 완료: {out_path}")


if __name__ == "__main__":
    main()
