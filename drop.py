#!/usr/bin/env python3
import os
import sys
from typing import Optional, Tuple, List
import pandas as pd

def detect_encoding(path: str, sample_size: int = 65536) -> str:
    """간단 인코딩 추정 + 폴백."""
    try:
        import chardet
        with open(path, "rb") as f:
            raw = f.read(sample_size)
        enc = chardet.detect(raw).get("encoding") or "utf-8-sig"
        return enc.replace("ascii", "utf-8")
    except Exception:
        return "utf-8-sig"

def read_csv_best_effort(path: str) -> Tuple[pd.DataFrame, str]:
    """여러 인코딩을 시도하여 CSV 로드."""
    tried: List[str] = []
    candidates = [detect_encoding(path)]
    for enc in ("cp949", "euc-kr", "utf-8", "utf-8-sig"):
        if enc not in candidates:
            candidates.append(enc)
    last_err: Optional[Exception] = None
    for enc in candidates:
        try:
            tried.append(enc)
            df = pd.read_csv(path, dtype=str, keep_default_na=False, na_filter=False, encoding=enc, engine="python")
            return df, enc
        except Exception as e:
            last_err = e
            continue
    raise RuntimeError(f"CSV 읽기 실패 (시도: {', '.join(tried)}): {last_err}")

def cleanse_pk(
    input_path: str,
    output_path: Optional[str] = None,
    conflict_report_path: Optional[str] = None,
    key_cols: Tuple[str, str, str] = ("고유번호", "기준연도", "기준월"),
    snapshot_col: str = "데이터기준일자",
) -> Tuple[int, int, int, int]:
    """
    스택에서 추출한 CSV를 읽어 PK(고유번호, 기준연도, 기준월) 기준으로 단일화.
    - 데이터기준일자 컬럼을 제거하고 drop_duplicates()로 스냅샷만 다른 중복을 제거.
    - 동일 PK에서 다른 값(스냅샷 제외)이 존재하는 경우 '미해결 충돌'로 리포트.

    반환: (입력행수, 클렌징후행수, 충돌행수(행), 충돌키수)
    """
    id_col, year_col, month_col = key_cols

    # 로드
    df, enc = read_csv_best_effort(input_path)

    # 필수 컬럼 확인
    missing = [c for c in [id_col, year_col, month_col] if c not in df.columns]
    if missing:
        raise ValueError(f"필수 컬럼 누락: {missing}")

    # DataFrame-based cleanse with month normalization
    cleanser = PkCleanser()
    cleaned, conflicts_df, _conflicts_rows, conflicts_keys = cleanser.cleanse_df(
        df,
        key_cols=(id_col, year_col, month_col),
        snapshot_col=snapshot_col,
    )
    conflicts_rows = len(conflicts_df)

    # 출력 경로
    base, _ = os.path.splitext(input_path)
    if not output_path:
        output_path = f"{base}_cleaned.csv"
    if conflicts_df.empty:
        # 충돌 없으면 리포트 생략
        conflicts_count = 0
    else:
        conflicts_count = conflicts_rows
        if not conflict_report_path:
            conflict_report_path = f"{base}_conflicts.csv"
        conflicts_df.to_csv(conflict_report_path, index=False, encoding="utf-8-sig")

    # 저장
    cleaned.to_csv(output_path, index=False, encoding="utf-8-sig")

    return len(df), len(cleaned), conflicts_count, conflicts_keys


class PkCleanser:
    """
    In-memory PK cleanser for DataFrames.
    - Drops the snapshot column (e.g., 데이터기준일자)
    - Removes duplicates across all remaining columns
    - Detects remaining PK duplicates as conflicts (where non-snapshot columns differ)
    """

    @staticmethod
    def _normalize_month(s: pd.Series) -> pd.Series:
        """Normalize month-like strings such as '01', '1', '07', '7' -> integer 1..12 (nullable)."""
        # Keep only digits and optional minus sign, strip, convert to numeric
        out = pd.to_numeric(
            s.astype(str).str.strip().str.replace(r"[^0-9\-]", "", regex=True),
            errors="coerce",
        ).astype("Int64")
        return out

    def cleanse_df(
        self,
        df: pd.DataFrame,
        key_cols: Tuple[str, str, str] = ("고유번호", "기준연도", "기준월"),
        snapshot_col: str = "데이터기준일자",
    ) -> Tuple[pd.DataFrame, pd.DataFrame, int, int]:
        id_col, year_col, month_col = key_cols

        # Validate required columns
        missing = [c for c in [id_col, year_col, month_col] if c not in df.columns]
        if missing:
            raise ValueError(f"필수 컬럼 누락: {missing}")

        # Work on a copy and normalize the month column to numeric (01,1 -> 1 etc.)
        df_wo = df.copy()
        if month_col in df_wo.columns:
            df_wo[month_col] = self._normalize_month(df_wo[month_col])

        # Drop snapshot column if present, then drop exact duplicates
        cols_wo_snapshot = [c for c in df_wo.columns if c != snapshot_col]
        df_wo = df_wo[cols_wo_snapshot]
        cleaned = df_wo.drop_duplicates().reset_index(drop=True)

        # Conflicts: same PK still appears multiple times
        dup_key_mask = cleaned.duplicated(subset=[id_col, year_col, month_col], keep=False)
        conflicts_df = cleaned[dup_key_mask].copy().sort_values([id_col, year_col, month_col])
        conflicts_rows = len(conflicts_df)
        conflicts_keys = 0 if conflicts_df.empty else conflicts_df.groupby([id_col, year_col, month_col]).ngroups

        return cleaned, conflicts_df, conflicts_rows, conflicts_keys


def main(argv: Optional[List[str]] = None) -> int:
    import argparse
    p = argparse.ArgumentParser(description="PK(고유번호/기준연도/기준월) 단일화 클렌징 도구")
    p.add_argument("input", help="스택에서 추출한 CSV 경로")
    p.add_argument("-o", "--output", help="클렌징 결과 CSV 경로 (기본: *_cleaned.csv)")
    p.add_argument("-r", "--report", help="충돌 리포트 CSV 경로 (기본: *_conflicts.csv)")
    p.add_argument("--id", default="고유번호", help="ID 컬럼명 (기본: 고유번호)")
    p.add_argument("--year", default="기준연도", help="연도 컬럼명 (기본: 기준연도)")
    p.add_argument("--month", default="기준월", help="월 컬럼명 (기본: 기준월)")
    p.add_argument("--snapshot", default="데이터기준일자", help="스냅샷 일자 컬럼명 (기본: 데이터기준일자)")
    args = p.parse_args(argv)

    try:
        rows_in, rows_out, conflicts_rows, conflicts_keys = cleanse_pk(
            input_path=args.input,
            output_path=args.output,
            conflict_report_path=args.report,
            key_cols=(args.id, args.year, args.month),
            snapshot_col=args.snapshot,
        )
        print(
            f"[완료] 입력 {rows_in}행 → 클린 {rows_out}행, 충돌행 {conflicts_rows}행, 충돌키 {conflicts_keys}개",
            file=sys.stderr,
        )
        if conflicts_rows > 0:
            print("충돌 리포트가 생성되었습니다. 내용을 확인하고 판단하세요.", file=sys.stderr)
        return 0
    except Exception as e:
        print(f"[오류] {e}", file=sys.stderr)
        return 1

if __name__ == "__main__":
    raise SystemExit(main())