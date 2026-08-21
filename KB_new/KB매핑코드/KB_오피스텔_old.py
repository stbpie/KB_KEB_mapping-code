# -*- coding: utf-8 -*-
"""
KB 단지/평형 매핑 운영 스크립트
================================
- 자사 단지/평형 코드와 KB 단지/평형 코드를 자동 매핑한다.
- 단계별(0~6단계) 매칭 로직을 적용하며, 각 단계별 성공/실패 건수를 로깅한다.

Author : USER
Created: 2026-04-17
Refactored for production: 2026-05-13
"""

from __future__ import annotations

import os
import re
import sys
import time
import logging
import traceback
from contextlib import contextmanager
from datetime import datetime
from typing import Optional, Tuple, Any

import numpy as np
import pandas as pd
import pymysql
from rapidfuzz import process, fuzz


# =============================================================================
# 0. 환경 설정 (Config) - 아래 값들만 본인 환경에 맞게 수정하세요
# =============================================================================

# -----------------------------------------------------------------------------
# DB 접속 정보
# -----------------------------------------------------------------------------
DB_USER = "yingmei_dev"
DB_PASSWORD = "llqjOJi8LAQPGtt"

# 자사(intra) DB - p_otel, p_otelsub 테이블
DB_INTRA = {
    "host": "218.237.65.225",
    "port": 3306,
    "user": DB_USER,
    "password": DB_PASSWORD,
    "database": "moduintra",
    #"charset": "utf8mb4",
    "connect_timeout": 30,
}

# KB(www) DB - R114_KB_단지정보, R114_KB_평형정보, r114_kb_단지_매핑정보 테이블
DB_WWW = {
    "host": "218.237.65.224",
    "port": 3306,
    "user": DB_USER,
    "password": DB_PASSWORD,
    "database": "moduintra",
    #"charset": "utf8mb4",
    "connect_timeout": 30,
}

# -----------------------------------------------------------------------------
# 로그/결과 파일 저장 경로 - 원하는 로컬 경로로 수정하세요
# -----------------------------------------------------------------------------
LOG_DIR = r"C:\개인업무\02. 플랫폼\단지매핑\운영\KB"        # 로그 저장 폴더
OUTPUT_DIR = r"C:\개인업무\02. 플랫폼\단지매핑\운영\KB"  # 결과 CSV 저장 폴더


# -----------------------------------------------------------------------------
# 매칭 옵션
# -----------------------------------------------------------------------------
SIMILARITY_THRESHOLD = 80   # 단지명 유사도 매칭 임계치 (0~100)
DB_MAX_RETRIES = 3          # DB 연결 실패 시 재시도 횟수
DB_RETRY_BACKOFF_SEC = 5    # 재시도 간 대기 시간(초)


# =============================================================================
# 1. 로깅 설정
# =============================================================================
def setup_logger(name: str = "kb_mapping") -> logging.Logger:
    """파일 + 콘솔 동시 로깅 설정."""
    os.makedirs(LOG_DIR, exist_ok=True)

    logger = logging.getLogger(name)
    if logger.handlers:
        return logger  # 중복 설정 방지

    logger.setLevel(logging.INFO)

    log_filename = os.path.join(
        LOG_DIR, f"otel_mapping_{datetime.now().strftime('%Y%m%d_%H%M%S')}.log"
    )

    fmt = logging.Formatter(
        fmt="[%(asctime)s] [%(levelname)s] %(message)s",
        datefmt="%Y-%m-%d %H:%M:%S",
    )

    fh = logging.FileHandler(log_filename, encoding="utf-8")
    fh.setLevel(logging.INFO)
    fh.setFormatter(fmt)

    sh = logging.StreamHandler(sys.stdout)
    sh.setLevel(logging.INFO)
    sh.setFormatter(fmt)

    logger.addHandler(fh)
    logger.addHandler(sh)

    logger.info(f"로그 파일 경로: {log_filename}")
    return logger


logger = setup_logger()


# =============================================================================
# 2. DB 유틸리티
# =============================================================================
@contextmanager
def db_connection(config: dict):
    """
    DB 연결 context manager.
    - 자동 재시도(최대 DB_MAX_RETRIES회)
    - 종료 시 cursor/connection 안전 해제
    """
    conn = None
    last_err: Optional[Exception] = None
    for attempt in range(1, DB_MAX_RETRIES + 1):
        try:
            conn = pymysql.connect(**config)
            logger.info(
                f"DB 연결 성공: {config['host']}:{config['port']}/{config['database']} (시도 {attempt})"
            )
            break
        except Exception as e:
            last_err = e
            logger.warning(
                f"DB 연결 실패 ({attempt}/{DB_MAX_RETRIES}) - host={config['host']}: {e}"
            )
            if attempt < DB_MAX_RETRIES:
                time.sleep(DB_RETRY_BACKOFF_SEC)
    if conn is None:
        logger.error(f"DB 연결 최종 실패: {last_err}")
        raise ConnectionError(f"DB 연결 실패: {config['host']}") from last_err

    try:
        yield conn
    finally:
        try:
            conn.close()
            logger.info(f"DB 연결 종료: {config['host']}")
        except Exception as e:
            logger.warning(f"DB 연결 종료 중 예외 발생: {e}")


def fetch_dataframe(config: dict, query: str, label: str) -> pd.DataFrame:
    """쿼리 결과를 DataFrame으로 반환."""
    logger.info(f"[{label}] 쿼리 실행 시작")
    t0 = time.time()
    try:
        with db_connection(config) as conn:
            with conn.cursor() as cursor:
                cursor.execute(query)
                rows = cursor.fetchall()
                columns = [c[0] for c in cursor.description]
                df = pd.DataFrame.from_records(rows, columns=columns)
        elapsed = time.time() - t0
        logger.info(f"[{label}] 로딩 완료: {len(df):,} rows, {elapsed:.2f}s")
        if df.empty:
            logger.warning(f"[{label}] 결과가 비어있습니다.")
        return df
    except Exception as e:
        logger.error(f"[{label}] 쿼리 실행 실패: {e}")
        logger.debug(traceback.format_exc())
        raise


