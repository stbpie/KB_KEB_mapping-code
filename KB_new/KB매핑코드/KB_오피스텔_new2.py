# -*- coding: utf-8 -*-
"""
KB 오피스텔 단지/평형 매핑 운영 스크립트
실행: python kb_mapping_oft.py
"""
from __future__ import annotations

import logging
import os
import re
import sys
import time
from collections import defaultdict
from contextlib import contextmanager
from datetime import datetime
from pathlib import Path

import numpy as np
import pandas as pd
import pymysql
from rapidfuzz import fuzz, process

# =============================================================================
# 0. 환경 설정
DB_USER     = "wjd2165_dev"
DB_PASSWORD = "K5jqKGWFZAg2RvT"

DB_INTRA = dict(host="218.237.65.225", port=3306, user=DB_USER,
                password=DB_PASSWORD, database="moduintra", connect_timeout=30)
DB_WWW   = dict(host="218.237.65.224", port=3306, user=DB_USER,
                password=DB_PASSWORD, database="moduwww", connect_timeout=30)

OUTPUT_DIR = r"C:\Users\USER\Desktop\jw\KB,REB매핑\KB_new\result"  # 결과 CSV 저장 폴더
RUN_TS     = datetime.now().strftime("%Y%m%d_%H%M%S")

# =============================================================================
# 1. 로거 설정
# =============================================================================
os.makedirs(OUTPUT_DIR, exist_ok=True)
logger = logging.getLogger("kb_mapping_oft")
logger.setLevel(logging.INFO)
fmt = logging.Formatter("[%(asctime)s] %(message)s", datefmt="%H:%M:%S")

fh = logging.FileHandler(os.path.join(OUTPUT_DIR, "otel_mapping_log.log"), encoding="utf-8")
fh.setFormatter(fmt)
sh = logging.StreamHandler(sys.stdout)
sh.setFormatter(fmt)
logger.addHandler(fh)
logger.addHandler(sh)

# =============================================================================
# 2. DB 유틸
# =============================================================================
@contextmanager
def db_conn(cfg):
    conn = pymysql.connect(**cfg)
    try:
        yield conn
    finally:
        conn.close()

def load_query(cfg, query):
    with db_conn(cfg) as conn:
        cur = conn.cursor()
        cur.execute(query)
        rows = cur.fetchall()
        cols = [c[0] for c in cur.description]
        cur.close()
    return pd.DataFrame(rows, columns=cols)

# =============================================================================
# 3. 전처리 함수
# =============================================================================
def clean_bunji(x):
    if pd.isna(x):
        return None
    x = re.sub(r'외.*', '', str(x))
    matches = re.findall(r'산?\d+(?:-\d+)?', x)
    return ','.join(dict.fromkeys(matches)) if matches else None

def merge_bunji(row):
    vals = []
    for col in ['번지_clean', '기타번지_clean']:
        if pd.notna(row[col]):
            vals.extend(row[col].split(','))
    return ','.join(dict.fromkeys(vals)) if vals else None

def expand_etc_area(df):
    """기타전용면적 콤마 split -> 행 확장"""
    if '기타전용면적' not in df.columns:
        return df
    df = df.copy()
    df['_etc'] = (df['기타전용면적'].fillna('').astype(str)
                  .str.split(',')
                  .apply(lambda lst: [x.strip() for x in lst if x.strip()]))
    extra = df[df['_etc'].str.len() > 0].explode('_etc')
    extra['전용면적'] = pd.to_numeric(extra['_etc'], errors='coerce')
    extra = extra.dropna(subset=['전용면적'])
    df    = df.drop(columns=['_etc'])
    extra = extra.drop(columns=['_etc'])
    result = pd.concat([df, extra], ignore_index=True)
    result = result.drop(columns=['기타전용면적'], errors='ignore')
    keys = [c for c in ['물건식별자','평형순번','전용면적'] if c in result.columns]
    if keys:
        result = result.drop_duplicates(subset=keys, keep='first').reset_index(drop=True)
    logger.info(f"  기타전용면적 확장: {len(df):,} -> {len(result):,}행")
    return result

