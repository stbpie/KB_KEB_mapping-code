# -*- coding: utf-8 -*-
"""
한국감정원(REB) 단지/평형 매핑 운영 스크립트
==============================================
- 한국감정원(REB) 단지/평형 코드를 자사 114 단지/평형 코드와 자동 매핑한다.
- 단지 매핑 3단계
   1차: 법정동코드 + 번지(지번)
   2차: 법정동코드 + 아파트명 + 총세대수
   3차: 법정동코드 내 단지명 유사도
- 평형 매핑 3단계
   1차  : 아파트코드 + 평형 + 평형타입
   1.5차: 아파트코드 + 전용면적 + 공용면적 (114 unique key)
   2차  : 아파트코드 + 전용면적 (114 unique key, 정확 → ±0.01 → ±0.02)
- 신규 매핑(new) 우선 + 기존 수기 매핑(old) 보완 = final_map
- 최종 산출: 미매핑 단지 리스트 + NEW/OLD 통합 최종 매핑테이블 (엑셀)

Author : USER
Created: 2026-04-22
Refactored for production: 2026-05-21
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
from rapidfuzz import process, fuzz


# =============================================================================
# 0. 환경 설정 (Config) - 아래 값들만 본인 환경에 맞게 수정하세요
# =============================================================================

# -----------------------------------------------------------------------------
# DB 접속 정보
# -----------------------------------------------------------------------------
DB_USER = "wjd2165_dev"
DB_PASSWORD = "K5jqKGWFZAg2RvT"

# 자사(intra) DB - p_apt, p_aptsub
DB_INTRA = {
    "host": "218.237.65.225",
    "port": 3306,
    "user": DB_USER,
    "password": DB_PASSWORD,
    "database": "moduintra",
    "connect_timeout": 30,
}

# WWW DB - 한국감정원_APT/ADDR/PYN, 주소정보_법정동코드, 한국감정원_R114_기본정보매핑
DB_WWW = {
    "host": "218.237.65.224",
    "port": 3306,
    "user": DB_USER,
    "password": DB_PASSWORD,
    "database": "moduintra",
    "connect_timeout": 30,
}

# -----------------------------------------------------------------------------
# 로그/결과 파일 저장 경로 - 원하는 로컬 경로로 수정하세요
# -----------------------------------------------------------------------------
LOG_DIR = r"C:\Users\USER\Desktop\jw\KB,REB매핑"
OUTPUT_DIR = r"C:\Users\USER\Desktop\jw\KB,REB매핑"
DATA_DIR = r"C:\Users\USER\Desktop\jw\KB,REB매핑\result"   # pjb_all.csv, result.csv 위치
                                  # 표제부_주용도추출.py의 DATA_DIR과 동일하게 맞춰주세요

# -----------------------------------------------------------------------------
# 매칭 옵션
# -----------------------------------------------------------------------------
SIMILARITY_THRESHOLD = 80   # 단지명 유사도 매칭 임계치 (0~100)
SIMILARITY_MARGIN = 5       # 1,2위 점수차가 이 값 미만이면 모호 매칭으로 제외
DB_MAX_RETRIES = 3
DB_RETRY_BACKOFF_SEC = 5


# =============================================================================
# 1. 로깅 설정
# =============================================================================
def setup_logger(name: str = "reb_mapping") -> logging.Logger:
    """파일 + 콘솔 동시 로깅 설정. (Spyder 재실행 시 핸들러 재설정)"""
    os.makedirs(LOG_DIR, exist_ok=True)
    logger = logging.getLogger(name)
    logger.setLevel(logging.INFO)

    # 재실행 시 기존 핸들러 제거 → 매번 새 로그 파일 생성
    for h in list(logger.handlers):
        logger.removeHandler(h)
        try:
            h.close()
        except Exception:
            pass

    log_filename = os.path.join(
        LOG_DIR, f"reb_mapping_{datetime.now().strftime('%Y%m%d_%H%M%S')}.log"
    )
    fmt = logging.Formatter(
        fmt="[%(asctime)s] [%(levelname)s] %(message)s",
        datefmt="%Y-%m-%d %H:%M:%S",
    )
    fh = logging.FileHandler(log_filename, encoding="utf-8", delay=False)
    fh.setLevel(logging.INFO)
    fh.setFormatter(fmt)
    sh = logging.StreamHandler(sys.stdout)
    sh.setLevel(logging.INFO)
    sh.setFormatter(fmt)
    logger.addHandler(fh)
    logger.addHandler(sh)
    logger.propagate = False

    logger.info(f"로그 파일 경로: {log_filename}")
    for h in logger.handlers:
        try:
            h.flush()
        except Exception:
            pass
    return logger


logger = setup_logger()


# =============================================================================
# 2. DB 유틸리티
# =============================================================================
@contextmanager
def db_connection(config: dict):
    """DB 연결 context manager - 자동 재시도 + 안전 종료."""
    import pymysql

    conn = None
    last_err: Optional[Exception] = None
    for attempt in range(1, DB_MAX_RETRIES + 1):
        try:
            conn = pymysql.connect(**config)
            logger.info(
                f"DB 연결 성공: {config['host']}:{config['port']}/"
                f"{config['database']} (시도 {attempt})"
            )
            break
        except Exception as e:
            last_err = e
            logger.warning(f"DB 연결 실패 ({attempt}/{DB_MAX_RETRIES}): {e}")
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
            logger.warning(f"DB 연결 종료 중 예외: {e}")


def fetch_dataframe(config: dict, query: str, label: str) -> pd.DataFrame:
    """쿼리 결과를 DataFrame으로 반환."""
    logger.info(f"[{label}] 쿼리 실행 시작")
    t0 = time.time()
    try:
        with db_connection(config) as conn:
            with conn.cursor() as cursor:
                cursor.execute(query)
                rows = cursor.fetchall()
                cols = [c[0] for c in cursor.description]
                df = pd.DataFrame.from_records(rows, columns=cols)
        logger.info(f"[{label}] 완료: {len(df):,} rows, {time.time()-t0:.2f}s")
        if df.empty:
            logger.warning(f"[{label}] 결과가 비어있습니다.")
        return df
    except Exception as e:
        logger.error(f"[{label}] 쿼리 실패: {e}")
        logger.debug(traceback.format_exc())
        raise


# =============================================================================
# 3. 번지 클렌징 유틸
# =============================================================================
def clean_bunji(x: Any) -> Optional[str]:
    """번지 문자열 정규화 (산X-Y 추출, '외 N필지' 제거)."""
    if pd.isna(x):
        return None
    s = str(x)
    s = re.sub(r"외.*", "", s)
    matches = re.findall(r"산?\d+(?:-\d+)?", s)
    if not matches:
        return None
    return ",".join(dict.fromkeys(matches))


def merge_bunji(row: pd.Series) -> Optional[str]:
    """번지_clean + 기타번지_clean 을 하나로 통합."""
    vals = []
    for col in ("번지_clean", "기타번지_clean"):
        v = row.get(col)
        if pd.notna(v):
            vals.extend(str(v).split(","))
    if not vals:
        return None
    return ",".join(dict.fromkeys(vals))


# =============================================================================
# 4. 데이터 로딩
# =============================================================================
def load_internal_apt() -> pd.DataFrame:
    """자사 114 단지+평형(p_apt + p_aptsub) 로드 및 merge."""
    logger.info("===== STEP 1: 자사 114(p_apt, p_aptsub) 로딩 =====")
    p_apt = fetch_dataframe(DB_INTRA, "SELECT * FROM moduintra.p_apt;", "p_apt")
    p_aptsub = fetch_dataframe(
        DB_INTRA, "SELECT * FROM moduintra.p_aptsub;", "p_aptsub"
    )
    if p_apt.empty or p_aptsub.empty:
        raise ValueError("자사 114 단지/평형 정보가 비어있습니다.")
    merged = p_apt.merge(p_aptsub, on="아파트코드", how="left")
    logger.info(f"p_apt + p_aptsub merge: {len(merged):,} rows")
    return merged


def load_reb_data() -> pd.DataFrame:
    """한국감정원 APT + ADDR + PYN 3개 테이블 로드 및 merge."""
    logger.info("===== STEP 2: 한국감정원(APT/ADDR/PYN) 로딩 =====")
    reb_apt = fetch_dataframe(
        DB_WWW, "SELECT * FROM moduwww.한국감정원_APT;", "한국감정원_APT"
    )
    reb_addr = fetch_dataframe(
        DB_WWW, "SELECT * FROM moduwww.한국감정원_ADDR;", "한국감정원_ADDR"
    )
    reb_pyn = fetch_dataframe(
        DB_WWW, "SELECT * FROM moduwww.한국감정원_PYN;", "한국감정원_PYN"
    )
    if reb_apt.empty or reb_addr.empty or reb_pyn.empty:
        raise ValueError("한국감정원 데이터가 비어있습니다.")

    # APT + ADDR
    reb_merged = pd.merge(
        reb_apt, reb_addr, how="inner",
        left_on=["시도코드", "시군구코드", "구코드", "동코드", "리코드"],
        right_on=["시도코드", "시군구코드", "구코드", "읍면동코드", "리코드"],
    )
    # + PYN
    reb_merged2 = pd.merge(reb_merged, reb_pyn, how="inner", on="단지코드")
    logger.info(f"감정원 APT+ADDR+PYN merge: {len(reb_merged2):,} rows")
    return reb_merged2


def load_legal_dong_code() -> pd.DataFrame:
    """주소정보_법정동코드 로드."""
    logger.info("===== STEP 3: 주소정보_법정동코드 로딩 =====")
    df = fetch_dataframe(
        DB_WWW, "SELECT * FROM moduwww.주소정보_법정동코드;", "주소정보_법정동코드"
    )
    if df.empty:
        raise ValueError("주소정보_법정동코드 테이블이 비어있습니다.")
    df = df.rename(columns={"상세리": "주소상세"})
    return df


def load_legacy_mapping() -> pd.DataFrame:
    """기존 수기 매핑 테이블 (한국감정원_R114_기본정보매핑) 로드."""
    logger.info("===== STEP 4: 기존 수기 매핑(한국감정원_R114_기본정보매핑) 로딩 =====")
    df = fetch_dataframe(
        DB_INTRA,
        "SELECT * FROM moduwww.한국감정원_R114_기본정보매핑;",
        "한국감정원_R114_기본정보매핑",
    )
    if df.empty:
        logger.warning("기존 매핑 테이블이 비어있습니다.")
    return df


# =============================================================================
# 5. 전처리 - 자사 114 / 감정원 데이터
# =============================================================================
APT_COLS = [
    "아파트코드", "평형", "평형타입", "아파트명", "총세대수", "세대수", "분양세대수",
    "도시", "구시군", "구", "읍면동", "주소상세", "번지", "토지총면적", "연면적",
    "건축면적", "면적분포", "세대별전용면적", "주택형", "세대별주거공용면적",
    "세대별기타공용면적", "기타공부면적", "기타번지",
]

REB_COLS = [
    "단지코드", "평코드", "시도명", "시군구명", "구명", "읍면동명", "리명", "번지",
    "단지명", "평형", "평타입", "시도코드", "시군구코드", "구코드", "동코드", "리코드",
    "면적", "공용면적", "전용면적", "대지면적", "세대수", "평형별세대수",
]


def prepare_internal_apt(
    p_apt_merged: pd.DataFrame, legal_dong: pd.DataFrame
) -> pd.DataFrame:
    """자사 114 데이터: 필요 컬럼 선택 + 법정동코드 매핑 + 번지 클렌징."""
    logger.info("===== STEP 5: 자사 114 전처리 (법정동코드 매핑 + 번지 클렌징) =====")
    try:
        df = p_apt_merged[[c for c in APT_COLS if c in p_apt_merged.columns]].copy()
        df = df.drop_duplicates(subset=["아파트코드"])

        # 주소 키 정규화
        addr_cols = ["도시", "구시군", "구", "읍면동", "주소상세"]
        for c in addr_cols:
            df[c] = df[c].fillna("").astype(str).str.strip()
            legal_dong[c] = legal_dong[c].fillna("").astype(str).str.strip()

        # 같은 주소키에 법정동코드 중복 시 1건만
        addr_code_map = (
            legal_dong[addr_cols + ["법정동코드"]]
            .dropna(subset=["법정동코드"])
            .drop_duplicates(subset=addr_cols, keep="first")
        )
        df = df.merge(addr_code_map, how="left", on=addr_cols)

        # 번지 클렌징
        df["번지_clean"] = df["번지"].apply(clean_bunji)
        df["기타번지_clean"] = df["기타번지"].apply(clean_bunji)
        df["번지_통합"] = df.apply(merge_bunji, axis=1)

        logger.info(f"자사 114 단지 유니크 수: {len(df):,}")
        return df
    except Exception as e:
        logger.error(f"자사 114 전처리 오류: {e}")
        logger.debug(traceback.format_exc())
        raise


def prepare_reb_danji(reb_merged2: pd.DataFrame) -> pd.DataFrame:
    """감정원 데이터: 단지 매핑용 전처리 (도시형 제외, 법정동코드 생성, 단지 dedup)."""
    logger.info("===== STEP 6: 감정원 단지 데이터 전처리 =====")
    try:
        df = reb_merged2[[c for c in REB_COLS if c in reb_merged2.columns]].copy()

        # 도시형 생활주택 제외
        before = len(df)
        df = df[~df["단지명"].fillna("").str.contains("도시형")]
        logger.info(f"도시형 제외: {before:,} → {len(df):,}")

        # 평형별세대수 합으로 단지 총세대수 계산
        df = df.rename(columns={"세대수": "총세대수"})
        df["총세대수"] = df.groupby("단지코드")["평형별세대수"].transform("sum")

        # 감정원 법정동코드 생성
        df["법정동코드"] = (
            df["시도코드"].fillna("").astype(str)
            + df["시군구코드"].fillna("").astype(str)
            + df["구코드"].fillna("").astype(str)
            + df["동코드"].fillna("").astype(str)
            + df["리코드"].fillna("").astype(str).str.zfill(2)
        ).str.strip()

        # 단지코드 기준 중복 제거 (단지 매핑용)
        df = df.drop_duplicates(subset=["단지코드"])
        df["번지_clean"] = df["번지"].apply(clean_bunji)

        logger.info(f"감정원 단지 유니크 수: {len(df):,}")
        return df
    except Exception as e:
        logger.error(f"감정원 단지 전처리 오류: {e}")
        logger.debug(traceback.format_exc())
        raise


# =============================================================================
# 6. 단지 매칭 (1~3차)
# =============================================================================
def match_danji_by_address(
    reb_danji: pd.DataFrame, apt_df: pd.DataFrame
) -> pd.DataFrame:
    """1차: 법정동코드 + 번지(지번) 기반 매칭."""
    logger.info("===== STEP 7-1: [1차] 법정동코드+번지 매칭 =====")
    try:
        # 자사 번지_통합 을 explode → (법정동코드, 번지) → 아파트코드 dict
        apt_exp = (
            apt_df.assign(번지_split=apt_df["번지_통합"].str.split(","))
            .explode("번지_split")
        )
        apt_exp["번지_split"] = apt_exp["번지_split"].str.strip()
        apt_key_dict = dict(
            zip(
                zip(apt_exp["법정동코드"], apt_exp["번지_split"]),
                apt_exp["아파트코드"],
            )
        )

        def check_match(row):
            if pd.isna(row["번지_clean"]):
                return pd.Series([0, None])
            for b in [b.strip() for b in str(row["번지_clean"]).split(",")]:
                key = (row["법정동코드"], b)
                if key in apt_key_dict:
                    return pd.Series([1, apt_key_dict[key]])
            return pd.Series([0, None])

        reb_danji[["매칭여부", "아파트코드"]] = reb_danji.apply(
            check_match, axis=1
        )
        success = int(reb_danji["매칭여부"].sum())
        logger.info(f"[1차] 번지 매칭 성공: {success:,} / {len(reb_danji):,}")
        return reb_danji
    except Exception as e:
        logger.error(f"[1차] 번지 매칭 오류: {e}")
        logger.debug(traceback.format_exc())
        raise


def match_danji_by_name(
    reb_danji: pd.DataFrame, apt_df: pd.DataFrame
) -> pd.DataFrame:
    """2차: 법정동코드 + 아파트명 + 총세대수 (유일 후보만)."""
    logger.info("===== STEP 7-2: [2차] 법정동코드+아파트명+총세대수 매칭 =====")
    try:
        # reb_danji 의 '단지명' → '아파트명' 으로 통일
        if "아파트명" not in reb_danji.columns and "단지명" in reb_danji.columns:
            reb_danji = reb_danji.rename(columns={"단지명": "아파트명"})

        remain = reb_danji[reb_danji["매칭여부"] == 0].copy().reset_index(drop=True)
        if remain.empty:
            logger.info("[2차] 대상 없음")
            return reb_danji

        match_keys = ["법정동코드", "아파트명", "총세대수"]

        apt_name_map = (
            apt_df[match_keys + ["아파트코드"]]
            .query("법정동코드 != '' and 아파트명 != ''")
            .dropna(subset=["아파트코드"])
            .drop_duplicates()
        )
        # 키별 후보 수 (유일 후보만 허용)
        cand_cnt = (
            apt_name_map.groupby(match_keys, dropna=False)["아파트코드"]
            .nunique()
            .reset_index(name="후보수")
        )

        remain["총세대수"] = remain["총세대수"].astype("float64")
        remain = remain.merge(cand_cnt, how="left", on=match_keys)
        remain = remain.merge(
            apt_name_map, how="left", on=match_keys, suffixes=("", "_114")
        )

        exact_mask = (
            remain["아파트코드_114"].notna() & (remain["후보수"] == 1)
        )
        # 원본 reb_danji 에 반영
        #ok_idx = remain[exact_mask].index
        # remain 은 reset_index 했으므로 단지코드로 매칭
        ok_codes = remain.loc[exact_mask, ["단지코드", "아파트코드_114"]]
        code_to_apt = dict(
            zip(ok_codes["단지코드"], ok_codes["아파트코드_114"])
        )
        sel = reb_danji["단지코드"].isin(code_to_apt.keys()) & (
            reb_danji["매칭여부"] == 0
        )
        reb_danji.loc[sel, "아파트코드"] = reb_danji.loc[sel, "단지코드"].map(
            code_to_apt
        )
        reb_danji.loc[sel, "매칭여부"] = 1
        reb_danji.loc[sel, "매핑방식"] = "법정동코드+아파트명+총세대수"
        logger.info(f"[2차] 이름+세대수 매칭 성공: {int(sel.sum()):,}")
        return reb_danji
    except Exception as e:
        logger.error(f"[2차] 이름 매칭 오류: {e}")
        logger.debug(traceback.format_exc())
        raise


def match_danji_by_similarity(
    reb_danji: pd.DataFrame,
    apt_df: pd.DataFrame,
    threshold: int = SIMILARITY_THRESHOLD,
    margin: int = SIMILARITY_MARGIN,
) -> pd.DataFrame:
    """3차: 법정동코드 내 단지명 유사도 (rapidfuzz)."""
    logger.info(
        f"===== STEP 7-3: [3차] 단지명 유사도 매칭 (threshold={threshold}) ====="
    )
    try:
        remain = reb_danji[reb_danji["매칭여부"] == 0].copy()
        if remain.empty:
            logger.info("[3차] 대상 없음")
            return reb_danji

        # 자사 후보 풀 (같은 법정동코드 내에서만 비교)
        apt_pool = apt_df[["법정동코드", "아파트코드", "아파트명"]].copy()
        apt_pool["법정동코드"] = (
            apt_pool["법정동코드"].fillna("").astype(str).str.strip()
        )
        apt_pool["아파트명"] = (
            apt_pool["아파트명"].fillna("").astype(str).str.strip()
        )
        apt_pool = (
            apt_pool.query("법정동코드 != '' and 아파트명 != ''")
            .dropna(subset=["아파트코드"])
            .drop_duplicates(subset=["법정동코드", "아파트코드", "아파트명"])
        )
        grp = apt_pool.groupby("법정동코드", dropna=False)

        def fuzzy_one(row):
            key = row["법정동코드"]
            q = str(row["아파트명"]) if pd.notna(row["아파트명"]) else ""
            if key not in grp.groups or q.strip() == "":
                return pd.Series([None, None])
            cand = grp.get_group(key).reset_index(drop=True)
            choices = cand["아파트명"].tolist()
            all_m = process.extract(q, choices, scorer=fuzz.WRatio, limit=None)
            if not all_m:
                return pd.Series([None, None])
            similar = [m for m in all_m if m[1] >= threshold]
            # 유사 후보가 정확히 1개일 때만 채택 (모호 매칭 제외)
            if len(similar) != 1:
                return pd.Series([None, None])
            matched_name, score, idx = similar[0]
            return pd.Series([cand.iloc[idx]["아파트코드"], score])

        remain[["아파트코드_유사", "매칭점수"]] = remain.apply(
            fuzzy_one, axis=1
        )
        ok = remain[remain["아파트코드_유사"].notna()]
        code_to_apt = dict(zip(ok["단지코드"], ok["아파트코드_유사"]))
        code_to_score = dict(zip(ok["단지코드"], ok["매칭점수"]))

        sel = reb_danji["단지코드"].isin(code_to_apt.keys()) & (
            reb_danji["매칭여부"] == 0
        )
        reb_danji.loc[sel, "아파트코드"] = reb_danji.loc[sel, "단지코드"].map(
            code_to_apt
        )
        reb_danji.loc[sel, "매칭여부"] = 1
        reb_danji.loc[sel, "매핑방식"] = "유사일치_rapidfuzz"
        reb_danji.loc[sel, "매칭점수"] = reb_danji.loc[sel, "단지코드"].map(
            code_to_score
        )
        logger.info(f"[3차] 유사도 매칭 성공: {int(sel.sum()):,}")
        return reb_danji
    except Exception as e:
        logger.error(f"[3차] 유사도 매칭 오류: {e}")
        logger.debug(traceback.format_exc())
        raise


# =============================================================================
# 7. 평형 매핑 준비 + 1~2차
# =============================================================================
def build_pyung_tables(
    p_apt_merged: pd.DataFrame,
    reb_merged2: pd.DataFrame,
    reb_danji_matched: pd.DataFrame,
) -> Tuple[pd.DataFrame, pd.DataFrame]:
    """평형 매핑용 자사/감정원 테이블 준비.

    Returns
    -------
    apt_pyung : 자사 평형 테이블 (apt_cols 기반, 비교 컬럼 추가)
    reb_pyung : 감정원 평형 테이블 (단지 매핑 성공분만, 아파트코드 부착)
    """
    logger.info("===== STEP 8: 평형 매핑 테이블 준비 =====")
    try:
        apt_pyung = p_apt_merged[
            [c for c in APT_COLS if c in p_apt_merged.columns]
        ].copy()
        reb_pyung = reb_merged2[
            [c for c in REB_COLS if c in reb_merged2.columns]
        ].copy()

        # 단지 매핑 성공 결과 → 단지코드별 아파트코드
        danji_code_map = (
            reb_danji_matched[reb_danji_matched["매칭여부"] == 1][
                ["단지코드", "아파트코드"]
            ]
            .dropna(subset=["단지코드", "아파트코드"])
            .drop_duplicates(subset=["단지코드"], keep="first")
        )
        danji_code_map["단지코드"] = danji_code_map["단지코드"].astype("Int64")
        reb_pyung["단지코드"] = reb_pyung["단지코드"].astype("Int64")
        reb_pyung = reb_pyung.merge(danji_code_map, on="단지코드", how="left")

        # 단지 매핑 성공건만 평형 매핑 대상
        reb_pyung = reb_pyung[reb_pyung["아파트코드"].notna()].copy()

        # 컬럼 보정
        if "평형타입" not in reb_pyung.columns and "평타입" in reb_pyung.columns:
            reb_pyung["평형타입"] = reb_pyung["평타입"]
        if "전용면적" not in apt_pyung.columns and "세대별전용면적" in apt_pyung.columns:
            apt_pyung["전용면적"] = apt_pyung["세대별전용면적"]
        if "전용면적" not in reb_pyung.columns and "면적" in reb_pyung.columns:
            reb_pyung["전용면적"] = reb_pyung["면적"]

        # 비교용 키 정규화
        for df in (apt_pyung, reb_pyung):
            df["아파트코드"] = df["아파트코드"].fillna("").astype(str).str.strip()
            df["평형"] = pd.to_numeric(df["평형"], errors="coerce")
            df["평형타입"] = (
                df["평형타입"].fillna("").astype(str).str.strip().str.upper()
            )
            df["전용면적"] = pd.to_numeric(df["전용면적"], errors="coerce")

        logger.info(f"평형 매핑 대상(REB): {len(reb_pyung):,}")
        return apt_pyung, reb_pyung
    except Exception as e:
        logger.error(f"평형 매핑 테이블 준비 오류: {e}")
        logger.debug(traceback.format_exc())
        raise


def run_pyung_mapping(
    apt_pyung: pd.DataFrame, reb_pyung: pd.DataFrame
) -> Tuple[pd.DataFrame, pd.DataFrame, pd.DataFrame]:
    """평형 매핑 1차 / 1.5차 / 2차 실행.

    Returns (step1_df, step15_df, step2_df) - 각 단계별 매핑여부 컬럼 포함.
    """
    logger.info("===== STEP 9: 평형 매핑 (1차/1.5차/2차) =====")
    try:
        # -- 1차: 아파트코드 + 평형 + 평형타입 --------------------------------
        key1 = ["아파트코드", "평형", "평형타입"]
        apt_key1 = (
            apt_pyung[key1]
            .query("아파트코드 != '' and 평형타입 != ''")
            .dropna(subset=["평형"])
            .drop_duplicates()
        )
        apt_key1_set = set(map(tuple, apt_key1[key1].to_numpy()))
        reb_step1 = reb_pyung.copy()
        reb_step1["매핑여부1"] = (
            reb_step1[key1]
            .apply(
                lambda x: (x["아파트코드"], x["평형"], x["평형타입"]) in apt_key1_set,
                axis=1,
            )
            .astype(int)
        )
        logger.info(
            f"[1차] 아파트코드+평형+평형타입 성공: "
            f"{int((reb_step1['매핑여부1'] == 1).sum()):,} / 실패: "
            f"{int((reb_step1['매핑여부1'] == 0).sum()):,}"
        )

        # -- 1.5차: 아파트코드 + 전용면적 + 공용면적 (114 unique key) ---------
        reb_step15 = reb_step1[reb_step1["매핑여부1"] == 0].copy()
        if "세대별기타공용면적" not in apt_pyung.columns:
            raise ValueError("apt_pyung 에 '세대별기타공용면적' 컬럼이 없습니다.")

        apt_pyung["전용면적_num"] = pd.to_numeric(
            apt_pyung["전용면적"], errors="coerce"
        )
        apt_pyung["공용면적_num"] = pd.to_numeric(
            apt_pyung["세대별기타공용면적"], errors="coerce"
        )
        apt_pyung["전용_cmp"] = apt_pyung["전용면적_num"].round(2)
        apt_pyung["공용_cmp"] = apt_pyung["공용면적_num"].round(2)

        reb_step15["전용면적_num"] = pd.to_numeric(
            reb_step15["전용면적"], errors="coerce"
        )
        reb_step15["공용면적_num"] = pd.to_numeric(
            reb_step15["공용면적"], errors="coerce"
        )
        # 운영 기준: REB*100 / 114 그대로
        reb_step15["전용_cmp"] = (reb_step15["전용면적_num"] * 100).round(2)
        reb_step15["공용_cmp"] = (reb_step15["공용면적_num"] * 100).round(2)

        key3 = ["아파트코드", "전용_cmp", "공용_cmp"]
        apt_key3_cnt = (
            apt_pyung[key3]
            .query("아파트코드 != ''")
            .dropna(subset=["전용_cmp", "공용_cmp"])
            .value_counts()
            .reset_index(name="cnt")
        )
        apt_key3_uniq = set(
            map(tuple, apt_key3_cnt[apt_key3_cnt["cnt"] == 1][key3].to_numpy())
        )
        reb_step15["매핑여부1_5"] = (
            reb_step15[key3]
            .apply(
                lambda x: (x["아파트코드"], x["전용_cmp"], x["공용_cmp"]) in apt_key3_uniq,
                axis=1,
            )
            .astype(int)
        )
        reb_step15["매핑방식1_5"] = ""
        reb_step15.loc[reb_step15["매핑여부1_5"] == 1, "매핑방식1_5"] = (
            "아파트코드+전용면적+공용면적(unique key)"
        )
        logger.info(
            f"[1.5차] 아파트코드+전용+공용 성공: "
            f"{int((reb_step15['매핑여부1_5'] == 1).sum()):,} / 실패: "
            f"{int((reb_step15['매핑여부1_5'] == 0).sum()):,}"
        )

        # -- 2차: 아파트코드 + 전용면적 (114 unique key, 정확 → ±0.01 → ±0.02) --
        reb_step2 = reb_step15[reb_step15["매핑여부1_5"] == 0].copy()
        apt_pyung["area_cmp"] = pd.to_numeric(
            apt_pyung["전용면적"], errors="coerce"
        ).round(2)
        reb_step2["area_cmp"] = (
            pd.to_numeric(reb_step2["전용면적"], errors="coerce") * 100
        ).round(2)

        apt_key2_cnt = (
            apt_pyung[["아파트코드", "area_cmp"]]
            .query("아파트코드 != ''")
            .dropna(subset=["area_cmp"])
            .value_counts()
            .reset_index(name="cnt")
        )
        apt_key2_uniq_df = apt_key2_cnt[apt_key2_cnt["cnt"] == 1][
            ["아파트코드", "area_cmp"]
        ].copy()
        apt_key2_uniq_set = set(
            map(tuple, apt_key2_uniq_df[["아파트코드", "area_cmp"]].to_numpy())
        )

        # 정확일치
        reb_step2["매핑여부2"] = (
            reb_step2[["아파트코드", "area_cmp"]]
            .apply(
                lambda x: (x["아파트코드"], x["area_cmp"]) in apt_key2_uniq_set,
                axis=1,
            )
            .astype(int)
        )
        reb_step2["매핑방식2"] = ""
        reb_step2["매핑오차"] = np.nan
        reb_step2.loc[reb_step2["매핑여부2"] == 1, "매핑방식2"] = (
            "정확일치(unique key)"
        )
        reb_step2.loc[reb_step2["매핑여부2"] == 1, "매핑오차"] = 0.0

        # 오차허용 ±0.01, ±0.02
        for tol in (0.01, 0.02):
            remain = reb_step2[
                (reb_step2["매핑여부2"] == 0)
                & (reb_step2["아파트코드"] != "")
                & (reb_step2["area_cmp"].notna())
            ][["아파트코드", "area_cmp"]].copy()
            if remain.empty:
                continue
            remain = remain.reset_index().rename(columns={"index": "reb_idx"})
            cand = remain.merge(
                apt_key2_uniq_df, on="아파트코드", how="left",
                suffixes=("_reb", "_apt"),
            )
            cand["abs_diff"] = (
                cand["area_cmp_reb"] - cand["area_cmp_apt"]
            ).abs()
            cand = cand[cand["abs_diff"] <= tol]
            if cand.empty:
                continue
            best = (
                cand.sort_values(["reb_idx", "abs_diff"])
                .drop_duplicates(subset=["reb_idx"], keep="first")
            )
            idx = best["reb_idx"].values
            reb_step2.loc[idx, "매핑여부2"] = 1
            reb_step2.loc[idx, "매핑오차"] = best["abs_diff"].values
            reb_step2.loc[idx, "매핑방식2"] = (
                f"허용오차±{tol}(unique key)"
            )

        logger.info(
            f"[2차] 아파트코드+전용면적 성공: "
            f"{int((reb_step2['매핑여부2'] == 1).sum()):,} / 실패: "
            f"{int((reb_step2['매핑여부2'] == 0).sum()):,}"
        )
        for label in (
            "정확일치(unique key)",
            "허용오차±0.01(unique key)",
            "허용오차±0.02(unique key)",
        ):
            logger.info(
                f"  - {label}: "
                f"{int((reb_step2['매핑방식2'] == label).sum()):,}"
            )
        return reb_step1, reb_step15, reb_step2
    except Exception as e:
        logger.error(f"평형 매핑 오류: {e}")
        logger.debug(traceback.format_exc())
        raise


# =============================================================================
# 8. 결과 통합 - final_map (new 우선 + old 보완)
# =============================================================================
def build_final_map(
    reb_merged2: pd.DataFrame,
    legacy_map: pd.DataFrame,
    reb_step1: pd.DataFrame,
    reb_step15: pd.DataFrame,
    reb_step2: pd.DataFrame,
) -> pd.DataFrame:
    """신규 매핑(new) 우선 + 기존 매핑(old) 보완 = final_map (단지평형 단위)."""
    logger.info("===== STEP 10: final_map 생성 (new 우선 + old 보완) =====")
    try:
        reb_all = reb_merged2.copy()
        old_map = legacy_map.copy()
        for df in (reb_all, old_map):
            df["단지코드"] = pd.to_numeric(
                df["단지코드"], errors="coerce"
            ).astype("Int64")
            df["평코드"] = pd.to_numeric(
                df["평코드"], errors="coerce"
            ).astype("Int64")

        # new 매핑 키 (각 단계 성공분)
        def _keys(df, flag_col):
            d = df.loc[df[flag_col] == 1].copy()
            d = d.loc[:, ~d.columns.duplicated()]
            d["단지코드"] = pd.to_numeric(
                d["단지코드"], errors="coerce"
            ).astype("Int64")
            d["평코드"] = pd.to_numeric(
                d["평코드"], errors="coerce"
            ).astype("Int64")
            return d[["단지코드", "평코드"]]

        new_keys = (
            pd.concat(
                [
                    _keys(reb_step1, "매핑여부1"),
                    _keys(reb_step15, "매핑여부1_5"),
                    _keys(reb_step2, "매핑여부2"),
                ],
                ignore_index=True,
            )
            .dropna()
            .drop_duplicates()
        )
        new_keys["매핑출처"] = "new"

        # REB 전체 단지평형 모수
        reb_unit_keys = (
            reb_all[["단지코드", "평코드"]].dropna().drop_duplicates()
        )
        old_keys = old_map[["단지코드", "평코드"]].dropna().drop_duplicates()

        # new 먼저 매핑
        tmp = reb_unit_keys.merge(new_keys, on=["단지코드", "평코드"], how="left")
        # new 실패분에 old 보완
        new_fail = tmp[tmp["매핑출처"].isna()][["단지코드", "평코드"]].copy()
        old_hit = new_fail.merge(
            old_keys, on=["단지코드", "평코드"], how="inner"
        ).drop_duplicates()
        old_hit["매핑출처"] = "old"

        final_map = pd.concat(
            [
                tmp[tmp["매핑출처"].notna()][["단지코드", "평코드", "매핑출처"]],
                old_hit[["단지코드", "평코드", "매핑출처"]],
            ],
            ignore_index=True,
        ).drop_duplicates(subset=["단지코드", "평코드"], keep="first")

        # old 상세 컬럼 부착
        old_detail = (
            old_map[
                ["단지코드", "평코드", "r114_기본정보코드", "r114_평형", "r114_평형타입"]
            ]
            .dropna(subset=["단지코드", "평코드"])
            .drop_duplicates(subset=["단지코드", "평코드"], keep="first")
        )
        final_map = final_map.merge(
            old_detail, on=["단지코드", "평코드"], how="left"
        )

        new_cnt = int((final_map["매핑출처"] == "new").sum())
        old_cnt = int((final_map["매핑출처"] == "old").sum())
        logger.info(
            f"final_map - 신규(new): {new_cnt:,} / 기존보완(old): {old_cnt:,} "
            f"/ 합계: {len(final_map):,}"
        )
        logger.info(
            f"REB 전체 단지평형: {len(reb_unit_keys):,} / "
            f"미매핑: {len(reb_unit_keys) - len(final_map):,}"
        )
        return final_map
    except Exception as e:
        logger.error(f"final_map 생성 오류: {e}")
        logger.debug(traceback.format_exc())
        raise


# =============================================================================
# 9. 미매핑 단지 리스트 + 최종 스키마 변환
# =============================================================================
def build_unmapped_danji(
    reb_merged2: pd.DataFrame, final_map: pd.DataFrame
) -> pd.DataFrame:
    """최종 미매핑 단지 리스트 (REB 전체 단지 - final_map 매핑 단지) + PNU 생성."""
    logger.info("===== STEP 11: 최종 미매핑 단지 리스트 생성 =====")
    try:
        reb_all_danji = reb_merged2[["단지코드"]].copy()
        reb_all_danji["단지코드"] = pd.to_numeric(
            reb_all_danji["단지코드"], errors="coerce"
        ).astype("Int64")
        reb_all_danji = reb_all_danji.dropna().drop_duplicates()

        fm_danji = final_map[["단지코드"]].copy()
        fm_danji["단지코드"] = pd.to_numeric(
            fm_danji["단지코드"], errors="coerce"
        ).astype("Int64")
        fm_danji = fm_danji.dropna().drop_duplicates()

        unmapped = reb_all_danji.merge(
            fm_danji, on="단지코드", how="left", indicator=True
        )
        unmapped = unmapped[unmapped["_merge"] == "left_only"][["단지코드"]].copy()
        logger.info(f"최종 미매핑 단지수: {len(unmapped):,}")

        # 보기용 정보 + PNU 생성용 코드
        info_cols = [
            "단지코드", "시도명", "시군구명", "구명", "읍면동명", "단지명", "번지",
            "평형별세대수", "시도코드", "시군구코드", "구코드", "동코드", "리코드",
        ]
        info = reb_merged2[
            [c for c in info_cols if c in reb_merged2.columns]
        ].copy()
        info["단지코드"] = pd.to_numeric(
            info["단지코드"], errors="coerce"
        ).astype("Int64")
        info["평형별세대수"] = pd.to_numeric(
            info["평형별세대수"], errors="coerce"
        )
        total_hh = (
            info.groupby("단지코드", dropna=False)["평형별세대수"]
            .sum(min_count=1)
            .reset_index(name="총세대수")
        )
        info = info.drop_duplicates(subset=["단지코드"], keep="first")

        result = (
            unmapped.merge(info, on="단지코드", how="left")
            .merge(total_hh, on="단지코드", how="left")
        )

        # PNU 생성
        result["법정동코드"] = (
            result["시도코드"].fillna("").astype(str)
            + result["시군구코드"].fillna("").astype(str)
            + result["구코드"].fillna("").astype(str)
            + result["동코드"].fillna("").astype(str)
            + result["리코드"].fillna("").astype(str).str.zfill(2)
        ).str.strip()

        bunji_clean = (
            result["번지"].fillna("").astype(str).str.strip()
            .str.replace(r"\s+", "", regex=True)
            .str.replace(r"외.*", "", regex=True)
        )
        bunji_part = bunji_clean.str.extract(
            r"산?(?P<본번>\d+)(?:-(?P<부번>\d+))?"
        )
        result["본번"] = bunji_part["본번"].fillna("").astype(str).str.zfill(4)
        result["부번"] = bunji_part["부번"].fillna("0").astype(str).str.zfill(4)
        result["산여부코드"] = np.where(
            bunji_clean.str.startswith("산"), "2", "1"
        )
        result["pnu"] = np.where(
            (result["법정동코드"].astype(str).str.strip() != "")
            & (result["본번"] != "0000"),
            result["법정동코드"].astype(str).str.zfill(10)
            + result["산여부코드"]
            + result["본번"]
            + result["부번"],
            np.nan,
        )
        result = result.drop(
            columns=["평형별세대수", "시도코드", "시군구코드", "구코드",
                     "동코드", "리코드"],
            errors="ignore",
        )
        return result
    except Exception as e:
        logger.error(f"미매핑 단지 리스트 생성 오류: {e}")
        logger.debug(traceback.format_exc())
        raise


def convert_to_schema(
    final_map: pd.DataFrame,
    reb_merged2: pd.DataFrame,
    legacy_map: pd.DataFrame,
) -> pd.DataFrame:
    """final_map → 한국감정원_R114_기본정보매핑 스키마로 변환."""
    logger.info("===== STEP 12: 최종 매핑테이블 스키마 변환 =====")
    try:
        fm = final_map.copy()
        reb = reb_merged2.copy()
        old = legacy_map.copy()
        for df in (fm, reb, old):
            df["단지코드"] = pd.to_numeric(
                df["단지코드"], errors="coerce"
            ).astype("Int64")
            df["평코드"] = pd.to_numeric(
                df["평코드"], errors="coerce"
            ).astype("Int64")

        # REB 상세 부착
        reb_detail = (
            reb[
                ["단지코드", "평코드", "단지명", "시도명", "시군구명", "구명",
                 "읍면동명", "리명", "번지", "세대수", "평형", "평타입",
                 "공용면적", "전용면적", "평형별세대수"]
            ]
            .dropna(subset=["단지코드", "평코드"])
            .drop_duplicates(subset=["단지코드", "평코드"], keep="first")
        )
        out = fm.merge(reb_detail, on=["단지코드", "평코드"], how="left")

        out = out.rename(
            columns={
                "시도명": "도시", "시군구명": "구시군", "구명": "구",
                "읍면동명": "읍면동", "리명": "리",
            }
        )
        out["r114_평형"] = out["r114_평형"].fillna(out["평형"])
        out["r114_평형타입"] = out["r114_평형타입"].fillna(out["평타입"])

        out["r114_물건종류코드"] = "A"
        out["입주일자"] = ""
        out["분양일자"] = ""
        out["매핑여부"] = 1
        out["등록일시"] = pd.Timestamp.now().strftime("%Y%m%d%H%M%S")

        # 순번 부여 (기존 테이블 최대값 이후)
        seq_col = "한국감정원_R114_기본정보매핑순번"
        old_max = pd.to_numeric(old.get(seq_col), errors="coerce").max()
        old_max = 0 if pd.isna(old_max) else int(old_max)
        out[seq_col] = np.arange(old_max + 1, old_max + 1 + len(out))

        target_cols = [
            "한국감정원_R114_기본정보매핑순번", "r114_물건종류코드",
            "r114_기본정보코드", "r114_평형", "r114_평형타입",
            "단지코드", "단지명", "도시", "구시군", "구", "읍면동", "리", "번지",
            "세대수", "입주일자", "분양일자", "평코드", "평형", "평타입",
            "공용면적", "전용면적", "평형별세대수", "매핑여부", "등록일시",
        ]
        for c in target_cols:
            if c not in out.columns:
                out[c] = np.nan
        result = out[target_cols].copy()
        result["세대수"] = result["세대수"].fillna(0)
        logger.info(f"최종 매핑테이블 변환 완료: {len(result):,} rows")
        return result
    except Exception as e:
        logger.error(f"스키마 변환 오류: {e}")
        logger.debug(traceback.format_exc())
        raise


# =============================================================================
# 9-1. 미매핑 단지 표제부 라벨 분류
# =============================================================================
def classify_unmatched(unmapped_danji: pd.DataFrame) -> pd.DataFrame:
    """최종 미매핑 단지에 건축물대장(표제부) 라벨 부여.

    - DATA_DIR 의 pjb_all.csv / result.csv 를 PNU 기준으로 join 한다.
    - pjb_all   : 주_용도_코드_명, 기타_용도, 지상_층_수, 세대_수 부착
    - result    : 라벨(아파트/오피스텔/빌라/도시형/공동주택x ...) 부착
    - 라벨 통합 : '기타' / '5층아파트' → '아파트'
    - 사전 조건 : 표제부_주용도추출.py 가 먼저 실행되어 두 CSV 가 있어야 한다.
    """
    logger.info("===== STEP 11-1: 미매핑 단지 표제부 라벨 분류 =====")
    pjb_path = os.path.join(DATA_DIR, "pjb_all.csv")
    result_path = os.path.join(DATA_DIR, "result.csv")

    if unmapped_danji.empty:
        logger.info("미매핑 단지가 없어 라벨 분류를 스킵합니다.")
        return unmapped_danji

    if not (os.path.exists(pjb_path) and os.path.exists(result_path)):
        logger.warning(
            f"표제부 CSV 미존재 - 표제부_주용도추출.py 를 먼저 실행하세요.\n"
            f"  필요 파일: {pjb_path}\n"
            f"           : {result_path}\n"
            f"  → 라벨 없이 미매핑 리스트만 반환합니다."
        )
        return unmapped_danji

    try:
        pjb_all = pd.read_csv(pjb_path, encoding="utf-8-sig", dtype={"pnu": str})
        result = pd.read_csv(result_path, encoding="utf-8-sig", dtype={"pnu": str})
        logger.info(
            f"pjb_all 로드: {len(pjb_all):,} / result 로드: {len(result):,}"
        )

        df = unmapped_danji.copy()
        if "pnu" not in df.columns:
            logger.warning("미매핑 단지에 'pnu' 컬럼이 없어 라벨 분류 스킵")
            return df
        df["pnu"] = df["pnu"].astype(str)

        before = len(df)

        # 1) pjb_all (건축물대장 표제부) 정보 부착
        pjb_cols = [
            "pnu", "주_용도_코드_명", "기타_용도", "지상_층_수", "세대_수",
        ]
        pjb_cols = [c for c in pjb_cols if c in pjb_all.columns]
        df = pd.merge(
            df,
            pjb_all[pjb_cols].drop_duplicates("pnu"),
            on="pnu", how="left",
        )
        df["건축물대장_매칭여부"] = (
            df["주_용도_코드_명"].notna().astype(int)
            if "주_용도_코드_명" in df.columns else 0
        )

        # 2) result (라벨) 부착
        if "라벨" in result.columns:
            df = pd.merge(
                df,
                result[["pnu", "라벨"]].drop_duplicates("pnu"),
                on="pnu", how="left",
            )
            # 라벨 통합: 기타 / 5층아파트 → 아파트
            df["라벨"] = np.where(
                df["라벨"].isin(["기타", "5층아파트"]),
                "아파트", df["라벨"],
            )
        else:
            logger.warning("result.csv 에 '라벨' 컬럼이 없습니다.")
            df["라벨"] = np.nan

        matched = int(df["건축물대장_매칭여부"].sum())
        labeled = int(df["라벨"].notna().sum())
        logger.info(
            f"표제부 매칭: {matched:,} / 라벨 부착: {labeled:,} "
            f"/ 미부착: {before - labeled:,}"
        )
        if labeled > 0:
            counts = df["라벨"].value_counts().to_dict()
            logger.info(f"미매핑 단지 라벨 분포: {counts}")
        return df
    except Exception as e:
        logger.error(f"미매핑 단지 라벨 분류 오류: {e}")
        logger.debug(traceback.format_exc())
        # 라벨 분류 실패해도 미매핑 리스트 자체는 보존
        return unmapped_danji


# =============================================================================
# 10. 결과 저장 + 최종 요약
# =============================================================================
def save_outputs(
    unmapped_danji: pd.DataFrame, final_map_repl: pd.DataFrame
) -> Tuple[str, str]:
    """미매핑 단지 리스트(표제부 라벨 포함) + 최종 매핑테이블을 엑셀로 저장."""
    os.makedirs(OUTPUT_DIR, exist_ok=True)
    ts = datetime.now().strftime("%Y%m%d_%H%M%S")
    unmapped_path = os.path.join(
        OUTPUT_DIR, f"REB_단지단_미매핑리스트_{ts}.xlsx"
    )
    final_path = os.path.join(
        OUTPUT_DIR, f"REB_NEW+OLD_최종매핑테이블_{ts}.xlsx"
    )
    try:
        try:
            unmapped_danji.to_excel(unmapped_path, index=False)
            final_map_repl.to_excel(final_path, index=False)
            logger.info(
                f"미매핑 단지 리스트 저장: {unmapped_path} ({len(unmapped_danji):,})"
            )
            logger.info(
                f"최종 매핑테이블 저장   : {final_path} ({len(final_map_repl):,})"
            )
        except ImportError as e:
            logger.warning(
                f"XLSX 저장 실패 - openpyxl 미설치: {e}\n"
                f"  설치: pip install openpyxl  → CSV로 대체 저장"
            )
            unmapped_path = unmapped_path.replace(".xlsx", ".csv")
            final_path = final_path.replace(".xlsx", ".csv")
            unmapped_danji.to_csv(
                unmapped_path, index=False, encoding="utf-8-sig"
            )
            final_map_repl.to_csv(
                final_path, index=False, encoding="utf-8-sig"
            )
            logger.info(f"미매핑 단지 리스트 CSV 저장: {unmapped_path}")
            logger.info(f"최종 매핑테이블 CSV 저장   : {final_path}")
    except Exception as e:
        logger.error(f"결과 파일 저장 실패: {e}")
        raise
    return unmapped_path, final_path


def log_final_summary(
    reb_merged2: pd.DataFrame,
    legacy_map: pd.DataFrame,
    final_map: pd.DataFrame,
    unmapped_danji: pd.DataFrame,
    elapsed_sec: float,
) -> None:
    """최종 결과 요약 로그."""
    reb = reb_merged2.copy()
    old = legacy_map.copy()
    for df in (reb, old):
        df["단지코드"] = pd.to_numeric(
            df["단지코드"], errors="coerce"
        ).astype("Int64")
        df["평코드"] = pd.to_numeric(
            df["평코드"], errors="coerce"
        ).astype("Int64")

    total_danji = reb[["단지코드"]].dropna().drop_duplicates().shape[0]
    total_unit = reb[["단지코드", "평코드"]].dropna().drop_duplicates().shape[0]

    old_danji = (
        reb[["단지코드"]].dropna().drop_duplicates()
        .merge(old[["단지코드"]].dropna().drop_duplicates(),
               on="단지코드", how="inner").shape[0]
    )
    old_unit = (
        reb[["단지코드", "평코드"]].dropna().drop_duplicates()
        .merge(old[["단지코드", "평코드"]].dropna().drop_duplicates(),
               on=["단지코드", "평코드"], how="inner").shape[0]
    )

    fm_danji = final_map["단지코드"].nunique()
    fm_unit = final_map[["단지코드", "평코드"]].drop_duplicates().shape[0]

    old_danji_rate = (old_danji / total_danji * 100) if total_danji else 0
    old_unit_rate = (old_unit / total_unit * 100) if total_unit else 0
    fm_danji_rate = (fm_danji / total_danji * 100) if total_danji else 0
    fm_unit_rate = (fm_unit / total_unit * 100) if total_unit else 0
    logger.info("=" * 64)
    logger.info("                감정원(REB) 매핑 최종 결과 요약")
    logger.info("=" * 64)
    logger.info(f"총 소요 시간              : {elapsed_sec:.2f}s")
    logger.info(f"REB 전체 단지 수          : {total_danji:,}")
    logger.info(f"REB 전체 단지/평형 수     : {total_unit:,}")
    logger.info("-" * 64)
    logger.info("       ▶ 고도화 전(old) vs 고도화 후(new+old) 비교")
    logger.info("-" * 64)
    logger.info(
        f"[고도화 전] old 매핑 단지 : {old_danji:,} ({old_danji_rate:.2f}%)"
    )
    logger.info(
        f"[고도화 전] old 매핑 평형 : {old_unit:,} ({old_unit_rate:.2f}%)"
    )
    logger.info(
        f"[고도화 후] 통합 매핑 단지: {fm_danji:,} ({fm_danji_rate:.2f}%)"
    )
    logger.info(
        f"[고도화 후] 통합 매핑 평형: {fm_unit:,} ({fm_unit_rate:.2f}%)"
    )
    logger.info(
        f"  → 단지 개선 : {fm_danji - old_danji:+,}건 "
        f"({fm_danji_rate - old_danji_rate:+.2f}%p)"
    )
    logger.info(
        f"  → 평형 개선 : {fm_unit - old_unit:+,}건 "
        f"({fm_unit_rate - old_unit_rate:+.2f}%p)"
    )
    logger.info("-" * 64)
    logger.info(f"최종 미매핑 단지 수       : {len(unmapped_danji):,}")
    if not unmapped_danji.empty and "라벨" in unmapped_danji.columns:
        logger.info("미매핑 단지 표제부 라벨 분포:")
        for label, cnt in unmapped_danji["라벨"].value_counts(dropna=False).items():
            label_str = "(라벨없음)" if pd.isna(label) else str(label)
            logger.info(f"  - {label_str:>10}: {cnt:,}")
    logger.info("=" * 64)


# =============================================================================
# 11. 메인 파이프라인
# =============================================================================
def main() -> int:
    start = time.time()
    logger.info("########## 감정원(REB) 단지/평형 매핑 작업 시작 ##########")
    try:
        # 1) 데이터 로딩
        p_apt_merged = load_internal_apt()
        reb_merged2 = load_reb_data()
        legal_dong = load_legal_dong_code()
        legacy_map = load_legacy_mapping()

        # 2) 전처리
        apt_df = prepare_internal_apt(p_apt_merged, legal_dong)
        reb_danji = prepare_reb_danji(reb_merged2)

        # 3) 단지 매칭 1~3차
        reb_danji = match_danji_by_address(reb_danji, apt_df)
        reb_danji = match_danji_by_name(reb_danji, apt_df)
        reb_danji = match_danji_by_similarity(reb_danji, apt_df)
        danji_success = int((reb_danji["매칭여부"] == 1).sum())
        logger.info(
            f"단지 매칭 누적 성공: {danji_success:,} / {len(reb_danji):,}"
        )

        # 4) 평형 매핑 준비 + 1/1.5/2차
        apt_pyung, reb_pyung = build_pyung_tables(
            p_apt_merged, reb_merged2, reb_danji
        )
        reb_step1, reb_step15, reb_step2 = run_pyung_mapping(
            apt_pyung, reb_pyung
        )

        # 5) final_map (new 우선 + old 보완)
        final_map = build_final_map(
            reb_merged2, legacy_map, reb_step1, reb_step15, reb_step2
        )

        # 6) 미매핑 단지 리스트 + 최종 스키마 변환
        unmapped_danji = build_unmapped_danji(reb_merged2, final_map)
        # 6-1) 미매핑 단지에 표제부(pjb_all/result) 라벨 부착
        unmapped_danji = classify_unmatched(unmapped_danji)
        final_map_repl = convert_to_schema(
            final_map, reb_merged2, legacy_map
        )

        # 7) 결과 저장 + 최종 요약 로그
        save_outputs(unmapped_danji, final_map_repl)
        log_final_summary(
            reb_merged2, legacy_map, final_map, unmapped_danji,
            elapsed_sec=time.time() - start,
        )
        logger.info("########## 감정원(REB) 매핑 작업 정상 종료 ##########")
        return 0

    except Exception as e:
        logger.critical(f"[FATAL] 작업 중단: {e}")
        logger.critical(traceback.format_exc())
        logger.info("########## 감정원(REB) 매핑 작업 비정상 종료 ##########")
        return 1


if __name__ == "__main__":
    # main() 반환값: 0=정상, 1=비정상
    _exit_code = main()
    # Spyder/IPython 등 대화형 환경에서는 sys.exit() 가 SystemExit 예외를
    # 띄우므로(=정상 종료여도 에러처럼 보임), 대화형이면 종료코드만 출력하고
    # 일반 실행(터미널/스케줄러)에서는 sys.exit 로 종료코드를 반환한다.
    if hasattr(sys, "ps1") or "SPYDER_ARGS" in os.environ or sys.flags.interactive:
        print(f"[종료코드] {_exit_code} (0=정상, 1=비정상)")
    else:
        sys.exit(_exit_code)

import pandas as pd
aa = pd.read_excel(r"C:\Users\USER\Desktop\jw\KB,REB매핑\REB_NEW+OLD_최종매핑테이블_20260526_134113.xlsx")

c_list = ['r114_물건종류코드','r114_기본정보코드','r114_평형','r114_평형타입']

for c in c_list:
    aa[c_list] = aa[c_list].fillna('')


aa[['r114_물건종류코드','r114_기본정보코드','r114_평형','r114_평형타입']].isnull().sum()

aa.to_excel(r"C:\Users\USER\Desktop\jw\KB,REB매핑\REB_NEW+OLD_최종매핑테이블_20260528_000000.xlsx", index = False)