# =============================================================================
# 3. 데이터 로딩
# =============================================================================
def load_internal_apt() -> Tuple[pd.DataFrame, pd.DataFrame]:
    """자사(114) 단지 + 평형 정보 로드 및 전처리."""
    logger.info("===== STEP 1: 자사(114) 오피스텔 정보 로딩 =====")
    p_otel = fetch_dataframe(DB_INTRA, "SELECT * FROM moduintra.p_otel;", "p_otel")
    p_otelsub = fetch_dataframe(
        DB_INTRA, "SELECT * FROM moduintra.p_otelsub;", "p_otelsub"
    )

    if p_otel.empty or p_otelsub.empty:
        raise ValueError("자사 단지/평형 정보가 비어있어 매핑을 진행할 수 없습니다.")

    merged = p_otel.merge(p_otelsub, on="오피스텔코드", how="left")

    apt_cols = [
        "오피스텔코드", "도시", "구시군", "구", "읍면동", "주소상세",
        "번지", "관련지번", "오피스텔명", "총세대수",
    ]
    df = merged[apt_cols].drop_duplicates(subset="오피스텔코드").copy()
    df.rename(columns = {'관련지번':'기타번지'},inplace=True)
    df["도시"] = np.where(df["도시"] == "제주도", "제주특별자치도", df["도시"])
    df["도시"] = np.where(df["도시"] == "전라북도", "전북특별자치도", df["도시"])
    df["구시군"] = np.where(df["구시군"] == "세종시", "", df["구시군"])

    df["법정동"] = df[["도시", "구시군", "구", "읍면동", "주소상세"]].apply(
        lambda x: " ".join([i for i in x if pd.notna(i) and i != ""]), axis=1
    )

    logger.info(f"자사 단지 유니크 수: {len(df):,}")
    return df, merged  # merged는 평형 join용으로 재사용


def expand_etc_area(df_pyung: pd.DataFrame) -> pd.DataFrame:
    """kb_pyung 의 '기타전용면적' 컬럼을 콤마(,) split 하여 '전용면적' 행으로 추가.

    예시)
       원본 1행:
         물건식별자=KBO000008, 평형순번=2, 전용면적=46.97, 기타전용면적="47.33,46.95"
       처리 후 3행 (나머지 컬럼은 그대로 유지):
         (KBO000008, 2, 전용면적=46.97)   ← 원본
         (KBO000008, 2, 전용면적=47.33)   ← 추가 (기타전용면적에서 분리)
         (KBO000008, 2, 전용면적=46.95)   ← 추가
       처리 후 '기타전용면적' 컬럼은 삭제

    중복 처리: (물건식별자, 평형순번, 전용면적) 기준으로 dedup
              → 원본 전용면적과 기타전용면적이 같은 값일 경우 1행만 유지
    """
    if "기타전용면적" not in df_pyung.columns:
        logger.warning("'기타전용면적' 컬럼이 없습니다. 확장 스킵.")
        return df_pyung

    before_rows = len(df_pyung)
    df = df_pyung.copy()

    # 1) 기타전용면적 → list 변환
    df["_etc_list"] = (
        df["기타전용면적"]
        .fillna("")
        .astype(str)
        .str.split(",")
        .apply(lambda lst: [x.strip() for x in lst if x and x.strip() != ""])
    )

    # 2) 기타전용면적 값이 있는 행만 골라 explode → 새 행 만들기
    extra_src = df[df["_etc_list"].str.len() > 0].copy()
    extra = extra_src.explode("_etc_list")
    extra["전용면적"] = pd.to_numeric(extra["_etc_list"], errors="coerce")
    extra = extra.dropna(subset=["전용면적"])
    extra_rows = len(extra)

    # 3) 원본 + 확장 합치고 임시 컬럼 제거
    df = df.drop(columns=["_etc_list"])
    extra = extra.drop(columns=["_etc_list"])
    result = pd.concat([df, extra], axis=0, ignore_index=True)

    # 4) '기타전용면적' 컬럼은 더 이상 필요 없으므로 삭제
    result = result.drop(columns=["기타전용면적"], errors="ignore")

    # 5) (물건식별자, 평형순번, 전용면적) 기준 중복 제거
    dedup_keys = [
        c for c in ["물건식별자", "평형순번", "전용면적"] if c in result.columns
    ]
    if dedup_keys:
        before_dedup = len(result)
        result = result.drop_duplicates(
            subset=dedup_keys, keep="first"
        ).reset_index(drop=True)
        dup_removed = before_dedup - len(result)
        if dup_removed > 0:
            logger.info(f"기타전용면적 중복 제거: {dup_removed:,}건")

    after_rows = len(result)
    logger.info(
        f"기타전용면적 확장: {before_rows:,} → {after_rows:,} "
        f"({after_rows - before_rows:+,}행) / 확장 후보 {extra_rows:,}건"
    )
    return result


def load_kb_apt() -> Tuple[pd.DataFrame, pd.DataFrame, pd.DataFrame]:
    """KB 단지 + 평형 정보 로드 및 전처리."""
    logger.info("===== STEP 2: KB 오피스텔 정보 로딩 =====")
    kb_danji = fetch_dataframe(
        DB_WWW, "SELECT * FROM moduwww.R114_KB_단지정보;", "R114_KB_단지정보"
    )
    kb_pyung = fetch_dataframe(
        DB_WWW, "SELECT * FROM moduwww.R114_KB_평형정보;", "R114_KB_평형정보"
    )

    if kb_danji.empty or kb_pyung.empty:
        raise ValueError("KB 단지/평형 정보가 비어있어 매핑을 진행할 수 없습니다.")

    # ─────────────────────────────────────────────────────────────
    # kb_pyung 전처리: '기타전용면적' (콤마 구분) → '전용면적' 행으로 explode
    # ─────────────────────────────────────────────────────────────
    kb_pyung = expand_etc_area(kb_pyung)

    merged = kb_danji.merge(kb_pyung, on="물건식별자", how="left")

    kb_cols = [
        "시도명", "시군구명", "구명", "읍면동명", "리명",
        "번지", "기타번지", "단지명", "총세대수",
        "법정동코드", "물건식별자",
    ]
    df = merged[kb_cols].drop_duplicates(subset="물건식별자").copy()

    # 'KBA' 시작 단지만, '(도)' 도시형 제외
    df = df[df["물건식별자"].str[:3] == "KBO"]
    #df = df[~df["단지명"].str.contains(r"\(도\)", na=False)]

    df["시군구명"] = np.where(df["시군구명"] == "세종특별자치시", "", df["시군구명"])
    df["법정동"] = df[["시도명", "시군구명", "구명", "읍면동명", "리명"]].apply(
        lambda x: " ".join([i for i in x if pd.notna(i) and i != ""]), axis=1
    )

    logger.info(f"KB 단지 유니크 수(필터 후): {len(df):,}")
    return df, merged, kb_pyung


def load_existing_mapping() -> pd.DataFrame:
    """기존 수기 매핑 테이블 로드."""
    logger.info("===== STEP 3: 기존 매핑 테이블 로딩 =====")
    df = fetch_dataframe(
        DB_WWW,
        "SELECT * FROM moduwww.r114_kb_단지_매핑정보;",
        "r114_kb_단지_매핑정보",
    )
    if df.empty:
        logger.warning("기존 매핑 테이블이 비어있습니다.")
        return df

    try:
        df["KB평형코드"] = df["KB평형코드"].astype(int)
    except Exception as e:
        logger.warning(f"KB평형코드 정수 변환 중 일부 오류: {e}")

    df = df[
        ["R114단지코드", "R114평형", "R114평형타입", "KB단지코드", "KB평형코드"]
    ].drop_duplicates(subset=["KB단지코드", "KB평형코드"])
    logger.info(f"기존 매핑 건수: {len(df):,}")
    return df