ADDRESS_CHANGE_FILES = [
    path for path in (Path.home() / "Downloads").glob("*주소정보_법정동코드_변경전후_20262Q.xlsx")
    if not path.name.startswith("~$")
]


def load_address_change_map():
    if not ADDRESS_CHANGE_FILES:
        logger.warning("주소 변경 엑셀 파일을 찾지 못했습니다. KB 주소 보정을 건너뜁니다.")
        return pd.DataFrame()

    path = max(ADDRESS_CHANGE_FILES, key=lambda p: p.stat().st_mtime)
    df = pd.read_excel(path, dtype=str)
    before_code = "법정동코드_변경전"
    after_cols = [
        "법정동코드_변경후", "도시_변경후", "구시군_변경후",
        "구_변경후", "읍면동_변경후", "상세리_변경후",
    ]
    need_cols = [before_code] + after_cols
    missing = [c for c in need_cols if c not in df.columns]
    if missing:
        raise ValueError(f"주소 변경 엑셀에 필요한 컬럼이 없습니다: {missing}")

    addr_map = (
        df[need_cols]
        .dropna(subset=[before_code])
        .drop_duplicates(subset=[before_code], keep="first")
        .copy()
    )
    logger.info(f"주소 변경 엑셀 로드: {path} ({len(addr_map):,} rows)")
    return addr_map


ADDRESS_CHANGE_MAP = load_address_change_map()


def apply_kb_address_change(df):
    if ADDRESS_CHANGE_MAP.empty or "법정동코드" not in df.columns:
        return df

    out = df.copy()
    out["_법정동코드_원본"] = out["법정동코드"].fillna("").astype(str).str.strip()
    out = out.merge(
        ADDRESS_CHANGE_MAP,
        left_on="_법정동코드_원본",
        right_on="법정동코드_변경전",
        how="left",
    )
    changed = out["법정동코드_변경후"].notna()
    col_map = {
        "법정동코드_변경후": "법정동코드",
        "도시_변경후": "시도명",
        "구시군_변경후": "시군구명",
        "구_변경후": "구명",
        "읍면동_변경후": "읍면동명",
        "상세리_변경후": "리명",
    }
    for src, dst in col_map.items():
        if dst in out.columns:
            out.loc[changed, dst] = out.loc[changed, src].fillna("")

    drop_cols = ["_법정동코드_원본", "법정동코드_변경전"] + list(col_map.keys())
    out = out.drop(columns=drop_cols, errors="ignore")
    logger.info(f"KB 주소 개편 보정: {int(changed.sum()):,} rows")
    return out


def assert_no_old_address_names(df, sido_col="시도명", sigungu_col="시군구명"):
    bad_city = df[sido_col].isin(["광주", "광주광역시", "전남", "전라남도"])
    bad_incheon = df[sido_col].isin(["인천", "인천광역시"]) & df[sigungu_col].isin(["동구", "서구", "중구"])
    bad = df[bad_city | bad_incheon]
    if not bad.empty:
        sample_cols = [c for c in [sido_col, sigungu_col, "구명", "읍면동명", "리명", "물건식별자"] if c in bad.columns]
        raise ValueError("주소 개편 전 명칭이 남아 있습니다.\n" + bad[sample_cols].drop_duplicates().head(20).to_string(index=False))

# =============================================================================
t_start = time.time()
logger.info("=" * 60)
logger.info(f"KB 오피스텔 매핑 시작: {RUN_TS}")
logger.info("=" * 60)

#%%
# =============================================================================
# R114 오피스텔 정보 로딩
# =============================================================================
logger.info("[데이터 로딩] R114 시작")
p_oft    = load_query(DB_INTRA, "SELECT * FROM moduintra.p_otel;")       # ※ 테이블명 확인
p_oftsub = load_query(DB_INTRA, "SELECT * FROM moduintra.p_otelsub;")    # ※ 테이블명 확인
logger.info(f"  p_otel {len(p_oft):,}행 / p_otelsub {len(p_oftsub):,}행")

p_oft_merged = p_oft.merge(p_oftsub, on='오피스텔코드', how='left')

oft_cols = ['오피스텔코드','도시','구시군','구','읍면동','주소상세','번지','관련지번','오피스텔명','총세대수']
p_oft_merged2 = p_oft_merged[oft_cols].drop_duplicates(subset='오피스텔코드').copy()
p_oft_merged2.rename(columns = {'관련지번':'기타번지'},inplace=True)

p_oft_merged2['도시'] = np.where(p_oft_merged2['도시']=='제주도',   '제주특별자치도', p_oft_merged2['도시'])
p_oft_merged2['도시'] = np.where(p_oft_merged2['도시']=='전라북도', '전북특별자치도', p_oft_merged2['도시'])
p_oft_merged2['구시군'] = np.where(p_oft_merged2['구시군']=='세종시', '', p_oft_merged2['구시군'])
p_oft_merged2['법정동'] = (
    p_oft_merged2[['도시','구시군','구','읍면동','주소상세']]
    .apply(lambda x: ' '.join(i for i in x if pd.notna(i) and i != ''), axis=1))

p_oft_merged2.rename(columns={'오피스텔명': '단지명'}, inplace=True)

for col in ['번지','기타번지']:
    p_oft_merged2[f'{col}_clean'] = p_oft_merged2[col].apply(clean_bunji)
p_oft_merged2['번지_통합'] = p_oft_merged2.apply(merge_bunji, axis=1)

#%%
# =============================================================================
# KB 오피스텔 정보 로딩
# =============================================================================
logger.info("[데이터 로딩] KB 시작")
R114_KB_단지정보 = load_query(DB_WWW, "SELECT * FROM moduwww.R114_KB_단지정보;")  # ※ 테이블명 확인
R114_KB_평형정보 = load_query(DB_WWW, "SELECT * FROM moduwww.R114_KB_평형정보;")  # ※ 테이블명 확인
logger.info(f"  단지정보 {len(R114_KB_단지정보):,}행 / 평형정보 {len(R114_KB_평형정보):,}행")

R114_KB_merged = R114_KB_단지정보.merge(R114_KB_평형정보, on='물건식별자', how='left')
R114_KB_merged = apply_kb_address_change(R114_KB_merged)
assert_no_old_address_names(R114_KB_merged)

kb_cols = ['시도명','시군구명','구명','읍면동명','리명','번지','기타번지','단지명','총세대수','법정동코드','물건식별자']
R114_KB_merged2 = R114_KB_merged[kb_cols].drop_duplicates(subset='물건식별자').copy()
R114_KB_merged2 = R114_KB_merged2[R114_KB_merged2['물건식별자'].str[:3]=='KBO']

R114_KB_merged2['시군구명'] = np.where(R114_KB_merged2['시군구명']=='세종특별자치시', '', R114_KB_merged2['시군구명'])
R114_KB_merged2['법정동'] = (
    R114_KB_merged2[['시도명','시군구명','구명','읍면동명','리명']]
    .apply(lambda x: ' '.join(i for i in x if pd.notna(i) and i != ''), axis=1))

for col in ['번지','기타번지']:
    if col not in R114_KB_merged2.columns:
        R114_KB_merged2[col] = None
    R114_KB_merged2[f'{col}_clean'] = R114_KB_merged2[col].apply(clean_bunji)
R114_KB_merged2['번지_통합'] = R114_KB_merged2.apply(merge_bunji, axis=1)

# OFT explode (번지_split 기준)
OFT_exp = (p_oft_merged2
           .assign(번지_split=p_oft_merged2['번지_통합'].str.split(','))
           .explode('번지_split'))
OFT_exp['번지_split'] = OFT_exp['번지_split'].str.strip()

KB_TOTAL = R114_KB_merged2['물건식별자'].nunique()
logger.info(f"  KB 단지 총 {KB_TOTAL:,}개")

#%%
# =============================================================================
# 1번 조건: 법정동 + 번지 + 총세대수
# =============================================================================
logger.info("[단지 매핑 1단계] 법정동 + 번지 + 총세대수")

oft_key_dict = dict(zip(
    zip(OFT_exp['법정동'], OFT_exp['번지_split'], OFT_exp['총세대수']),
    OFT_exp['오피스텔코드']
))