# =============================================================================
# 4. 주소 클렌징 유틸
# =============================================================================
def clean_bunji(x: Any) -> Optional[str]:
    """번지 문자열을 정규화 (산X-Y 형태 추출, '외 N필지' 제거)."""
    if pd.isna(x):
        return None
    s = str(x)
    s = re.sub(r"외.*", "", s)
    matches = re.findall(r"산?\d+(?:-\d+)?", s)
    if not matches:
        return None
    return ",".join(dict.fromkeys(matches))


def merge_bunji(row: pd.Series) -> Optional[str]:
    vals = []
    for col in ("번지_clean", "기타번지_clean"):
        v = row.get(col)
        if pd.notna(v):
            vals.extend(str(v).split(","))
    if not vals:
        return None
    return ",".join(dict.fromkeys(vals))


def add_bunji_columns(df: pd.DataFrame) -> pd.DataFrame:
    """번지/기타번지를 클렌징하고 통합 컬럼 생성."""
    for col in ("번지", "기타번지"):
        if col not in df.columns:
            df[col] = None
    df["번지_clean"] = df["번지"].apply(clean_bunji)
    df["기타번지_clean"] = df["기타번지"].apply(clean_bunji)
    df["번지_통합"] = df.apply(merge_bunji, axis=1)
    return df


# =============================================================================
# 5. 단지 매칭 (조건 1~3)
# =============================================================================
def match_by_address(
    kb_df: pd.DataFrame, apt_df: pd.DataFrame
) -> pd.DataFrame:
    """조건 1: 법정동 + 지번 기반 매칭."""
    logger.info("===== STEP 4-1: [조건1] 주소(지번) 기반 매칭 =====")
    try:
        apt_exp = (
            apt_df.assign(번지_split=apt_df["번지_통합"].str.split(","))
            .explode("번지_split")
            .copy()
        )
        apt_exp["번지_split"] = apt_exp["번지_split"].str.strip()

        apt_key_dict = dict(
            zip(
                zip(apt_exp["법정동"], apt_exp["번지_split"]),
                apt_exp["오피스텔코드"],
            )
        )

        def check_match(row):
            if pd.isna(row["번지_통합"]):
                return pd.Series([0, None])
            bunjis = [b.strip() for b in str(row["번지_통합"]).split(",")]
            for b in bunjis:
                key = (row["법정동"], b)
                if key in apt_key_dict:
                    return pd.Series([1, apt_key_dict[key]])
            return pd.Series([0, None])

        kb_df[["매칭여부", "오피스텔코드"]] = kb_df.apply(check_match, axis=1)
        success = int(kb_df["매칭여부"].sum())
        logger.info(f"[조건1] 주소 기반 매칭 성공: {success:,} / {len(kb_df):,}")
        return kb_df
    except Exception as e:
        logger.error(f"[조건1] 주소 매칭 중 오류: {e}")
        logger.debug(traceback.format_exc())
        raise


def match_by_dong_name_hh(
    kb_df: pd.DataFrame, apt_df: pd.DataFrame
) -> Tuple[pd.DataFrame, pd.DataFrame]:
    """조건 2: 법정동 + 단지명 + 총세대수 유니크 매칭."""
    logger.info("===== STEP 4-2: [조건2] 법정동+단지명+세대수 매칭 =====")
    try:
        no_mapping = kb_df[kb_df["오피스텔코드"].isnull()].copy()
        no_mapping.drop(columns=["오피스텔코드"], inplace=True, errors="ignore")

        apt_uniq = apt_df[
            ~apt_df.duplicated(subset=["법정동", "단지명", "총세대수"], keep=False)
        ][["법정동", "단지명", "총세대수", "오피스텔코드"]].copy()
        apt_uniq["label"] = apt_uniq["오피스텔코드"]
        apt_uniq.drop(columns=["오피스텔코드"], inplace=True)

        merged = pd.merge(
            no_mapping, apt_uniq, on=["법정동", "단지명", "총세대수"], how="left"
        )
        success = int(merged["label"].notnull().sum())
        logger.info(f"[조건2] 매칭 성공: {success:,}")

        remain = merged[merged["label"].isnull()].copy()
        ok = merged[merged["label"].notnull()].copy()
        ok.rename(columns={"label": "오피스텔코드"}, inplace=True)
        return ok, remain
    except Exception as e:
        logger.error(f"[조건2] 매칭 중 오류: {e}")
        logger.debug(traceback.format_exc())
        raise


def match_by_similarity(
    fail_df: pd.DataFrame, apt_df: pd.DataFrame, threshold: int = SIMILARITY_THRESHOLD
) -> pd.DataFrame:
    """조건 3: 단지명 유사도 매칭(rapidfuzz)."""
    logger.info(f"===== STEP 4-3: [조건3] 단지명 유사도 매칭 (threshold={threshold}) =====")
    try:
        grp = apt_df.groupby(["법정동"])

        def match_one(row):
            key = row["법정동"]
            if key not in grp.groups:
                return pd.Series([None, None, None, 0])
            cand = grp.get_group(key)
            choices = cand["단지명"].tolist()
            res = process.extractOne(row["단지명"], choices, scorer=fuzz.WRatio)
            if res is None:
                return pd.Series([None, None, None, len(cand)])
            matched_name, score, idx = res
            top = process.extract(
                row["단지명"], choices, scorer=fuzz.WRatio, limit=2
            )
            # 1위와 2위 점수 차이가 5 미만이면 모호한 매칭으로 간주
            if len(top) > 1 and (top[0][1] - top[1][1] < 5):
                return pd.Series([None, None, score, len(cand)])
            if score >= threshold:
                return pd.Series(
                    [cand.iloc[idx]["오피스텔코드"], cand.iloc[idx]["단지명"], score, len(cand)]
                )
            return pd.Series([None, None, score, len(cand)])

        tmp = fail_df.copy()
        tmp[["오피스텔코드", "매칭단지명", "매칭점수", "후보수"]] = tmp.apply(
            match_one, axis=1
        )
        success = tmp[(tmp["오피스텔코드"].notnull()) & (tmp["매칭점수"] >= threshold)].copy()
        logger.info(f"[조건3] 유사도 매칭 성공: {len(success):,}")

        keep_cols = [
            "시도명", "시군구명", "구명", "읍면동명", "리명", "번지", "기타번지",
            "단지명", "총세대수", "법정동코드", "물건식별자", "법정동",
            "번지_clean", "기타번지_clean", "번지_통합", "매칭여부", "오피스텔코드",
        ]
        success = success[[c for c in keep_cols if c in success.columns]]
        return success
    except Exception as e:
        logger.error(f"[조건3] 유사도 매칭 중 오류: {e}")
        logger.debug(traceback.format_exc())
        raise