def check_match_1(row):
    if pd.isna(row['번지_통합']):
        return pd.Series([0, None])
    for b in str(row['번지_통합']).split(','):
        key = (row['법정동'], b.strip(), row['총세대수'])
        if key in oft_key_dict:
            return pd.Series([1, oft_key_dict[key]])
    return pd.Series([0, None])

R114_KB_merged2[['매칭여부','오피스텔코드']] = R114_KB_merged2.apply(check_match_1, axis=1)
n1 = int(R114_KB_merged2['매칭여부'].sum())
logger.info(f"  매칭 {n1:,}건 ({n1/KB_TOTAL*100:.1f}%)")

#%%
# =============================================================================
# 1-1번 조건: 법정동 + 번지 (유니크 1개) / 1-2번 조건: 동일 번지 복수코드 세대수 합산
# =============================================================================
logger.info("[단지 매핑 1-1/1-2단계] 법정동 + 번지 단순/합산 매칭")

R114_KB_merged22 = R114_KB_merged2[R114_KB_merged2['매칭여부']==0].drop(columns=['매칭여부','오피스텔코드'])

code_dict  = defaultdict(list)
sedae_dict = defaultdict(list)
for _, r in OFT_exp.iterrows():
    key = (r['법정동'], r['번지_split'])
    code_dict[key].append(r['오피스텔코드'])
    sedae_dict[key].append(r['총세대수'])

rows_suc, rows_fail = [], []
for _, row in R114_KB_merged22.iterrows():
    if pd.isna(row['번지_통합']):
        rows_fail.append(row.to_dict())
        continue
    matched = False
    for b in str(row['번지_통합']).split(','):
        key    = (row['법정동'], b.strip())
        codes  = code_dict.get(key, [])
        sedaes = sedae_dict.get(key, [])
        if len(codes) == 1:
            rows_suc.append({**row.to_dict(), '매칭여부': 1, '오피스텔코드': codes[0]})
            matched = True; break
        elif len(codes) >= 2 and sum(sedaes) == row['총세대수']:
            for code in codes:
                rows_suc.append({**row.to_dict(), '매칭여부': 1, '오피스텔코드': code})
            matched = True; break
    if not matched:
        rows_fail.append(row.to_dict())

R114_KB_merged22      = pd.DataFrame(rows_suc)
R114_KB_merged22_fail = pd.DataFrame(rows_fail)

n11 = int(R114_KB_merged22['매칭여부'].sum()) if len(R114_KB_merged22) else 0
logger.info(f"  매칭 {n11:,}건 ({n11/KB_TOTAL*100:.1f}%)")

#%%
# =============================================================================
# 2번 조건: 법정동 + 단지명 + 총세대수 (유니크)
# =============================================================================
logger.info("[단지 매핑 2단계] 법정동 + 단지명 + 총세대수")

oft_dup = (p_oft_merged2[~p_oft_merged2.duplicated(subset=['법정동','단지명','총세대수'], keep=False)]
           [['법정동','단지명','총세대수','오피스텔코드']])

R114_KB_merged3 = pd.merge(R114_KB_merged22_fail, oft_dup, on=['법정동','단지명','총세대수'], how='left')
n2 = int(R114_KB_merged3['오피스텔코드'].notnull().sum())
logger.info(f"  매칭 {n2:,}건 ({n2/KB_TOTAL*100:.1f}%)")

no_mapping_1    = R114_KB_merged3[R114_KB_merged3['오피스텔코드'].isnull()].drop(columns=['오피스텔코드'])
R114_KB_merged3 = R114_KB_merged3[R114_KB_merged3['오피스텔코드'].notnull()]

#%%
# =============================================================================
# 3번 조건: 유사도 (법정동 + 총세대수 필터 후 단지명 매칭)
# =============================================================================
logger.info("[단지 매핑 3단계] 단지명 유사도 (임계값=80)")

grp = p_oft_merged2.groupby('법정동')

def match_one(row, threshold=80):
    if row['법정동'] not in grp.groups:
        return pd.Series([None, None, None])
    cand = grp.get_group(row['법정동']).copy()
    if pd.notna(row['총세대수']):
        cand = cand[cand['총세대수'] == row['총세대수']]
    if len(cand) == 0:
        return pd.Series([None, None, None])
    choices = cand['단지명'].tolist()
    top2 = process.extract(row['단지명'], choices, scorer=fuzz.WRatio, limit=2)
    if not top2:
        return pd.Series([None, None, None])
    best_name, best_score, best_idx = top2[0]
    if len(top2) > 1 and (top2[0][1] - top2[1][1]) < 5:
        return pd.Series([None, None, best_score])
    if best_score >= threshold:
        return pd.Series([cand.iloc[best_idx]['오피스텔코드'], best_name, best_score])
    return pd.Series([None, None, best_score])

tmp_fail = no_mapping_1.copy()
tmp_fail[['오피스텔코드','매칭단지명','매칭점수']] = tmp_fail.apply(match_one, axis=1)
tmp_fail_suc = tmp_fail[tmp_fail['오피스텔코드'].notnull() & (tmp_fail['매칭점수'] >= 80)]
n3 = len(tmp_fail_suc)
logger.info(f"  매칭 {n3:,}건 ({n3/KB_TOTAL*100:.1f}%)")

# 단지 매핑 최종 결합
kb_danji_suc = pd.concat([
    R114_KB_merged2[R114_KB_merged2['매칭여부']==1],
    R114_KB_merged22,
    R114_KB_merged3,
    tmp_fail_suc
], axis=0, ignore_index=True)

n_total_danji = kb_danji_suc['물건식별자'].nunique()
logger.info(f"[단지 매핑 완료] {n_total_danji:,} / {KB_TOTAL:,} ({n_total_danji/KB_TOTAL*100:.1f}%)")

#%%
# =============================================================================
# 평형 매핑 준비
# 분양세대수 → 세대수_r  /  계약면적 → 공급면적  /  전용면적 → 전용면적 (그대로)
# =============================================================================
logger.info("[평형 매핑] 준비")

p_oft_merged3 = pd.merge(
    p_oft_merged2,
    p_oft_merged[['오피스텔코드','평형','평형타입','분양세대수','계약면적','전용면적']],
    on='오피스텔코드', how='left')
p_oft_merged3 = p_oft_merged3[['오피스텔코드','단지명','총세대수','평형','평형타입',
                                '분양세대수','계약면적','전용면적']]
p_oft_merged3.rename(columns={'계약면적':'공급면적','분양세대수':'세대수_r'}, inplace=True)

p_oft_merged3 = p_oft_merged3[p_oft_merged3['평형타입'].notnull()]
p_oft_merged3['세대수_r'] = pd.to_numeric(p_oft_merged3['세대수_r']).astype(int)


p_oft_merged3[['공급면적_r','전용면적_r']] = (
    p_oft_merged3[['공급면적','전용면적']]
    .apply(pd.to_numeric, errors='coerce')
    .apply(lambda x: np.floor(x * 100) / 100))

kb_danji_final_py = pd.merge(
    kb_danji_suc,
    R114_KB_평형정보[['물건식별자','평형순번','공급면적','평형구분','전용면적','세대수','기타전용면적']],
    on='물건식별자', how='left')
kb_danji_final_py.rename(columns={'세대수':'세대수_k'}, inplace=True)
kb_danji_final_py = expand_etc_area(kb_danji_final_py)

kb_danji_final_py[['공급면적_k','전용면적_k']] = (
    kb_danji_final_py[['공급면적','전용면적']]
    .apply(pd.to_numeric, errors='coerce')
    .apply(lambda x: np.floor(x * 100) / 100))

PY_TOTAL = len(kb_danji_final_py)
logger.info(f"  평형 매핑 대상: {PY_TOTAL:,}건")

def log_rate(step_label, suc_df):
    n = len(suc_df)
    logger.info(f"  [{step_label}] 매칭 {n:,}건 ({n/PY_TOTAL*100:.1f}%)")