# =============================================================================
# 6. 평형 매핑 (0~5단계)
# =============================================================================
def build_apt_pyung_table(
    apt_df_base: pd.DataFrame, apt_df_merged: pd.DataFrame
) -> pd.DataFrame:
    """자사 오피스텔 단지+평형 결합 테이블 생성.

    p_otelsub 컬럼:
      분양세대수  → 세대수 (rename → 이후 '세대수_r' 로 변환)
      전용면적   → 전용면적
      계약면적   → 공급면적 (rename)
    """
    df = pd.merge(
        apt_df_base,
        apt_df_merged[
            [
                "오피스텔코드", "평형", "평형타입", "분양세대수",
                "전용면적", "계약면적",
            ]
        ],
        on=["오피스텔코드"],
        how="left",
    )
    # select 컬럼 - p_otelsub 원본 이름인 '분양세대수' 와 '계약면적' 사용
    df = df[
        [
            "오피스텔코드", "단지명", "총세대수", "평형", "평형타입",
            "분양세대수", "전용면적", "계약면적",
        ]
    ].rename(
        columns={
            "분양세대수": "세대수",
            "계약면적": "공급면적",
        }
    )
    df[["공급면적_r", "전용면적_r"]] = (
        df[["공급면적", "전용면적"]]
        .apply(pd.to_numeric, errors="coerce")
        .apply(lambda x: np.floor(x * 100) / 100)
    )
    # 세대수도 numeric 으로 통일 (merge 시 KB 쪽 세대수_k 와 타입 일치 필요)
    df["세대수"] = pd.to_numeric(df["세대수"], errors="coerce")
    df.rename(columns={"세대수": "세대수_r"}, inplace=True)
    df = df.drop_duplicates(
        subset=["오피스텔코드", "공급면적", "전용면적", "평형타입"], keep=False
    )
    return df


def attach_pyung_to_kb(
    kb_danji_suc: pd.DataFrame, kb_pyung: pd.DataFrame
) -> pd.DataFrame:
    """매핑 성공한 KB 단지에 KB 평형정보 join."""
    df = pd.merge(
        kb_danji_suc,
        kb_pyung[
            [
                "물건식별자", "평형순번", "공급면적", "평형구분",
                "전용면적", "세대수",
            ]
        ],
        on=["물건식별자"],
        how="left",
    )
    cols = [
        "시도명", "시군구명", "구명", "읍면동명", "리명", "단지명", "총세대수",
        "물건식별자", "법정동", "평형순번", "공급면적", "평형구분", "전용면적",
        "세대수", "오피스텔코드",
    ]
    df = df[cols].copy()
    df[["공급면적_k", "전용면적_k"]] = (
        df[["공급면적", "전용면적"]]
        .apply(pd.to_numeric, errors="coerce")
        .apply(lambda x: np.floor(x * 100) / 100)
    )
    # 세대수도 numeric 으로 통일 (merge 시 자사 세대수_r 와 타입 일치 필요)
    df["세대수"] = pd.to_numeric(df["세대수"], errors="coerce")
    df.rename(columns={"세대수": "세대수_k"}, inplace=True)
    return df


def _merge_step(
    fail_df: pd.DataFrame,
    apt_df: pd.DataFrame,
    left_keys,
    right_keys,
    apt_cols_used,
    step_label: str,
    label_value: int,
) -> Tuple[pd.DataFrame, pd.DataFrame]:
    """평형 매핑 단계 공통 처리."""
    try:
        merged = fail_df.merge(
            apt_df[apt_cols_used],
            left_on=left_keys,
            right_on=right_keys,
            how="left",
            indicator=True,
        )
        ok = merged[merged["_merge"] == "both"].copy()
        ng = merged[merged["_merge"] != "both"].copy()
        # 다음 단계로 넘어가기 위해 join 잔여 컬럼 제거
        drop_cols = [
            "_merge", "평형", "평형타입", "공급면적_r", "전용면적_r", "세대수_r",
        ]
        ng = ng.drop(columns=[c for c in drop_cols if c in ng.columns])
        ok["label"] = label_value
        rate = (len(ok) / len(merged) * 100) if len(merged) else 0
        logger.info(
            f"[{step_label}] 매핑 성공 {len(ok):,} / 시도 {len(merged):,} ({rate:.2f}%)"
        )
        return ok, ng
    except Exception as e:
        logger.error(f"[{step_label}] 평형 매핑 중 오류: {e}")
        logger.debug(traceback.format_exc())
        raise


def run_pyung_mapping(
    kb_danji_final_py: pd.DataFrame, apt_pyung: pd.DataFrame
) -> Tuple[pd.DataFrame, pd.DataFrame]:
    """0~5단계 평형 매핑 실행."""
    logger.info("===== STEP 5: 평형 매핑 (0~5단계) =====")

    # 0순위: 오피스텔코드 + 전용 + 공급 + 평형타입
    apt_uniq = apt_pyung.drop_duplicates(
        subset=["오피스텔코드", "공급면적", "전용면적", "평형타입"], keep=False
    )
    suc_0, fail_0 = _merge_step(
        kb_danji_final_py, apt_uniq,
        left_keys=["오피스텔코드", "공급면적", "전용면적", "평형구분"],
        right_keys=["오피스텔코드", "공급면적", "전용면적", "평형타입"],
        apt_cols_used=[
            "오피스텔코드", "공급면적", "전용면적", "평형", "평형타입",
            "공급면적_r", "전용면적_r", "세대수_r",
        ],
        step_label="0단계",
        label_value=0,
    )

    # 1순위: 오피스텔코드 + 전용 + 공급
    apt_uniq = apt_pyung.drop_duplicates(
        subset=["오피스텔코드", "공급면적_r", "전용면적_r"], keep=False
    )
    suc_1, fail_1 = _merge_step(
        fail_0, apt_uniq,
        left_keys=["오피스텔코드", "공급면적", "전용면적"],
        right_keys=["오피스텔코드", "공급면적", "전용면적"],
        apt_cols_used=[
            "오피스텔코드", "공급면적", "전용면적", "평형", "평형타입",
            "공급면적_r", "전용면적_r", "세대수_r",
        ],
        step_label="1단계",
        label_value=1,
    )

    # 2순위: 오피스텔코드 + 전용_k + 공급_k + 평형타입
    apt_uniq = apt_pyung.drop_duplicates(
        subset=["오피스텔코드", "공급면적_r", "전용면적_r", "평형타입"], keep=False
    )
    suc_2, fail_2 = _merge_step(
        fail_1, apt_uniq,
        left_keys=["오피스텔코드", "공급면적_k", "전용면적_k", "평형구분"],
        right_keys=["오피스텔코드", "공급면적_r", "전용면적_r", "평형타입"],
        apt_cols_used=[
            "오피스텔코드", "평형", "평형타입", "공급면적_r", "전용면적_r", "세대수_r",
        ],
        step_label="2단계",
        label_value=2,
    )

    # 2.1순위: 오피스텔코드 + 전용_k + 공급_k
    apt_uniq = apt_pyung.drop_duplicates(
        subset=["오피스텔코드", "공급면적_r", "전용면적_r"], keep=False
    )
    suc_22, fail_22 = _merge_step(
        fail_2, apt_uniq,
        left_keys=["오피스텔코드", "공급면적_k", "전용면적_k"],
        right_keys=["오피스텔코드", "공급면적_r", "전용면적_r"],
        apt_cols_used=[
            "오피스텔코드", "평형", "평형타입", "공급면적_r", "전용면적_r", "세대수_r",
        ],
        step_label="2.1단계",
        label_value=22,
    )

    # 3순위: 오피스텔코드 + 전용_k + 세대수
    apt_uniq = apt_pyung.drop_duplicates(
        subset=["오피스텔코드", "전용면적_r", "세대수_r"], keep=False
    )
    suc_3, fail_3 = _merge_step(
        fail_22, apt_uniq,
        left_keys=["오피스텔코드", "전용면적_k", "세대수_k"],
        right_keys=["오피스텔코드", "전용면적_r", "세대수_r"],
        apt_cols_used=[
            "오피스텔코드", "평형", "평형타입", "공급면적_r", "전용면적_r", "세대수_r",
        ],
        step_label="3단계",
        label_value=3,
    )

    # 4순위: 오피스텔코드 + 전용_k + 평형타입
    apt_uniq = apt_pyung.drop_duplicates(
        subset=["오피스텔코드", "전용면적_r", "평형타입"], keep=False
    )
    suc_4, fail_4 = _merge_step(
        fail_3, apt_uniq,
        left_keys=["오피스텔코드", "전용면적_k", "평형구분"],
        right_keys=["오피스텔코드", "전용면적_r", "평형타입"],
        apt_cols_used=[
            "오피스텔코드", "평형", "평형타입", "공급면적_r", "전용면적_r", "세대수_r",
        ],
        step_label="4단계",
        label_value=4,
    )

    # 4.1순위: 오피스텔코드 + 전용_k
    apt_uniq = apt_pyung.drop_duplicates(subset=["오피스텔코드", "전용면적_r"], keep=False)
    suc_44, fail_44 = _merge_step(
        fail_4, apt_uniq,
        left_keys=["오피스텔코드", "전용면적_k"],
        right_keys=["오피스텔코드", "전용면적_r"],
        apt_cols_used=[
            "오피스텔코드", "평형", "평형타입", "공급면적_r", "전용면적_r", "세대수_r",
        ],
        step_label="4.1단계",
        label_value=44,
    )

    # 5순위: 오피스텔코드 + 전용면적 허용오차 ±0.02
    logger.info("===== STEP 5-5: [5단계] 전용면적 ±0.02 허용 매핑 =====")
    try:
        cols_to_drop = ["level_0", "index"]
        fail_44 = fail_44.drop(
            columns=[c for c in cols_to_drop if c in fail_44.columns]
        ).reset_index(drop=True).reset_index()

        left = fail_44[["index", "오피스텔코드", "전용면적_k"]]
        right = apt_uniq[
            ["오피스텔코드", "평형", "평형타입", "공급면적_r", "전용면적_r", "세대수_r"]
        ].copy()
        merge_5 = left.merge(right, on="오피스텔코드", how="left")
        merge_5["diff"] = (merge_5["전용면적_k"] - merge_5["전용면적_r"]).abs()
        merge_5 = merge_5[merge_5["diff"] <= 0.02]
        merge_5 = merge_5.sort_values(["index", "diff"]).drop_duplicates("index")

        step_5 = fail_44.merge(
            merge_5[
                ["index", "평형", "평형타입", "공급면적_r", "전용면적_r", "세대수_r", "diff"]
            ],
            on=["index"],
            how="left",
        )
        suc_5 = step_5[step_5["diff"].notnull()].copy()
        fail_5 = step_5[step_5["diff"].isnull()].copy()
        suc_5["label"] = 5
        logger.info(f"[5단계] 매핑 성공: {len(suc_5):,}")
    except Exception as e:
        logger.error(f"[5단계] ±0.02 매핑 중 오류: {e}")
        logger.debug(traceback.format_exc())
        raise

    cols = [
        "시도명", "시군구명", "구명", "읍면동명", "리명", "단지명", "총세대수",
        "물건식별자", "법정동", "평형순번", "공급면적", "평형구분", "전용면적",
        "세대수_k", "오피스텔코드", "공급면적_k", "전용면적_k", "평형", "평형타입",
        "공급면적_r", "전용면적_r", "세대수_r", "label",
    ]

    def _safe_select(df, columns):
        existing = [c for c in columns if c in df.columns]
        return df[existing]

    kb_py_suc = pd.concat(
        [
            _safe_select(suc_0, cols),
            _safe_select(suc_1, cols),
            _safe_select(suc_2, cols),
            _safe_select(suc_22, cols),
            _safe_select(suc_3, cols),
            _safe_select(suc_4, cols),
            _safe_select(suc_44, cols),
            _safe_select(suc_5, cols),
        ],
        axis=0,
        ignore_index=True,
    )

    logger.info(f"평형 매핑(0~5단계) 누적 성공: {len(kb_py_suc):,}")
    return kb_py_suc, fail_5