#%%
# =============================================================================
# 0순위 - 오피스텔코드 + 공급면적 + 전용면적 + 평형타입
# =============================================================================
r_dedup = p_oft_merged3.drop_duplicates(subset=['오피스텔코드','공급면적','전용면적','평형타입'], keep=False)
step_0 = pd.merge(kb_danji_final_py,
                  r_dedup[['오피스텔코드','공급면적','전용면적','평형','평형타입','공급면적_r','전용면적_r','세대수_r']],
                  left_on=['오피스텔코드','공급면적','전용면적','평형구분'],
                  right_on=['오피스텔코드','공급면적','전용면적','평형타입'], how='left', indicator=True)
suc_0  = step_0[step_0['_merge']=='both'].copy(); suc_0['label'] = 0
fail_0 = step_0[step_0['_merge']!='both'].drop(columns=['_merge','평형','전용면적_r','공급면적_r','세대수_r','평형타입'])
log_rate("0순위 공급+전용+타입", suc_0)

# =============================================================================
# 1순위 - 오피스텔코드 + 공급면적 + 전용면적
# =============================================================================
r_dedup = p_oft_merged3.drop_duplicates(['오피스텔코드','공급면적_r','전용면적_r'], keep=False)
step_1 = pd.merge(fail_0,
                  r_dedup[['오피스텔코드','공급면적','전용면적','평형','평형타입','공급면적_r','전용면적_r','세대수_r']],
                  left_on=['오피스텔코드','공급면적','전용면적'],
                  right_on=['오피스텔코드','공급면적','전용면적'], how='left', indicator=True)
suc_1  = step_1[step_1['_merge']=='both'].copy(); suc_1['label'] = 1
fail_1 = step_1[step_1['_merge']!='both'].drop(columns=['_merge','평형','전용면적_r','공급면적_r','세대수_r','평형타입'])
log_rate("1순위 공급+전용", suc_1)

# =============================================================================
# 2순위 - 오피스텔코드 + 공급_r + 전용_r + 평형타입 (소수점 버림)
# =============================================================================
r_dedup = p_oft_merged3.drop_duplicates(['오피스텔코드','공급면적_r','전용면적_r','평형타입'], keep=False)
step_2 = fail_1.merge(r_dedup[['오피스텔코드','평형','평형타입','공급면적_r','전용면적_r','세대수_r']],
                      left_on=['오피스텔코드','공급면적_k','전용면적_k','평형구분'],
                      right_on=['오피스텔코드','공급면적_r','전용면적_r','평형타입'], how='left', indicator=True)
suc_2  = step_2[step_2['_merge']=='both'].copy(); suc_2['label'] = 2
fail_2 = step_2[step_2['_merge']!='both'].drop(columns=['_merge','평형','전용면적_r','공급면적_r','세대수_r','평형타입'])
log_rate("2순위 공급_r+전용_r+타입", suc_2)

# =============================================================================
# 2.1순위 - 오피스텔코드 + 공급_r + 전용_r
# =============================================================================
r_dedup = p_oft_merged3.drop_duplicates(['오피스텔코드','공급면적_r','전용면적_r'], keep=False)
step_22 = fail_2.merge(r_dedup[['오피스텔코드','평형','평형타입','공급면적_r','전용면적_r','세대수_r']],
                       left_on=['오피스텔코드','공급면적_k','전용면적_k'],
                       right_on=['오피스텔코드','공급면적_r','전용면적_r'], how='left', indicator=True)
suc_22  = step_22[step_22['_merge']=='both'].copy(); suc_22['label'] = 22
fail_22 = step_22[step_22['_merge']!='both'].drop(columns=['_merge','평형','전용면적_r','공급면적_r','세대수_r','평형타입'])
log_rate("2.1순위 공급_r+전용_r", suc_22)

# =============================================================================
# 3순위 - 오피스텔코드 + 전용_r + 세대수
# =============================================================================
r_dedup = p_oft_merged3.drop_duplicates(['오피스텔코드','전용면적_r','세대수_r'], keep=False)
step_3 = fail_22.merge(r_dedup[['오피스텔코드','평형','평형타입','공급면적_r','전용면적_r','세대수_r']],
                       left_on=['오피스텔코드','전용면적_k','세대수_k'],
                       right_on=['오피스텔코드','전용면적_r','세대수_r'], how='left', indicator=True)