def apply_legacy_mapping(
    kb_danji_all: pd.DataFrame,
    kb_py_suc: pd.DataFrame,
    legacy_map: pd.DataFrame,
) -> pd.DataFrame:
    """6단계: 기존 수기 매핑 테이블 활용한 보강."""
    logger.info("===== STEP 6: [6단계] 기존 수기 매핑 보강 =====")
    try:
        no_map = pd.merge(
            kb_danji_all[
                [
                    "물건식별자", "평형순번", "시도명", "시군구명", "구명",
                    "읍면동명", "리명", "번지", "기타번지", "단지명", "총세대수",
                ]
            ],
            kb_py_suc[["물건식별자", "평형순번", "label"]].drop_duplicates(),
            on=["물건식별자", "평형순번"],
            how="left",
        )
        no_map = no_map[no_map["label"].isnull()].drop(columns=["label"])

        joined = pd.merge(
            no_map,
            legacy_map[
                ["R114단지코드", "R114평형", "R114평형타입", "KB단지코드", "KB평형코드"]
            ].drop_duplicates(),
            left_on=["물건식별자", "평형순번"],
            right_on=["KB단지코드", "KB평형코드"],
            how="left",
        )
        joined.rename(
            columns={
                "R114단지코드": "오피스텔코드",
                "R114평형": "평형",
                "R114평형타입": "평형타입",
            },
            inplace=True,
        )
        ok = joined[joined["KB평형코드"].notnull()].copy()
        ok["label"] = 6
        logger.info(f"[6단계] 기존 매핑 보강 성공: {len(ok):,}")
        return ok
    except Exception as e:
        logger.error(f"[6단계] 보강 매핑 중 오류: {e}")
        logger.debug(traceback.format_exc())
        raise


# =============================================================================
# 7. 결과 정리 및 저장
# =============================================================================
def build_final_result(
    kb_py_suc: pd.DataFrame, suc_6: pd.DataFrame
) -> pd.DataFrame:
    cols_1 = [
        "시도명", "시군구명", "구명", "읍면동명", "리명", "단지명",
        "물건식별자", "평형순번", "오피스텔코드", "평형", "평형타입", "label",
    ]

    def _pick(df):
        return df[[c for c in cols_1 if c in df.columns]]

    final = pd.concat(
        [_pick(kb_py_suc), _pick(suc_6)], axis=0, ignore_index=True
    )
    final["평형타입"] = final["평형타입"].replace(r"^\s*$", np.nan, regex=True)
    return final


def expand_by_aptsub(
    kb_py_suc_final: pd.DataFrame,
    apt_pyung: pd.DataFrame,
) -> pd.DataFrame:
    """kb_py_suc_final 의 각 행을, 자사 p_otelsub 의 (오피스텔코드, 평형) 기준
    묶인 평형타입(A/B/C 등)으로 확장한 v1 결과를 만든다.

    핵심 정책)
      - 이미 다른 KB 평형순번에서 정확하게 매핑된 (오피스텔코드, 평형, 평형타입) 조합은
        다른 평형순번의 확장 대상에서 제외 한다.
      - 즉, 자사 평형타입은 1개의 KB 평형순번에만 매핑되도록 보장.

    예시)
       원본 매핑:
         (KBO, 평형순번=1) → (apt001, 23, A) 정확 매칭
         (KBO, 평형순번=5) → (apt001, 23, B) 정확 매칭
         (KBO, 평형순번=2) → (apt001, 33, A) 정확 매칭
       p_otelsub:
         (apt001, 23) = {A, B}
         (apt001, 33) = {A, B, C}

       확장 결과:
         평형순번=1 → (apt001, 23, A)         ← B는 평형순번=5가 점유하고 있어 제외
         평형순번=5 → (apt001, 23, B)         ← A는 평형순번=1이 점유하고 있어 제외
         평형순번=2 → (apt001, 33, A/B/C)    ← B,C는 다른 KB 평형순번에 매핑 안됨 → 확장
    """
    logger.info("===== STEP 10: p_otelsub 기준 평형타입 확장 (kb_py_suc_final_v1) =====")
    try:
        # NaN 평형타입을 sentinel 로 치환해야 merge/dedup 이 NaN끼리도 매칭됨
        SENTINEL_NA = "__NA__"

        # ---------------------------------------------------------------------
        # 1) 자사 (오피스텔코드, 평형) → 평형타입 전체 리스트
        # ---------------------------------------------------------------------
        df_types = (
            apt_pyung[["오피스텔코드", "평형", "평형타입"]]
            .dropna(subset=["평형"])
            .copy()
        )
        df_types["평형타입"] = df_types["평형타입"].replace(
            r"^\s*$", np.nan, regex=True
        )
        df_types["평형타입_key"] = (
            df_types["평형타입"].fillna(SENTINEL_NA).astype(str)
        )
        df_types = df_types.drop_duplicates(
            subset=["오피스텔코드", "평형", "평형타입_key"]
        )

        # ---------------------------------------------------------------------
        # 2) 원본 정확 매핑에서 이미 사용 중인 (오피스텔코드, 평형, 평형타입) 추출
        #    ★ 평형타입 NaN 도 점유로 인식 (sentinel 사용)
        # ---------------------------------------------------------------------
        used = kb_py_suc_final.dropna(subset=["오피스텔코드", "평형"]).copy()
        used["평형타입_key"] = (
            used["평형타입"].fillna(SENTINEL_NA).astype(str)
        )
        used_triples = (
            used[["오피스텔코드", "평형", "평형타입_key"]]
            .drop_duplicates()
            .copy()
        )
        used_triples["_used"] = True
        logger.info(
            f"원본 정확 매핑에서 점유된 (오피스텔코드,평형,평형타입) 조합: {len(used_triples):,}"
        )

        # ---------------------------------------------------------------------
        # 3) 확장 후보 = df_types - used_triples (평형타입_key 기준)
        # ---------------------------------------------------------------------
        df_types_avail = pd.merge(
            df_types, used_triples,
            on=["오피스텔코드", "평형", "평형타입_key"],
            how="left",
        )
        df_types_avail = df_types_avail[df_types_avail["_used"].isnull()]
        df_types_avail = df_types_avail.drop(columns=["_used", "평형타입_key"])
        logger.info(
            f"확장 후보 (점유되지 않은 평형타입): {len(df_types_avail):,}"
        )

        # ---------------------------------------------------------------------
        # 4) 원본 행에서 평형타입 제외하고 확장 후보와 (오피스텔코드,평형) inner join
        # ---------------------------------------------------------------------
        base = kb_py_suc_final.drop(columns=["평형타입"], errors="ignore").copy()
        extra = pd.merge(
            base, df_types_avail,
            on=["오피스텔코드", "평형"],
            how="inner",
        )

        # ---------------------------------------------------------------------
        # 5) 원본 + 확장 합치기
        # ---------------------------------------------------------------------
        expanded = pd.concat([kb_py_suc_final, extra], axis=0, ignore_index=True)

        # ---------------------------------------------------------------------
        # 6) ★ 최종 안전망 - (오피스텔코드, 평형, 평형타입) 유니크 보장
        #    동일 트리플이 여러 KB 평형순번에 매핑된 경우, label이 가장 작은(=가장
        #    엄격한 단계로 매핑된) 것만 남기고 나머지 제거
        # ---------------------------------------------------------------------
        expanded["평형타입_key"] = (
            expanded["평형타입"].fillna(SENTINEL_NA).astype(str)
        )
        before_dedup = len(expanded)
        # label 작을수록 신뢰도 높음 (0=0단계 가장 정확). NaN 은 맨 뒤
        expanded = expanded.sort_values(
            by=["label"], ascending=True, na_position="last"
        ).drop_duplicates(
            subset=["오피스텔코드", "평형", "평형타입_key"], keep="first"
        ).reset_index(drop=True)
        expanded = expanded.drop(columns=["평형타입_key"])
        after_dedup = len(expanded)
        removed = before_dedup - after_dedup
        if removed > 0:
            logger.info(
                f"(오피스텔코드,평형,평형타입) 유니크 보장: {removed:,}건 중복 제거"
            )

        before_rows = len(kb_py_suc_final)
        after_rows = len(expanded)
        added = after_rows - before_rows
        logger.info(
            f"평형타입 확장 최종: {before_rows:,} → {after_rows:,} ({added:+,}행)"
        )

        # ---------------------------------------------------------------------
        # 7) 검증: 동일 (오피스텔코드,평형,평형타입)이 여러 평형순번에 중복 매핑되는지
        # ---------------------------------------------------------------------
        chk = expanded.copy()
        chk["평형타입_key"] = chk["평형타입"].fillna(SENTINEL_NA).astype(str)
        dup_check = (
            chk.dropna(subset=["오피스텔코드", "평형"])
            .groupby(["오피스텔코드", "평형", "평형타입_key"])
            .agg(n_pyungseq=("평형순번", "nunique"))
            .reset_index()
        )
        dup_rows = dup_check[dup_check["n_pyungseq"] > 1]
        if not dup_rows.empty:
            logger.warning(
                f"[BUG] 동일 (오피스텔코드,평형,평형타입)이 여러 평형순번에 매핑된 케이스: "
                f"{len(dup_rows):,}건"
            )
            logger.warning(f"  샘플: \n{dup_rows.head(5)}")
        else:
            logger.info(
                "(오피스텔코드,평형,평형타입) ↔ KB 평형순번 1:1 보장 OK"
            )

        # 확장된 평형 갯수 분포
        cnt_per_key = (
            expanded.groupby(["물건식별자", "평형순번"]).size().value_counts().sort_index()
        )
        for n_types, n_rows in cnt_per_key.items():
            logger.info(
                f"  (물건식별자, 평형순번) → 평형타입 {n_types:>2}개 매칭: {n_rows:,} 건"
            )

        # 확장된 케이스(평형타입 2개 이상 매칭) 샘플 2건 로그
        try:
            expand_chk = expanded.dropna(subset=["오피스텔코드", "평형", "평형타입"]).copy()
            grp = (
                expand_chk
                .groupby(["물건식별자", "평형순번", "오피스텔코드", "평형"])
                .agg(평형타입_리스트=("평형타입", lambda x: sorted(set(x.astype(str)))),
                     타입수=("평형타입", "nunique"))
                .reset_index()
            )
            expanded_only = grp[grp["타입수"] >= 2]
            if len(expanded_only) > 0:
                logger.info(
                    f"확장된 케이스(평형타입 2개 이상): {len(expanded_only):,}건"
                )
                logger.info("확장 샘플 (상위 2건):")
                for _, row in expanded_only.head(2).iterrows():
                    logger.info(
                        f"  - 물건식별자={row['물건식별자']}, 평형순번={row['평형순번']}, "
                        f"오피스텔코드={row['오피스텔코드']}, 평형={row['평형']}, "
                        f"평형타입={row['평형타입_리스트']} (총 {row['타입수']}개)"
                    )
        except Exception as _e:
            logger.warning(f"확장 샘플 로그 생성 실패: {_e}")

        return expanded
    except Exception as e:
        logger.error(f"평형타입 확장 오류: {e}")
        logger.debug(traceback.format_exc())
        raise