suc_3  = step_3[step_3['_merge']=='both'].copy(); suc_3['label'] = 3
fail_3 = step_3[step_3['_merge']!='both'].drop(columns=['_merge','평형','전용면적_r','공급면적_r','세대수_r','평형타입'])
log_rate("3순위 전용_r+세대수", suc_3)

# =============================================================================
# 4순위 - 오피스텔코드 + 전용_r + 평형타입
# =============================================================================
r_dedup = p_oft_merged3.drop_duplicates(['오피스텔코드','전용면적_r','평형타입'], keep=False)
step_4 = fail_3.merge(r_dedup[['오피스텔코드','평형','평형타입','공급면적_r','전용면적_r','세대수_r']],
                      left_on=['오피스텔코드','전용면적_k','평형구분'],
                      right_on=['오피스텔코드','전용면적_r','평형타입'], how='left', indicator=True)
suc_4  = step_4[step_4['_merge']=='both'].copy(); suc_4['label'] = 4
fail_4 = step_4[step_4['_merge']!='both'].drop(columns=['_merge','평형','전용면적_r','공급면적_r','세대수_r','평형타입'])
log_rate("4순위 전용_r+타입", suc_4)

# =============================================================================
# 4.1순위 - 오피스텔코드 + 전용_r
# =============================================================================
r_dedup = p_oft_merged3.drop_duplicates(['오피스텔코드','전용면적_r'], keep=False)
step_44 = fail_4.merge(r_dedup[['오피스텔코드','평형','평형타입','공급면적_r','전용면적_r','세대수_r']],
                       left_on=['오피스텔코드','전용면적_k'],
                       right_on=['오피스텔코드','전용면적_r'], how='left', indicator=True)
suc_44  = step_44[step_44['_merge']=='both'].copy(); suc_44['label'] = 44
fail_44 = step_44[step_44['_merge']!='both'].drop(columns=['_merge','평형','전용면적_r','공급면적_r','세대수_r','평형타입'])
log_rate("4.1순위 전용_r", suc_44)

# =============================================================================
# 5순위 - 오피스텔코드 + 전용_r +-0.02 허용
# =============================================================================
fail_44 = fail_44.reset_index(drop=True).reset_index()
left    = fail_44[['index','오피스텔코드','전용면적_k']]
right   = r_dedup[['오피스텔코드','평형','평형타입','공급면적_r','전용면적_r','세대수_r']].copy()
merge_5 = left.merge(right, on='오피스텔코드', how='left')
merge_5['diff'] = (merge_5['전용면적_k'] - merge_5['전용면적_r']).abs()
merge_5 = merge_5[merge_5['diff'] <= 0.02].sort_values(['index','diff']).drop_duplicates('index')
step_5  = fail_44.merge(merge_5[['평형','평형타입','공급면적_r','전용면적_r','세대수_r','index','diff']],
                        on='index', how='left')
suc_5   = step_5[step_5['diff'].notnull()].copy(); suc_5['label'] = 5
log_rate("5순위 전용_r+-0.02", suc_5)

#%%
# =============================================================================
# 평형 매핑 결합
# =============================================================================
cols = ['시도명','시군구명','구명','읍면동명','리명','단지명','총세대수','물건식별자',
        '법정동','평형순번','공급면적','평형구분','전용면적','세대수_k','오피스텔코드',
        '공급면적_k','전용면적_k','평형','평형타입','공급면적_r','전용면적_r','세대수_r','label']

kb_py_suc = pd.concat(
    [suc_0[cols], suc_1[cols], suc_2[cols], suc_22[cols],
     suc_3[cols], suc_4[cols], suc_44[cols], suc_5[cols]],
    axis=0, ignore_index=True)

logger.info("[평형 매핑 완료] label 분포:")
for lbl, cnt in kb_py_suc['label'].value_counts().sort_index().items():
    logger.info(f"  label {lbl}: {cnt:,}건")

#%%
# =============================================================================
# 기존 수기 매핑 결합 + 최종 결과
# =============================================================================
logger.info("[최종 결합] 기존 수기 매핑 + 고도화 매핑")