def save_outputs(
    kb_py_suc_final: pd.DataFrame, no_danji: pd.DataFrame
) -> Tuple[str, str]:
    os.makedirs(OUTPUT_DIR, exist_ok=True)
    ts = datetime.now().strftime("%Y%m%d_%H%M%S")
    suc_path = os.path.join(OUTPUT_DIR, f"otel_mapping_success_{ts}.csv")
    fail_path = os.path.join(OUTPUT_DIR, f"otel_mapping_unmatched_{ts}.csv")
    try:
        kb_py_suc_final.to_csv(suc_path, index=False, encoding="utf-8-sig")
        no_danji.to_csv(fail_path, index=False, encoding="utf-8-sig")
        logger.info(f"매핑 성공 결과 저장: {suc_path} ({len(kb_py_suc_final):,} rows)")
        logger.info(f"매핑 실패 단지 저장: {fail_path} ({len(no_danji):,} rows)")
    except Exception as e:
        logger.error(f"결과 파일 저장 실패: {e}")
        raise
    return suc_path, fail_path


def log_final_summary(
    kb_danji_all: pd.DataFrame,
    kb_r114_map: pd.DataFrame,
    kb_danji_suc: pd.DataFrame,
    kb_py_suc_final: pd.DataFrame,
    no_danji: pd.DataFrame,
    elapsed_sec: float,
) -> None:
    """최종 결과 요약 로그."""
    total_pyung = len(kb_danji_all)
    total_danji = len(kb_danji_all.drop_duplicates("물건식별자"))
    legacy_pyung = len(kb_r114_map[kb_r114_map["KB단지코드"].notnull()])
    legacy_danji = len(
        kb_r114_map[kb_r114_map["KB단지코드"].notnull()].drop_duplicates("물건식별자")
    )
    new_pyung = len(kb_py_suc_final)
    new_danji = len(kb_py_suc_final.drop_duplicates("물건식별자"))

    pyung_rate = (new_pyung / total_pyung * 100) if total_pyung else 0
    danji_rate = (new_danji / total_danji * 100) if total_danji else 0

    logger.info("=" * 60)
    logger.info("                  KB 매핑 최종 결과 요약")
    logger.info("=" * 60)
    logger.info(f"총 소요 시간            : {elapsed_sec:.2f}s")
    logger.info(f"KB 전체 단지 수         : {total_danji:,}")
    logger.info(f"KB 전체 단지/평형 수    : {total_pyung:,}")
    logger.info(f"기존 수기 매핑 단지     : {legacy_danji:,}")
    logger.info(f"기존 수기 매핑 단지/평형: {legacy_pyung:,}")
    logger.info(
        f"고도화 단지 매핑 성공   : {new_danji:,}"
    )
    logger.info(
        f"고도화 단지/평형 매핑   : {new_pyung:,} ({pyung_rate:.2f}%)"
    )
    logger.info(
        f"고도화 단지 매핑 성공률 : {new_danji:,} / {total_danji:,} ({danji_rate:.2f}%)"
    )
    logger.info(f"미매핑 단지 수          : {len(no_danji):,}")

    # 단지 수 정합성 체크: total = new + no_danji 인지 확인
    diff = total_danji - new_danji - len(no_danji)
    if diff == 0:
        logger.info(
            f"단지 수 정합성 OK       : total({total_danji:,}) "
            f"= new({new_danji:,}) + no({len(no_danji):,})"
        )
    else:
        logger.warning(
            f"단지 수 불일치 경고     : total({total_danji:,}) - "
            f"new({new_danji:,}) - no({len(no_danji):,}) = {diff:,}"
        )
    logger.info("=" * 60)