tmps = load_query(DB_WWW, "SELECT * FROM moduwww.r114_kb_단지_매핑정보 where R114단지코드 like 'G%';")  # ※ 테이블명 확인
tmps['KB평형코드'] = tmps['KB평형코드'].astype(int)
tmps = tmps[['R114단지코드','R114평형','R114평형타입','KB단지코드','KB평형코드']].drop_duplicates()

# 전체 KB 단지/평형 목록 (R114_KB_merged 활용 -> 평형순번 포함)
kb_id_list   = R114_KB_merged2['물건식별자'].unique().tolist()
kb_danji_all = R114_KB_merged[R114_KB_merged['물건식별자'].isin(kb_id_list)]

# 기존 수기 매핑 join
map_final = pd.merge(
    kb_danji_all[['물건식별자','평형순번','시도명','시군구명','구명','읍면동명','리명',
                  '번지','기타번지','단지명','총세대수']],
    tmps, left_on=['물건식별자','평형순번'], right_on=['KB단지코드','KB평형코드'], how='left')

map_ori_suc  = map_final[map_final['R114단지코드'].notnull()].copy()
map_ori_suc['label'] = 'old'
map_ori_suc  = map_ori_suc.drop(columns=['KB단지코드','KB평형코드'])

map_ori_fail = map_final[map_final['R114단지코드'].isnull()].drop(
    columns=['R114단지코드','R114평형','R114평형타입','KB단지코드','KB평형코드'])

kb_py_suc.rename(columns={'오피스텔코드':'R114단지코드','평형':'R114평형','평형타입':'R114평형타입'}, inplace=True)

map_final_1 = pd.merge(
    map_ori_fail[['물건식별자','평형순번','시도명','시군구명','구명','읍면동명','리명',
                  '번지','기타번지','단지명','총세대수']],
    kb_py_suc[['물건식별자','평형순번','R114단지코드','R114평형','R114평형타입','label']].drop_duplicates(),
    on=['물건식별자','평형순번'], how='left')

kb_py_suc_final = pd.concat(
    [map_ori_suc, map_final_1[map_final_1['R114단지코드'].notnull()]],
    axis=0, ignore_index=True)

kb_py_suc_final = kb_py_suc_final.drop_duplicates(
    subset=['물건식별자','평형순번','R114단지코드','R114평형','R114평형타입'])

#%%
# =============================================================================
# 최종 리포트 + CSV 저장
# =============================================================================
total_danji = kb_danji_all.drop_duplicates('물건식별자')['물건식별자'].nunique()
total_py    = len(kb_danji_all.drop_duplicates(['물건식별자','평형순번']))
old_danji   = map_ori_suc['물건식별자'].nunique()
old_py      = map_ori_suc.drop_duplicates(['물건식별자','평형순번'])['물건식별자'].count()
fin_danji   = kb_py_suc_final['물건식별자'].nunique()
fin_py      = kb_py_suc_final.drop_duplicates(['물건식별자','평형순번'])['물건식별자'].count()

logger.info("=" * 60)
logger.info("[ 최종 매핑 결과 ]")
logger.info(f"  KB 전체 단지 수        : {total_danji:,}")
logger.info(f"  KB 전체 평형 수        : {total_py:,}")
logger.info(f"  기존 수기 매핑 단지    : {old_danji:,} ({old_danji/total_danji*100:.1f}%)")
logger.info(f"  기존 수기 매핑 평형    : {old_py:,} ({old_py/total_py*100:.1f}%)")
logger.info(f"  고도화 후 매핑 단지    : {fin_danji:,} ({fin_danji/total_danji*100:.1f}%)")
logger.info(f"  고도화 후 매핑 평형    : {fin_py:,} ({fin_py/total_py*100:.1f}%)")
logger.info("  label 분포:")
for lbl, cnt in kb_py_suc_final['label'].value_counts().items():
    logger.info(f"    {str(lbl):<6}: {cnt:,}건")
logger.info("=" * 60)

out_path = os.path.join(OUTPUT_DIR, "otel_mapping_success_v2.csv")
kb_py_suc_final.to_csv(out_path, index=False, encoding='utf-8-sig')
logger.info(f"결과 저장: {out_path}")
logger.info(f"총 소요 시간: {(time.time()-t_start)/60:.1f}분")