# =============================================================================
# 8. 메인 파이프라인
# =============================================================================
def main() -> int:
    start = time.time()
    logger.info("########## KB 단지/평형 매핑 작업 시작 ##########")
    try:
        # 1) 데이터 로딩
        p_otel_base, p_otel_merged = load_internal_apt()
        kb_base, kb_merged, kb_pyung = load_kb_apt()
        legacy_map = load_existing_mapping()

        # 2) 번지 클렌징
        kb_base = add_bunji_columns(kb_base)
        p_otel_base = add_bunji_columns(p_otel_base)
        p_otel_base.rename(columns={"오피스텔명": "단지명"}, inplace=True)

        # 3) 조건1 ~ 조건3 단지 매칭
        kb_base = match_by_address(kb_base, p_otel_base)
        kb_step1 = kb_base[kb_base["매칭여부"] == 1].copy()

        kb_step2, remain = match_by_dong_name_hh(kb_base, p_otel_base)
        kb_danji_suc = pd.concat([kb_step1, kb_step2], axis=0, ignore_index=True)

        kb_step3 = match_by_similarity(remain, p_otel_base)
        kb_danji_suc = pd.concat([kb_danji_suc, kb_step3], axis=0, ignore_index=True)

        logger.info(f"단지 매핑 누적 성공: {len(kb_danji_suc):,}")

        # 4) KB 전체 매핑 대상 단지/평형
        kb_danji_all = kb_merged[
            kb_merged["물건식별자"].isin(kb_base["물건식별자"].unique().tolist())
        ].copy()
        kb_danji_all["평형구분"] = kb_danji_all["평형구분"].replace(
            r"^\s*$", np.nan, regex=True
        )

        # 5) 기존 수기 매핑 현황 집계용
        kb_r114_map = pd.merge(
            kb_danji_all,
            legacy_map,
            left_on=["물건식별자", "평형순번"],
            right_on=["KB단지코드", "KB평형코드"],
            how="left",
        )
        logger.info(
            f"KB 전체 단지수: {len(kb_danji_all.drop_duplicates(subset=['물건식별자'])):,}"
        )
        logger.info(
            f"기존 수기 매핑 성공 단지수: "
            f"{len(kb_r114_map[kb_r114_map['KB단지코드'].notnull()].drop_duplicates(subset=['물건식별자'])):,}"
        )
        logger.info(f"고도화 단지 매핑 성공 수: {len(kb_danji_suc):,}")

        # 6) 평형 매핑 0~5단계
        apt_pyung = build_apt_pyung_table(p_otel_base, p_otel_merged)
        kb_danji_final_py = attach_pyung_to_kb(kb_danji_suc, kb_pyung)
        kb_py_suc, _ = run_pyung_mapping(kb_danji_final_py, apt_pyung)

        # 7) 6단계 - 기존 수기 매핑 보강
        suc_6 = apply_legacy_mapping(kb_danji_all, kb_py_suc, legacy_map)

        # 8) 최종 결과
        kb_py_suc_final = build_final_result(kb_py_suc, suc_6)

        # 8-1) p_otelsub 기준 평형타입 확장 → kb_py_suc_final_v1
        kb_py_suc_final_v1 = expand_by_aptsub(kb_py_suc_final, apt_pyung)
        # v1 별도 저장 (CSV + XLSX)
        os.makedirs(OUTPUT_DIR, exist_ok=True)
        #ts_v1 = datetime.now().strftime("%Y%m%d_%H%M%S")

        v1_csv_path = os.path.join(
            OUTPUT_DIR, "otel_mapping_success_v1.csv"
        )
        kb_py_suc_final_v1.to_csv(v1_csv_path, index=False, encoding="utf-8-sig")
        logger.info(
            f"kb_py_suc_final_v1 CSV 저장 : {v1_csv_path} ({len(kb_py_suc_final_v1):,} rows)"
        )

        v1_xlsx_path = os.path.join(
            OUTPUT_DIR, "otel_mapping_success_v1.xlsx"
        )
        try:
            kb_py_suc_final_v1.to_excel(
                v1_xlsx_path, index=False, sheet_name="kb_py_suc_final_v1"
            )
            logger.info(
                f"kb_py_suc_final_v1 XLSX 저장: {v1_xlsx_path} "
                f"({len(kb_py_suc_final_v1):,} rows)"
            )
        except ImportError as e:
            logger.warning(
                f"XLSX 저장 실패 - openpyxl 미설치: {e}\n"
                f"  설치: pip install openpyxl"
            )
        except Exception as e:
            logger.error(f"XLSX 저장 중 오류: {e}")
            logger.debug(traceback.format_exc())

        # 9) 미매핑 단지 추출
        mapped_danji_ids = set(kb_py_suc_final["물건식별자"].dropna().unique())

        no_danji = (
            kb_danji_all[~kb_danji_all["물건식별자"].isin(mapped_danji_ids)]
            [["물건식별자", "시도명", "시군구명", "구명", "읍면동명", "리명",
              "번지", "기타번지", "단지명", "총세대수"]]
            .drop_duplicates("물건식별자")
            .reset_index(drop=True)
        )

        # 10) 결과 저장 + 최종 요약 로그
        save_outputs(kb_py_suc_final, no_danji)
        log_final_summary(
            kb_danji_all,
            kb_r114_map,
            kb_danji_suc,
            kb_py_suc_final,
            no_danji,
            elapsed_sec=time.time() - start,
        )
        logger.info("########## 오피스텔 단지/평형 매핑 작업 정상 종료 ##########")
        return 0

    except Exception as e:
        logger.critical(f"[FATAL] 작업 중단: {e}")
        logger.critical(traceback.format_exc())
        logger.info("########## 오피스텔 단지/평형 매핑 작업 비정상 종료 ##########")
        return 1


if __name__ == "__main__":
    _exit_code = main()
    # 대화형(Spyder/IPython)이면 종료코드만 출력, 일반 실행이면 sys.exit
    if hasattr(sys, "ps1") or "SPYDER_ARGS" in os.environ or sys.flags.interactive:
        print(f"[종료코드] {_exit_code} (0=정상, 1=비정상)")
    else:
        sys.exit(_exit_code)
