# NEW + OLD 최신본
"""
한국부동산원(REB) 단지·평형과 R114 아파트·평형을 연결하는 운영 매핑 스크립트.

전체 처리 흐름
---------------
1. R114의 P_APT/P_APTSUB와 REB의 APT/ADDR/PYN 원천 데이터를 읽는다.
2. 법정동코드·번지를 정규화한 뒤 REB 단지를 R114 아파트코드와 매핑한다.
3. 단지 매핑 성공분을 대상으로 평형/타입, 전용·공용면적 순서로 평형을 매핑한다.
4. 각 단계에서 실제로 선택된 P_APTSUB 행을 매핑 이력으로 만든다.
5. 현재 REB 단지코드+평코드 모집단 안에서만 기존 OLD 매핑을 유지한다.
6. P_APTSUB에 실제 존재하는 R114 코드+평형+타입 조합만 NEW 후보로 채택한다.
7. 동일 R114 DB PK가 여러 REB 단위에 배정되는 모호한 NEW 후보는 제외한다.
8. 검증된 NEW와 동일한 R114 PK의 OLD만 교체하고, 다른 OLD 조합은 보존한다.
9. 모집단 이탈, P_APTSUB 불일치, 최종 DB PK 중복을 검증한 뒤 결과를 저장한다.

핵심 키
-------
- REB 매핑 단위: 단지코드 + 평코드
- DB 적재 PK: r114_물건종류코드 + r114_기본정보코드 + r114_평형 + r114_평형타입

주의
----
- 현재 REB 모집단 밖 OLD는 최종 결과에서 제외한다.

"""

import pandas as pd
import numpy as np
from datetime import datetime
import pymysql
import os
import re
from rapidfuzz import process, fuzz

os.chdir(r'C:\Users\USER\Desktop\jw\KB,REB매핑\미매핑리스트')

# =============================================================================
# STEP 1. R114 원천 데이터 로드
# 목적: 단지 기본정보(P_APT)와 단지별 평형정보(P_APTSUB)를 JOIN
# 산출: p_apt_merged
# =============================================================================
### 1. 114테이블 apt, aptsub 가져온 후 merge
try:
    conn = pymysql.connect(
        host="218.237.65.225",
        port=3306,
        user="wjd2165_dev",
        password="K5jqKGWFZAg2RvT",
        database="moduintra"
    )
    print("MariaDB에 연결되었습니다.")

    cursor = conn.cursor()

    # 1. p_apt
    query1 = "SELECT * FROM moduintra.p_apt;" # 40221
    cursor.execute(query1)
    rows1 = cursor.fetchall()
    columns1 = [column[0] for column in cursor.description]
    p_apt = pd.DataFrame.from_records(rows1, columns=columns1)

    # 2. p_aptsub
    query2 = "SELECT * FROM moduintra.p_aptsub;" # 174047
    cursor.execute(query2)
    rows2 = cursor.fetchall()
    columns2 = [column[0] for column in cursor.description]
    p_aptsub = pd.DataFrame.from_records(rows2, columns=columns2)

finally:
    cursor.close()
    conn.close()

p_apt_merged = p_apt.merge(p_aptsub, on = '아파트코드', how = 'left') # 174046행

# =============================================================================
# STEP 2. REB 원천 데이터 로드
# 목적: REB 단지, 주소, 평형 데이터를 각각 읽어 현재 매핑 모집단을 준비
# 산출: 한국감정원_merged2(단지, 주소, 평형 JOIN)
# =============================================================================
### 2. REB 단지정보, 평형정보 가져온 후 merge
try:
    conn = pymysql.connect(
        host="218.237.65.224",
        port=3306,
        user="wjd2165_dev",
        password="K5jqKGWFZAg2RvT",
        database="moduwww"
    )
    print("MariaDB에 연결되었습니다.")

    cursor = conn.cursor()

    # 1. 한국감정원_APT
    query1 = "SELECT * FROM moduwww.한국감정원_APT;" # 23595
    cursor.execute(query1)
    rows1 = cursor.fetchall()
    columns1 = [column[0] for column in cursor.description]
    한국감정원_APT = pd.DataFrame.from_records(rows1, columns=columns1)

    # 2. 한국감정원_ADDR
    query2 = "SELECT * FROM moduwww.한국감정원_ADDR;" # 73272
    cursor.execute(query2)
    rows2 = cursor.fetchall()
    columns2 = [column[0] for column in cursor.description]
    한국감정원_ADDR = pd.DataFrame.from_records(rows2, columns=columns2)
    
    # 3. 한국감정원_PYN
    query2 = "SELECT * FROM moduwww.한국감정원_PYN;" # 73272
    cursor.execute(query2)
    rows2 = cursor.fetchall()
    columns2 = [column[0] for column in cursor.description]
    한국감정원_PYN = pd.DataFrame.from_records(rows2, columns=columns2)   

finally:
    cursor.close()
    conn.close()


# =============================================================================
# STEP 3. 법정동코드 기준정보 로드
# 목적: R114 주소 문자열을 REB와 공통 비교 가능한 법정동코드로 변환하기 위한 주소 기준 테이블
# 처리: REB/R114 주소 컬럼명 통일을 위해 '상세리'를 '주소상세'로 변경한다.
# =============================================================================
try:
    conn = pymysql.connect(
        host="218.237.65.224",
        port=3306,
        user="wjd2165_dev",
        password="K5jqKGWFZAg2RvT",
        database="moduwww"
    )
    print("MariaDB에 연결되었습니다.")

    cursor = conn.cursor()

    # 1. p_apt
    query1 = "SELECT * FROM moduwww.주소정보_법정동코드;" # 40221
    cursor.execute(query1)
    rows1 = cursor.fetchall()
    columns1 = [column[0] for column in cursor.description]
    주소정보_법정동코드 = pd.DataFrame.from_records(rows1, columns=columns1)

finally:
    cursor.close()
    conn.close()

주소정보_법정동코드.rename(columns = {'상세리':'주소상세'}, inplace = True)

# REB 단지정보와 주소정보를 행정구역 코드로 INNER JOIN한다.
# 주소 코드가 일치하지 않는 단지는 이후 REB 매핑 모집단에 포함되지 않는다.
# 1. APT + ADDR
한국감정원_merged = pd.merge(한국감정원_APT,한국감정원_ADDR,how="inner",
    left_on=["시도코드", "시군구코드", "구코드", "동코드", "리코드"],
    right_on=["시도코드", "시군구코드", "구코드", "읍면동코드", "리코드"]
)

# 주소가 결합된 REB 단지에 평형정보를 단지코드로 INNER JOIN한다.
# 한국감정원_merged2는 이후 '현재 REB 단지코드+평코드 모집단'의 원천이다.
# 2. + PYN
한국감정원_merged2 = pd.merge(한국감정원_merged,한국감정원_PYN,how="inner",on="단지코드") # 한국부동산원 매핑 대상 테이블


# =============================================================================
# STEP 4. 단지 매핑용 컬럼 선별 및 1차 전처리
# 목적: 원천 테이블의 불필요한 컬럼을 제거, 단지 매칭에 필요한 주소·명칭·세대수·면적 컬럼만 남긴다.
# 처리:
# - REB 단지명 '도시형'제외
# - REB 총세대수를 계산
# =============================================================================
### 3. p_apt_merged, 한국감정원_merged2 에서 매핑에 필요한 칼럼만 고르기
apt_cols = ['아파트코드','평형','평형타입','아파트명','총세대수','세대수','분양세대수','도시','구시군','구','읍면동','주소상세','번지','토지총면적','연면적'
            ,'건축면적','면적분포','세대별전용면적','주택형','세대별주거공용면적','세대별기타공용면적','기타공부면적','기타번지']

p_apt_merged2 = p_apt_merged[apt_cols]

reb_cols = ['단지코드','평코드','시도명','시군구명','구명','읍면동명','리명','번지','단지명','평형','평타입','시도코드','시군구코드','구코드','동코드','리코드','면적','공용면적','전용면적','대지면적',
            '세대수','평형별세대수']

한국감정원_merged3 = 한국감정원_merged2[reb_cols]

# 도생 제외
한국감정원_merged3 = 한국감정원_merged3[~한국감정원_merged3['단지명'].str.contains('도시형')]



# 평형별세대수를 이용해 총세대수 계산
한국감정원_merged3.rename(columns = {'세대수':'총세대수'}, inplace = True)
한국감정원_merged3['총세대수'] = 한국감정원_merged3.groupby('단지코드')['평형별세대수'].transform('sum')

# p_apt_merged2.rename(columns = {'주소상세':'상세리'}, inplace = True)

# 아파트코드 하나씩만 남김
p_apt_merged2 = p_apt_merged2.drop_duplicates(subset=['아파트코드']) # 170406 행 그대로


# =============================================================================
# STEP 5. R114 주소에 법정동코드 부여
# 목적: 도시/구시군/구/읍면동/주소상세 문자열을 기준으로 R114 단지에
#       법정동코드를 붙여 REB와 동일한 지역 키를 만든다.
# =============================================================================
### 4. 주소정보_법정동코드를 기준으로 p_apt_merged2에 법정동코드 매핑
addr_df = 주소정보_법정동코드
addr_cols = ['도시', '구시군', '구', '읍면동', '주소상세']
code_col = '법정동코드'

# 결측치와 공백을 정리해 주소 키를 통일
for c in addr_cols:
    p_apt_merged2[c] = p_apt_merged2[c].fillna('').astype(str).str.strip()
    addr_df[c] = addr_df[c].fillna('').astype(str).str.strip()

# 같은 주소키에 법정동코드가 중복될 경우 1건만 사용
addr_code_map = (
    addr_df[addr_cols + [code_col]]
    .dropna(subset=[code_col])
    .drop_duplicates(subset=addr_cols, keep='first')
)
# 법정동코드 매핑 완료
p_apt_merged2 = p_apt_merged2.merge(
    addr_code_map,
    how='left',
    on=addr_cols
)

# REB가 보유한 시도·시군구·구·동·리 코드를 이어 붙여 법정동코드를 만든다.
# 리코드는 두 자리로 맞추어 R114에 부여한 법정동코드와 형식을 통일한다.
### 5. 한국감정원 법정동코드 만들기
한국감정원_merged3['법정동코드'] = (
    한국감정원_merged3['시도코드'].fillna('').astype(str) +
    한국감정원_merged3['시군구코드'].fillna('').astype(str) +
    한국감정원_merged3['구코드'].fillna('').astype(str) +
    한국감정원_merged3['동코드'].fillna('').astype(str) +
    한국감정원_merged3['리코드'].fillna('').astype(str).str.zfill(2)
).str.strip()

# 단지 매핑은 평형 행이 아닌 단지 단위로 수행하므로 단지코드당 한 행만 남긴다.
# 평형 전체 행은 한국감정원_merged2에 보존되어 이후 평형 매핑에 다시 사용된다.
### 6. REB 단지코드 기준 중복제거
한국감정원_merged3 = 한국감정원_merged3.drop_duplicates(subset=['단지코드']) # 94194 -> 24192


# =============================================================================
# STEP 6. 지번 정규화
# 목적: '외 N필지', 공백, 복수 지번 표현의 차이를 제거해 지번 비교 성공률을 높인다.
# 처리:
# - 산 여부를 포함한 본번-부번 패턴만 추출
# - R114의 대표번지와 기타번지를 합쳐 하나의 후보 목록으로 만든다.
# - 중복 지번은 최초 등장 순서를 유지하며 제거한다.
# =============================================================================
### 7. 번지 정제
def clean_bunji(x):
    if pd.isna(x):
        return None
    
    x = str(x)
    
    # "외3필지", "외 2필지" 등 제거
    x = re.sub(r'외.*', '', x)
    
    # 번지 패턴 모두 추출 (산 포함)
    matches = re.findall(r'산?\d+(?:-\d+)?', x)
    
    if not matches:
        return None
    
    # 중복 제거 + 순서 유지
    return ','.join(dict.fromkeys(matches))

한국감정원_merged3['번지_clean'] = 한국감정원_merged3['번지'].apply(clean_bunji)

p_apt_merged2['번지_clean'] = p_apt_merged2['번지'].apply(clean_bunji)
p_apt_merged2['기타번지_clean'] = p_apt_merged2['기타번지'].apply(clean_bunji)



# 114데이터 - 번지, 기타번지 묶음. 이후 REB데이터가 114의 번지묶음에 들어있으면 있다고 판별
def merge_bunji(row):
    vals = []
    
    for col in ['번지_clean', '기타번지_clean']:
        if pd.notna(row[col]):
            vals.extend(row[col].split(','))
    
    if not vals:
        return None
    
    # 중복 제거 + 순서 유지
    return ','.join(dict.fromkeys(vals))

p_apt_merged2['번지_통합'] = p_apt_merged2.apply(merge_bunji, axis=1)

# 번지_통합 행에 적용하기
APT_exp = (
    p_apt_merged2
    .assign(번지_split=p_apt_merged2['번지_통합'].str.split(','))
    .explode('번지_split')
) # 행개수 40221 -> 48601

APT_exp['번지_split'] = APT_exp['번지_split'].str.strip()



# STEP 7. 단지 1차 매핑: 법정동코드 + 번지
# 🔥 set → dict로 변경 (아파트코드 포함)
# 법정동코드+지번을 R114 아파트코드로 빠르게 조회하기 위한 사전이다.
# 주의: 동일 법정동코드+지번에 여러 아파트코드가 있으면 dict 특성상 마지막 값이
# 남는다. 현재 로직의 동작을 설명하는 주석이며, 모호 후보 검수 시 확인이 필요하다.
apt_key_dict = dict(
    zip(
        zip(APT_exp['법정동코드'], APT_exp['번지_split']),
        APT_exp['아파트코드']
    )
)


# 🔥 함수 수정 (매칭 + 코드 반환)
def check_match(row):
    if pd.isna(row['번지_clean']):
        return pd.Series([0, None])
    
    bunjis = [b.strip() for b in str(row['번지_clean']).split(',')]
    
    for b in bunjis:
        key = (row['법정동코드'], b)
        if key in apt_key_dict:
            return pd.Series([1, apt_key_dict[key]])
    
    return pd.Series([0, None])


한국감정원_merged3[['매칭여부', '아파트코드']] = 한국감정원_merged3.apply(check_match, axis=1)

# 확인
한국감정원_merged3['매칭여부'].value_counts() # 22773 / 24192 (94% 붙음)


# =============================================================================
# STEP 8. 단지 2차 매핑: 법정동코드 + 단지명 + 총세대수
# 대상: 1차 지번 매핑 실패 단지
# 조건: 동일 지역·동일 명칭·동일 총세대수 조합에서 R114 아파트코드가 유일할 때만
#       매핑한다. 같은 조건의 후보가 여러 단지이면 오매핑 방지를 위해 제외한다.
# =============================================================================
### 7. 아파트명으로 추가 매핑 진행 ----- 세대수 까지 해서 세대수도 같아야 매핑하도록
한국감정원_merged3.rename(columns={'단지명':'아파트명'}, inplace=True)

# 1) 1차 매핑에서 남은 미매핑 단지만 대상으로 추가 매핑 진행
한국감정원_merged4 = 한국감정원_merged3[한국감정원_merged3['매칭여부'] == 0].copy().reset_index(drop=True)


match_keys = ['법정동코드', '아파트명', '총세대수']

# 3) 114 매핑 후보
apt_name_key_map = (
    p_apt_merged2[match_keys + ['아파트코드']]
    .query("법정동코드 != '' and 아파트명 != ''")
    .dropna(subset=['아파트코드'])
    .drop_duplicates()
)

# 키별 후보 수 계산 (유일 후보만 허용)
cand_cnt = (
    apt_name_key_map.groupby(match_keys, dropna=False)['아파트코드']
    .nunique()
    .reset_index(name='후보수')
)


한국감정원_merged4['총세대수'] = 한국감정원_merged4['총세대수'].astype('float64')

# 4) 병합
한국감정원_merged4 = 한국감정원_merged4.merge(cand_cnt, how='left', on=match_keys)
한국감정원_merged4 = 한국감정원_merged4.merge(
    apt_name_key_map, how='left', on=match_keys, suffixes=('', '_114')
)

# 5) 반영
exact_mask = (한국감정원_merged4['아파트코드_114'].notna()) & (한국감정원_merged4['후보수'] == 1)
한국감정원_merged4.loc[exact_mask, '아파트코드'] = 한국감정원_merged4.loc[exact_mask, '아파트코드_114']
한국감정원_merged4.loc[exact_mask, '매칭여부'] = 1
한국감정원_merged4.loc[exact_mask, '매핑방식'] = '법정동코드+아파트명(원본)+총세대수' # 59개 추가



# =============================================================================
# STEP 9. 단지 3차 매핑: 같은 법정동코드 내 단지명 유사도
# 5) 유사일치 매핑 (rapidfuzz 기반)
#    기준: 같은 법정동코드 내 후보만 비교
#    선택 조건:
#      - 최고점수 >= threshold
#      - 1,2등 점수차 >= margin

threshold = 80
margin = 5

# 미매핑 대상 + row_id
remain_df = (
    한국감정원_merged4[한국감정원_merged4['매칭여부'] == 0][['법정동코드', '아파트명']]
    .copy()
    .reset_index()
    .rename(columns={'index': 'row_id'})
)

# 114 후보 풀: 같은 법정동코드 내에서만 후보 비교
apt_sim_pool = (
    p_apt_merged2[['법정동코드', '아파트코드', '아파트명']]
    .copy()
)
apt_sim_pool['법정동코드'] = apt_sim_pool['법정동코드'].fillna('').astype(str).str.strip()
apt_sim_pool['아파트명'] = apt_sim_pool['아파트명'].fillna('').astype(str).str.strip()
apt_sim_pool = (
    apt_sim_pool
    .query("법정동코드 != '' and 아파트명 != ''")
    .dropna(subset=['아파트코드'])
    .drop_duplicates(subset=['법정동코드', '아파트코드', '아파트명'])
)

grp = apt_sim_pool.groupby('법정동코드', dropna=False)

# 단지 3차 매핑: 같은 법정동코드 안에서 단지명 유사도를 비교한다.
# 최고점이 threshold 이상이고, 2위와의 점수차가 margin 이상일 때만 채택한다.
# 후보가 하나뿐이면 2위가 없으므로 최고점이 threshold를 넘으면 채택 가능하다.
def fuzzy_match_one(row, threshold=80, margin=5):
    key = row['법정동코드']
    q = str(row['아파트명']) if pd.notna(row['아파트명']) else ''

    if key not in grp.groups or q.strip() == '':
        return pd.Series([None, None, None, 0, 0, '후보없음'])

    cand = grp.get_group(key).reset_index(drop=True)
    choices = cand['아파트명'].tolist()

    top2 = process.extract(q, choices, scorer=fuzz.WRatio, limit=2)
    if not top2:
        return pd.Series([None, None, None, len(cand), 0, '후보없음'])

    matched_name, best_score, best_idx = top2[0]
    similar_cnt = sum(score >= threshold for _, score, _ in top2)

    if best_score < threshold:
        return pd.Series([
            None, matched_name, best_score, len(cand), similar_cnt, '임계치미달'
        ])

    if len(top2) > 1 and (best_score - top2[1][1]) < margin:
        return pd.Series([
            None, matched_name, best_score, len(cand), similar_cnt, '점수차미달'
        ])

    apt_code = cand.iloc[best_idx]['아파트코드']
    return pd.Series([
        apt_code, matched_name, best_score, len(cand), similar_cnt, '매칭'
    ])

remain_df[['아파트코드_유사','매칭아파트명_114','매칭점수','후보수','유사후보개수','판정']] = (
    remain_df.apply(
        fuzzy_match_one,
        axis=1,
        threshold=threshold,
        margin=margin,
    )
)

# 같은 법정동코드 내 복수 후보 또는 점수차 미달 제외 리스트
excluded_ambiguous = remain_df[remain_df['판정'].isin(['유사후보복수', '점수차미달'])].copy()

print('유사도 모호 후보 제외 건수:', len(excluded_ambiguous))
print(remain_df['판정'].value_counts(dropna=False))

# 유사매핑 성공건 반영
sim_ok = remain_df['아파트코드_유사'].notna()
sim_map = remain_df.loc[sim_ok, ['row_id', '아파트코드_유사', '매칭점수']].set_index('row_id')

sim_target = 한국감정원_merged4.index.intersection(sim_map.index)
한국감정원_merged4.loc[sim_target, '아파트코드'] = sim_map.loc[sim_target, '아파트코드_유사'].values
한국감정원_merged4.loc[sim_target, '매칭여부'] = 1
한국감정원_merged4.loc[sim_target, '매핑방식'] = '유사일치_rapidfuzz'
한국감정원_merged4.loc[sim_target, '매칭점수'] = sim_map.loc[sim_target, '매칭점수'].values  # 254건 추가

(한국감정원_merged4['매핑방식'] == '유사일치_rapidfuzz').sum()
#########################################

# =============================================================================
# STEP 10. 단지 매핑 결과 통합
# 1,2,3 단계에서 성공한 단지를 합쳐 단지코드별 R114
# 아파트코드를 확정한다. 이 결과가 뒤의 평형 매핑 대상과 아파트코드를 결정한다.
# =============================================================================
# 최종 매칭 성공한 단지
# 1) 성공 데이터 분리
df_suc_base = 한국감정원_merged3[한국감정원_merged3['매칭여부'] == 1].copy()
df_suc_add  = 한국감정원_merged4[한국감정원_merged4['매칭여부'] == 1].copy()

# 2) base에 매핑방식 부여
df_suc_base['매핑방식'] = '번지_기타번지_매핑'

# 3) 사용할 컬럼(공통 + 매핑방식)
use_cols = [
    '단지코드', '평코드', '시도명', '시군구명', '구명', '읍면동명', '리명', '번지', '아파트명',
    '평형', '평타입', '시도코드', '시군구코드', '구코드', '동코드', '리코드',
    '면적', '공용면적', '전용면적', '대지면적', '총세대수', '평형별세대수',
    '법정동코드', '번지_clean', '매칭여부', '아파트코드', '매핑방식'
]

# 4) 혹시 중복 컬럼명(예: 평코드 중복) 제거 후 필요한 컬럼만 선택
df_suc_base = df_suc_base.loc[:, ~df_suc_base.columns.duplicated()]
df_suc_add  = df_suc_add.loc[:, ~df_suc_add.columns.duplicated()]

df_suc_base = df_suc_base[use_cols].copy()
df_suc_add  = df_suc_add[use_cols].copy()

reb_danji_suc = pd.concat([df_suc_base, df_suc_add], axis=0, ignore_index=True)

reb_danji_suc['평코드'].nunique()

df_suc_base['단지코드'].nunique()
df_suc_base['아파트코드'].nunique()

df_suc_add['단지코드'].nunique()
df_suc_add['아파트코드'].nunique()

reb_danji_suc['아파트코드'].value_counts()

# 단지 매핑 3단계를 모두 통과하지 못한 REB 단지를 별도로 집계한다.
# 최종 매핑 실패 단지 리스트
# 기준: 1차(번지) 실패 + 2/3차(정확/유사)에서도 끝까지 실패한 단지

df_fail_final = 한국감정원_merged4[한국감정원_merged4['매칭여부'] == 0].copy()

# 성공과 동일한 스키마로 맞추기 위해 매핑방식 보강
df_fail_final['매핑방식'] = df_fail_final.get('매핑방식', '').fillna('')
df_fail_final.loc[df_fail_final['매핑방식'] == '', '매핑방식'] = '최종미매핑'

# 성공과 같은 컬럼 세트 사용
df_fail_final = df_fail_final.loc[:, ~df_fail_final.columns.duplicated()]
fail_cols = [c for c in use_cols if c in df_fail_final.columns]
reb_danji_fail = df_fail_final[fail_cols].copy()


reb_danji_fail = reb_danji_fail.reset_index(drop=True)


##

'''
<단지 매핑 탈락 사유>
단지 미매핑 전체: 1,080건

지번 정제 불가/지번 누락
법정동코드는 같지만 단지명 불일치 다수
'''


'''기존의 매핑 테이블과 비교(단지)'''
# 기존 수기매핑테이블 - 한국감정원_R114_기본정보매핑
try:
    conn = pymysql.connect(
        host="218.237.65.224",
        port=3306,
        user="wjd2165_dev",
        password="K5jqKGWFZAg2RvT",
        database="moduwww"
    )
    print("MariaDB에 연결되었습니다.")

    cursor = conn.cursor()

    # 1. p_apt
    query1 = "SELECT * FROM moduwww.한국감정원_R114_기본정보매핑;" # 40221
    cursor.execute(query1)
    rows1 = cursor.fetchall()
    columns1 = [column[0] for column in cursor.description]
    한국감정원_R114_기본정보매핑 = pd.DataFrame.from_records(rows1, columns=columns1)

finally:
    cursor.close()
    conn.close()

# 한국감정원_R114_기본정보매핑 = pd.read_excel(r"C:\Users\USER\Desktop\jw\KB,REB매핑\테이블백업\260529_KB,REB매핑테이블백업.xlsx")

# 전체 매칭되어야할 reb 단지 리스트
한국감정원_merged2

#현시점 reb 매핑 성공한 단지/평형
tmps = 한국감정원_R114_기본정보매핑[['r114_기본정보코드','r114_평형','r114_평형타입','단지코드','평코드']].drop_duplicates(subset = ['단지코드','평코드'])

tmps['단지코드'] = tmps['단지코드'].astype('Int64')
tmps['평코드'] = tmps['평코드'].astype('Int64')

한국감정원_merged2['단지코드'] = 한국감정원_merged2['단지코드'].astype('Int64')
한국감정원_merged2['평코드'] = 한국감정원_merged2['평코드'].astype('Int64')


reb_r114_map = pd.merge(한국감정원_merged2, tmps,
                       left_on = ['단지코드','평코드'],
                       right_on = ['단지코드','평코드'],how='inner')


print('reb 전체 단지수:' + str(len(한국감정원_merged2.drop_duplicates(subset=['단지코드']))))
print('reb 기존 수기 매핑 성공 단지수:' + str(len(reb_r114_map[reb_r114_map['단지코드'].notnull()].drop_duplicates(subset=['단지코드']))))
print('reb 고도화 후 매핑 성공 단지수:', (한국감정원_merged3['매칭여부'] == 1).sum() + (한국감정원_merged4['매칭여부'] == 1).sum())


'''
reb 전체 단지수 : 24192 : 
reb 기존 수기 매핑 성공 단지수 : 22655
reb 고도화 후 매핑 성공 단지수 :23085
'''


# R114코드를 reb 단지평형 작업할때 key로 사용할것.
'''단지평형 매핑 시작'''

# =============================================================================
# STEP 11. 평형 매핑용 테이블 준비
# 처리:
# - REB는 매핑 성공 단지만 남긴다.
# - 평형/면적과 평형타입으로 비교 키를 통일한다.
# =============================================================================
### 8. 단지평형 매핑 준비 (아파트코드 기반)
p_apt_merged2_dp = p_apt_merged[apt_cols].copy()
한국감정원_merged3_dp = 한국감정원_merged2[reb_cols].copy()

# 단지 매핑 성공 결과에서 단지코드-아파트코드 가져오기
danji_code_map = (
    reb_danji_suc[['단지코드', '아파트코드']]
    .dropna(subset=['단지코드', '아파트코드'])
    .drop_duplicates(subset=['단지코드'], keep='first')
)

danji_code_map['단지코드'] = danji_code_map['단지코드'].astype('Int64')

한국감정원_merged3_dp = 한국감정원_merged3_dp.merge(
    danji_code_map,
    on='단지코드',
    how='left'
)

# 단지 매핑 성공건만 단지평형 대상으로 사용 94194 -> 89813
한국감정원_merged3_dp = 한국감정원_merged3_dp[한국감정원_merged3_dp['아파트코드'].notna()].copy()

# 컬럼 보정
if '평형타입' not in 한국감정원_merged3_dp.columns and '평타입' in 한국감정원_merged3_dp.columns:
    한국감정원_merged3_dp['평형타입'] = 한국감정원_merged3_dp['평타입']
if '전용면적' not in p_apt_merged2_dp.columns and '세대별전용면적' in p_apt_merged2_dp.columns:
    p_apt_merged2_dp['전용면적'] = p_apt_merged2_dp['세대별전용면적']
if '전용면적' not in 한국감정원_merged3_dp.columns and '면적' in 한국감정원_merged3_dp.columns:
    한국감정원_merged3_dp['전용면적'] = 한국감정원_merged3_dp['면적']

# 비교용 키 정규화
for df in [p_apt_merged2_dp, 한국감정원_merged3_dp]:
    df['아파트코드'] = df['아파트코드'].fillna('').astype(str).str.strip()
    df['평형'] = pd.to_numeric(df['평형'], errors='coerce')
    df['평형타입'] = df['평형타입'].fillna('').astype(str).str.strip().str.upper()
    df['전용면적'] = pd.to_numeric(df['전용면적'], errors='coerce')

print('단지평형 대상(REB):', len(한국감정원_merged3_dp))

# =============================================================================
# STEP 12-1. 평형 1차 매핑: 아파트코드 + 평형 + 평형타입 
# =============================================================================
### 10. 1차 매핑: 아파트코드 + 평형 + 평형타입
key1 = ['아파트코드', '평형', '평형타입']

# 114의 고유 키 집합 생성
apt_key1_df = (
    p_apt_merged2_dp[key1]
    .query("아파트코드 != '' and 평형타입 != ''")
    .dropna(subset=['평형'])
    .drop_duplicates()
)

apt_key1_set = set(map(tuple, apt_key1_df[key1].to_numpy()))

# lock set for already-used 114 pk
used_pk = set()

# REB 1차 매핑 여부
한국감정원_merged3_dp['매핑여부1'] = (
    한국감정원_merged3_dp[key1]
    .apply(lambda x: (x['아파트코드'], x['평형'], x['평형타입']) in apt_key1_set, axis=1)
    .astype(int)
)

# lock pk from step1 success
step1_ok = 한국감정원_merged3_dp[한국감정원_merged3_dp['매핑여부1'] == 1].copy()
if len(step1_ok) > 0:
    step1_pk = set(
        zip(
            step1_ok[key1[0]].astype(str).str.strip(),
            step1_ok[key1[1]],
            step1_ok[key1[2]].fillna('').astype(str).str.strip().str.upper(),
        )
    )
    used_pk.update(step1_pk)

print('[아파트코드 + 평형 + 평형타입] 기준 매핑 완료')
print('1차 매핑 성공:', int((한국감정원_merged3_dp['매핑여부1'] == 1).sum())) # 18706
print('1차 매핑 실패:', int((한국감정원_merged3_dp['매핑여부1'] == 0).sum())) # 71107


# =============================================================================
# STEP 12-2. 평형 1.5차 매핑: 아파트코드 + 전용면적 + 공용면적
# 대상: 평형+타입 정확일치 실패 행
# 처리:
# - REB 면적은 저장 단위를 맞추기 위해 100을 곱한 뒤 소수 둘째 자리로 반올림
# - 동일 아파트 안에서 전용+공용면적 조합이 P_APTSUB 기준 1건인 경우만 채택
# =============================================================================
### 10-2 아파트코드 + 전용면적 + 공용면적 작업 추가

# 10-1(아파트코드+평형+평형타입) 실패건만 대상
한국감정원_merged3_dp_mid = 한국감정원_merged3_dp[한국감정원_merged3_dp['매핑여부1'] == 0].copy()

# 공용면적 컬럼 보정
# REB: 공용면적
# 114: 세대별기타공용면적
if '세대별기타공용면적' not in p_apt_merged2_dp.columns:
    raise ValueError("p_apt_merged2_dp에 '세대별기타공용면적' 컬럼이 없습니다.")

# 비교용 숫자 컬럼 생성
p_apt_merged2_dp['전용면적_num'] = pd.to_numeric(p_apt_merged2_dp['전용면적'], errors='coerce')
p_apt_merged2_dp['공용면적_num'] = pd.to_numeric(p_apt_merged2_dp['세대별기타공용면적'], errors='coerce')

한국감정원_merged3_dp_mid['전용면적_num'] = pd.to_numeric(한국감정원_merged3_dp_mid['전용면적'], errors='coerce')
한국감정원_merged3_dp_mid['공용면적_num'] = pd.to_numeric(한국감정원_merged3_dp_mid['공용면적'], errors='coerce')

# 운영 기준(기존 11번과 동일): REB*100 / 114
p_apt_merged2_dp['전용_cmp'] = p_apt_merged2_dp['전용면적_num'].round(2)
p_apt_merged2_dp['공용_cmp'] = p_apt_merged2_dp['공용면적_num'].round(2)

한국감정원_merged3_dp_mid['전용_cmp'] = (한국감정원_merged3_dp_mid['전용면적_num'] * 100).round(2)
한국감정원_merged3_dp_mid['공용_cmp'] = (한국감정원_merged3_dp_mid['공용면적_num'] * 100).round(2)

key3 = ['아파트코드', '전용_cmp', '공용_cmp']

# 114 기준 key가 unique(1건)인 경우만 사용
apt_key3_cnt = (
    p_apt_merged2_dp[key3]
    .query("아파트코드 != ''")
    .dropna(subset=['전용_cmp', '공용_cmp'])
    .value_counts()
    .reset_index(name='cnt')
)

apt_key3_unique = apt_key3_cnt[apt_key3_cnt['cnt'] == 1][key3].copy()
apt_key3_unique_set = set(map(tuple, apt_key3_unique.to_numpy()))

# 매핑 수행
한국감정원_merged3_dp_mid['매핑여부1_5'] = (
    한국감정원_merged3_dp_mid[key3]
    .apply(lambda x: (x['아파트코드'], x['전용_cmp'], x['공용_cmp']) in apt_key3_unique_set, axis=1)
    .astype(int)
)

한국감정원_merged3_dp_mid['매핑방식1_5'] = ''
한국감정원_merged3_dp_mid.loc[한국감정원_merged3_dp_mid['매핑여부1_5'] == 1, '매핑방식1_5'] = '아파트코드+전용면적+공용면적(unique key)'

# exclude already-used pk from step1.5 success
if len(used_pk) > 0:
    mid_pk = list(zip(
        한국감정원_merged3_dp_mid[key1[0]].astype(str).str.strip(),
        한국감정원_merged3_dp_mid[key1[1]],
        한국감정원_merged3_dp_mid[key1[2]].fillna('').astype(str).str.strip().str.upper(),
    ))
    allow_mask_15 = [pk not in used_pk for pk in mid_pk]
    allow_mask_15 = pd.Series(allow_mask_15, index=한국감정원_merged3_dp_mid.index)
    drop_mask_15 = (한국감정원_merged3_dp_mid['매핑여부1_5'] == 1) & (~allow_mask_15)
    한국감정원_merged3_dp_mid.loc[drop_mask_15, '매핑여부1_5'] = 0
    한국감정원_merged3_dp_mid.loc[drop_mask_15, '매핑방식1_5'] = ''

# lock pk from step1.5 success
step15_ok = 한국감정원_merged3_dp_mid[한국감정원_merged3_dp_mid['매핑여부1_5'] == 1].copy()
if len(step15_ok) > 0:
    step15_pk = set(zip(
        step15_ok[key1[0]].astype(str).str.strip(),
        step15_ok[key1[1]],
        step15_ok[key1[2]].fillna('').astype(str).str.strip().str.upper(),
    ))
    used_pk.update(step15_pk)

print('[아파트코드+전용면적+공용면적] 매핑 완료')
print('성공:', int((한국감정원_merged3_dp_mid['매핑여부1_5'] == 1).sum()))
print('실패:', int((한국감정원_merged3_dp_mid['매핑여부1_5'] == 0).sum()))

# =============================================================================
# STEP 12-3. 평형 2차 매핑: 아파트코드 + 전용면적
# 대상: 1차와 1.5차 모두 실패한 행
# 처리 순서:
# 1) P_APTSUB에서 아파트코드+전용면적이 유일한 후보만 준비
# 2) 면적 정확일치를 먼저 적용
# 3) 미매핑 행에 한해 ±0.01, 이어서 ±0.02 허용오차를 적용
# =============================================================================
### 11. 2차 매핑: 아파트코드 + 전용면적 (114 unique key만 사용, 정확일치 -> 오차허용 0.01 -> 0.02)

# 10-2까지 실패한 건만 대상으로 2차 진행
한국감정원_merged3_dp2 = 한국감정원_merged3_dp_mid[한국감정원_merged3_dp_mid['매핑여부1_5'] == 0].copy()

# 비교용 전용면적 생성 (운영 기준: REB*100 / 114)
p_apt_merged2_dp['area_cmp'] = pd.to_numeric(p_apt_merged2_dp['전용면적'], errors='coerce').round(2)
한국감정원_merged3_dp2['area_cmp'] = (pd.to_numeric(한국감정원_merged3_dp2['전용면적'], errors='coerce') * 100).round(2)

# 114 기준 [아파트코드 + 전용면적] key 빈도 계산
apt_key2_cnt = (
    p_apt_merged2_dp[['아파트코드', 'area_cmp']]
    .query("아파트코드 != ''")
    .dropna(subset=['area_cmp'])
    .value_counts()
    .reset_index(name='cnt')
)

# unique key만 매핑 후보로 사용
apt_key2_unique_df = apt_key2_cnt[apt_key2_cnt['cnt'] == 1][['아파트코드', 'area_cmp']].copy()
apt_key2_unique_set = set(map(tuple, apt_key2_unique_df[['아파트코드', 'area_cmp']].to_numpy()))

# 정확일치 (unique key만)
한국감정원_merged3_dp2['매핑여부2'] = (
    한국감정원_merged3_dp2[['아파트코드', 'area_cmp']]
    .apply(lambda x: (x['아파트코드'], x['area_cmp']) in apt_key2_unique_set, axis=1)
    .astype(int)
)
한국감정원_merged3_dp2['매핑방식2'] = ''
한국감정원_merged3_dp2['매핑오차'] = np.nan
한국감정원_merged3_dp2.loc[한국감정원_merged3_dp2['매핑여부2'] == 1, '매핑방식2'] = '정확일치(unique key)'
한국감정원_merged3_dp2.loc[한국감정원_merged3_dp2['매핑여부2'] == 1, '매핑오차'] = 0.0

# 오차허용 매핑 (unique key 집합 내에서만)
for tol in [0.01, 0.02]:
    remain = 한국감정원_merged3_dp2[
        (한국감정원_merged3_dp2['매핑여부2'] == 0)
        & (한국감정원_merged3_dp2['아파트코드'] != '')
        & (한국감정원_merged3_dp2['area_cmp'].notna())
    ][['아파트코드', 'area_cmp']].copy()

    if len(remain) == 0:
        continue

    remain = remain.reset_index().rename(columns={'index': 'reb_idx'})

    # 후보도 unique key만 사용
    cand = remain.merge(
        apt_key2_unique_df,
        on='아파트코드',
        how='left',
        suffixes=('_reb', '_apt')
    )
    cand['abs_diff'] = (cand['area_cmp_reb'] - cand['area_cmp_apt']).abs()
    cand = cand[cand['abs_diff'] <= tol].copy()

    if len(cand) == 0:
        continue

    # 같은 REB 행에 후보 여러 개면 최소 오차 1건만 채택
    best = cand.sort_values(['reb_idx', 'abs_diff']).drop_duplicates(subset=['reb_idx'], keep='first')
    idx = best['reb_idx'].values

    한국감정원_merged3_dp2.loc[idx, '매핑여부2'] = 1
    한국감정원_merged3_dp2.loc[idx, '매핑오차'] = best['abs_diff'].values
    한국감정원_merged3_dp2.loc[idx, '매핑방식2'] = '허용오차±0.01(unique key)' if tol == 0.01 else '허용오차±0.02(unique key)'

print('[아파트코드 + 전용면적] 기준 매핑 완료 (114 unique key만 사용)')
print('2차 매핑 성공:', int((한국감정원_merged3_dp2['매핑여부2'] == 1).sum()))
print('2차 매핑 실패:', int((한국감정원_merged3_dp2['매핑여부2'] == 0).sum()))
print('[진단] 114 전체 key 수:', len(apt_key2_cnt))
print('[진단] 114 unique key 수:', len(apt_key2_unique_df))
print('[진단] 정확일치 건수:', int((한국감정원_merged3_dp2['매핑방식2'] == '정확일치(unique key)').sum()))
print('[진단] 허용오차±0.01 건수:', int((한국감정원_merged3_dp2['매핑방식2'] == '허용오차±0.01(unique key)').sum()))
print('[진단] 허용오차±0.02 건수:', int((한국감정원_merged3_dp2['매핑방식2'] == '허용오차±0.02(unique key)').sum()))

# exclude already-used pk from step2 success
if len(used_pk) > 0:
    step2_pk_all = list(zip(
        한국감정원_merged3_dp2[key1[0]].astype(str).str.strip(),
        한국감정원_merged3_dp2[key1[1]],
        한국감정원_merged3_dp2[key1[2]].fillna('').astype(str).str.strip().str.upper(),
    ))
    allow_mask_2 = [pk not in used_pk for pk in step2_pk_all]
    allow_mask_2 = pd.Series(allow_mask_2, index=한국감정원_merged3_dp2.index)
    drop_mask_2 = (한국감정원_merged3_dp2['매핑여부2'] == 1) & (~allow_mask_2)
    한국감정원_merged3_dp2.loc[drop_mask_2, '매핑여부2'] = 0
    한국감정원_merged3_dp2.loc[drop_mask_2, '매핑방식2'] = ''
    한국감정원_merged3_dp2.loc[drop_mask_2, '매핑오차'] = np.nan

# lock pk from step2 success
step2_ok = 한국감정원_merged3_dp2[한국감정원_merged3_dp2['매핑여부2'] == 1].copy()
if len(step2_ok) > 0:
    step2_pk = set(zip(
        step2_ok[key1[0]].astype(str).str.strip(),
        step2_ok[key1[1]],
        step2_ok[key1[2]].fillna('').astype(str).str.strip().str.upper(),
    ))
    used_pk.update(step2_pk)

'''기존의 매핑 테이블과 비교(단지평형)'''
# 전체 매칭되어야할 reb 단지 리스트
한국감정원_merged2

#현시점 reb 매핑 성공한 단지/평형
tmps2 = 한국감정원_R114_기본정보매핑[['r114_기본정보코드','r114_평형','r114_평형타입','단지코드','평코드']].drop_duplicates(subset = ['단지코드','평코드'])

tmps2['단지코드'] = tmps2['단지코드'].astype('Int64')
tmps2['평코드'] = tmps2['평코드'].astype('Int64')

reb_r114_map2 = pd.merge(한국감정원_merged2, tmps2,
                       left_on = ['단지코드','평코드'],
                       right_on = ['단지코드','평코드'],how='inner')

print('reb 전체 단지수:' + str(len(한국감정원_merged2.drop_duplicates(subset=['단지코드','평코드']))))
print('reb 기존 수기 매핑 성공 단지수:' + str(len(reb_r114_map2[(reb_r114_map2['단지코드'].notnull()) & (reb_r114_map2['평코드'].notnull())].drop_duplicates(subset=['단지코드','평코드']))))
print(
    'reb 고도화 후 매핑 성공 단지평형수:',
    int((한국감정원_merged3_dp['매핑여부1'] == 1).sum())
    + int((한국감정원_merged3_dp_mid['매핑여부1_5'] == 1).sum())
    + int((한국감정원_merged3_dp2['매핑여부2'] == 1).sum())
)


(한국감정원_merged3_dp['매핑여부1'] == 1).sum()
(한국감정원_merged3_dp2['매핑여부2'] == 1).sum()

'''
reb 전체 단지평형수 : 94194 
reb 기존 수기 매핑 성공 단지수 : 80846
reb 고도화 후 매핑 성공 단지수 : 82460
'''

# =============================================================================
# STEP 13. 평형 매핑 이력 생성
# 목적: 각 성공 REB 단위가 P_APTSUB의 어느 실제 행과 어떤 단계로 연결됐는지
# =============================================================================
### 12. 단지평형 매핑 이력 테이블 생성 (아파트코드 기반, 단계별 매핑만 반영)

reb_base = 한국감정원_merged3_dp.copy()          # 10단계 대상
reb_mid = 한국감정원_merged3_dp_mid.copy()        # 10-2단계 대상
reb_step2 = 한국감정원_merged3_dp2.copy()         # 11단계 대상
apt_base = p_apt_merged2_dp.copy()

# -----------------------------
# 0) 114 보조 컬럼 준비
# -----------------------------
if '세대별전용면적' not in apt_base.columns and '전용면적' in apt_base.columns:
    apt_base['세대별전용면적'] = apt_base['전용면적']
for c in ['도시', '구시군', '구', '읍면동', '주소상세', '주택형', '평형', '평형타입', '전용면적', '세대별기타공용면적']:
    if c not in apt_base.columns:
        apt_base[c] = np.nan

apt_base['전용_num'] = pd.to_numeric(apt_base['전용면적'], errors='coerce')
apt_base['공용_num'] = pd.to_numeric(apt_base['세대별기타공용면적'], errors='coerce')
apt_base['area_cmp'] = apt_base['전용_num'].round(2)
apt_base['공용_cmp'] = apt_base['공용_num'].round(2)

# -----------------------------
# 1) 10단계 이력: 아파트코드+평형+평형타입
# -----------------------------
hist1_src = reb_base[reb_base['매핑여부1'] == 1].copy()

apt_stage1 = (
    apt_base[['아파트코드', '평형', '평형타입', '아파트명', '세대별전용면적', '도시', '구시군', '구', '읍면동', '주소상세', '주택형']]
    .drop_duplicates(subset=['아파트코드', '평형', '평형타입'], keep='first')
)

hist1 = hist1_src.merge(
    apt_stage1,
    on=['아파트코드', '평형', '평형타입'],
    how='left'
)

hist1 = hist1.rename(columns={
    '아파트코드': '114_아파트코드',
    '평형': '114_평형',
    '평형타입': '114_평형타입',
    '아파트명': '114_아파트명',
    '세대별전용면적': '114_세대별전용면적',
    '도시': '114_도시',
    '구시군': '114_구시군',
    '구': '114_구',
    '읍면동': '114_읍면동',
    '주소상세': '114_주소상세',
    '주택형': '114_주택형'

})
hist1['매핑방식2'] = '아파트코드+평형+평형타입'
hist1['매핑수단'] = '아파트코드 + 평형 + 평형타입'

# -----------------------------
# 2) 10-2단계 이력: 아파트코드+전용면적+공용면적(unique)
# -----------------------------
hist15_src = reb_mid[reb_mid['매핑여부1_5'] == 1].copy()

apt_stage15 = (
    apt_base[['아파트코드', 'area_cmp', '공용_cmp', '아파트명', '세대별전용면적', '도시', '구시군', '구', '읍면동', '주소상세', '주택형', '평형', '평형타입']]
    .dropna(subset=['area_cmp', '공용_cmp'])
    .drop_duplicates(subset=['아파트코드', 'area_cmp', '공용_cmp'], keep='first')
)

hist15 = hist15_src.merge(
    apt_stage15,
    left_on=['아파트코드', '전용_cmp', '공용_cmp'],
    right_on=['아파트코드', 'area_cmp', '공용_cmp'],
    how='left'
)

hist15 = hist15.rename(columns={
    '아파트코드': '114_아파트코드',
    '아파트명': '114_아파트명',
    '세대별전용면적': '114_세대별전용면적',
    '도시': '114_도시',
    '구시군': '114_구시군',
    '구': '114_구',
    '읍면동': '114_읍면동',
    '주소상세': '114_주소상세',
    '주택형': '114_주택형',
    '평형': '114_평형',
    '평형타입': '114_평형타입'
})
hist15['매핑방식2'] = '아파트코드+전용면적+공용면적(unique key)'
hist15['매핑수단'] = '아파트코드 + 전용면적 + 공용면적 (unique key)'

# -----------------------------
# 3) 11단계 이력: 아파트코드+전용면적(unique) + 오차허용
# -----------------------------
hist2_src = reb_step2[reb_step2['매핑여부2'] == 1].copy().reset_index().rename(columns={'index': 'reb_idx'})

apt_stage2 = (
    apt_base[['아파트코드', 'area_cmp', '아파트명', '세대별전용면적', '도시', '구시군', '구', '읍면동', '주소상세', '주택형', '평형', '평형타입']]
    .dropna(subset=['area_cmp'])
    .drop_duplicates(subset=['아파트코드', 'area_cmp'], keep='first')
)

cand2 = hist2_src[['reb_idx', '아파트코드', 'area_cmp', '매핑방식2']].merge(
    apt_stage2,
    on='아파트코드',
    how='left'
)
cand2['abs_diff'] = (cand2['area_cmp_x'] - cand2['area_cmp_y']).abs()
cand2['tol'] = np.where(
    cand2['매핑방식2'].astype(str).str.contains('0.01', regex=False), 0.01,
    np.where(cand2['매핑방식2'].astype(str).str.contains('0.02', regex=False), 0.02, 0.0)
)

cand2 = cand2[cand2['abs_diff'] <= cand2['tol'] + 1e-12].copy()
match2 = (
    cand2.sort_values(['reb_idx', 'abs_diff'])
    .drop_duplicates(subset=['reb_idx'], keep='first')
    [['reb_idx', '아파트코드', '아파트명', '세대별전용면적', '도시', '구시군', '구', '읍면동', '주소상세', '주택형', '평형', '평형타입']]
    .rename(columns={
        '아파트코드': '114_아파트코드',
        '아파트명': '114_아파트명',
        '세대별전용면적': '114_세대별전용면적',
        '도시': '114_도시',
        '구시군': '114_구시군',
        '구': '114_구',
        '읍면동': '114_읍면동',
        '주소상세': '114_주소상세',
        '주택형': '114_주택형',
        '평형': '114_평형',
        '평형타입': '114_평형타입'
    })
)

hist2 = hist2_src.merge(match2, on='reb_idx', how='left')
hist2['매핑수단'] = np.where(
    hist2['매핑방식2'].str.contains('unique key', na=False),
    '아파트코드 + 전용면적 (unique key)',
    '아파트코드 + 전용면적'
)

# -----------------------------
# 4) 최종 결합
# -----------------------------
for h in [hist1, hist15, hist2]:
    h.drop(columns=h.columns[h.columns.duplicated()], inplace=True, errors='ignore')

reb_keep_cols = ['단지코드', '평코드', '시도명', '시군구명', '구명', '읍면동명', '리명', '번지', '단지명', '평형', '전용면적', '공용면적']
final_cols = reb_keep_cols + [
    '114_아파트코드', '114_아파트명',
    '114_세대별전용면적', '114_도시', '114_구시군', '114_구', '114_읍면동', '114_주소상세', '114_주택형',
    '114_평형', '114_평형타입',
    '매핑방식2', '매핑수단'
]

for h in [hist1, hist15, hist2]:
    for c in final_cols:
        if c not in h.columns:
            h[c] = np.nan

mapping_history_df = pd.concat(
    [hist1[final_cols], hist15[final_cols], hist2[final_cols]],
    ignore_index=True
)

print('단지평형 매핑 이력 테이블 생성 완료')
print('이력 행 수:', len(mapping_history_df))
print('매핑수단별 건수:')


len(mapping_history_df)


# =============================================================================
# STEP 14. REB13 최종 결합
# 정책:
# - 현재 REB 모집단만 결과에 포함
# - NEW를 우선한다.
# - NEW와 DB PK가 정확히 같은 OLD만 교체하고, 다른 타입/조합의 OLD는 유지한다.
# =============================================================================
### REB13 최종 결합: 실제 p_aptsub 기반 NEW 우선 + 동일 R114 PK OLD만 교체

# ---------------------------------------------------------------------------
# 코드·숫자·결측 표현 차이 때문에 동일한 키가 다르게 비교되지 않도록
# R114 평형과 타입을 DB 비교용 문자열로 통일한다.
# 평형은 숫자형 문자열을 5자리로 맞추고, 타입의 결측 표현은 빈 문자열로 만든다.
# 1) 공통 정규화 함수
# ---------------------------------------------------------------------------
def normalize_r114_pyung(value):
    if pd.isna(value):
        return ""
    text = str(value).strip()
    if text in ("", "nan", "None", "<NA>"):
        return ""
    if re.fullmatch(r"\d+(?:\.0+)?", text):
        return str(int(float(text))).zfill(5)
    return text


def normalize_r114_type(value):
    if pd.isna(value):
        return ""
    text = str(value).strip().upper()
    return "" if text in ("", "NAN", "NONE", "<NA>", "NA") else text


unit_cols = ["단지코드", "평코드"]
r114_cols = ["r114_기본정보코드", "r114_평형", "r114_평형타입"]
pk_cols = ["r114_물건종류코드"] + r114_cols


# ---------------------------------------------------------------------------
# 한국감정원_merged2에서 유효한 단지코드+평코드만 고유하게 추출한다.
# 이후 OLD 유지, NEW 생성, 최종 결과 검증은 모두 이 모집단을 경계로 수행한다.
# 2) 현재 REB 단지+평코드 모집단
# ---------------------------------------------------------------------------
reb_population = (
    한국감정원_merged2[unit_cols]
    .dropna()
    .drop_duplicates()
    .copy()
)
for col in unit_cols:
    reb_population[col] = pd.to_numeric(
        reb_population[col], errors="coerce"
    ).astype("Int64")

reb_unit_set = set(map(tuple, reb_population[unit_cols].to_numpy()))


# ---------------------------------------------------------------------------
# 기존 수기 매핑 중 현재 REB 모집단에 여전히 존재하는 행만 선별한다.
# 동일 단지코드+평코드에 복수 OLD 조합이 있더라도 여기서는 임의로 1건만
# 남기지 않고 원본 행을 모두 유지한다.
# 3) 현재 REB 대상 old 전부 유지
# ---------------------------------------------------------------------------
old_full = 한국감정원_R114_기본정보매핑.copy()
old_full_count = len(old_full)

old_compare = old_full.copy()
for col in unit_cols:
    old_compare[col] = pd.to_numeric(
        old_compare[col], errors="coerce"
    ).astype("Int64")

old_current_mask = pd.Series(
    [
        (danji, pycode) in reb_unit_set
        for danji, pycode in old_compare[unit_cols].itertuples(index=False, name=None)
    ],
    index=old_compare.index,
)

# old_current는 현재 REB 모집단에 존재하는 old 행을 원본 순서와 값 그대로 보존한다.
old_current = old_full.loc[old_current_mask].copy()
old_current_compare = old_compare.loc[old_current_mask].copy()
old_current_count = len(old_current)
old_history_count = old_full_count - old_current_count

old_current_units = (
    old_current_compare[unit_cols]
    .dropna(subset=unit_cols)
    .drop_duplicates()
)

# old는 기존 수기 매핑이므로 p_aptsub 기준으로 제거하지 않는다.
# new와의 충돌 비교에 사용할 정규화 PK만 별도로 만든다.
old_current_compare["r114_물건종류코드_key"] = (
    old_current_compare["r114_물건종류코드"]
    .fillna("")
    .astype(str)
    .str.strip()
    .str.upper()
)
old_current_compare["r114_기본정보코드_key"] = (
    old_current_compare["r114_기본정보코드"]
    .fillna("")
    .astype(str)
    .str.strip()
)
old_current_compare["r114_평형_key"] = (
    old_current_compare["r114_평형"].map(normalize_r114_pyung)
)
old_current_compare["r114_평형타입_key"] = (
    old_current_compare["r114_평형타입"].map(normalize_r114_type)
)
compare_pk_cols = [
    "r114_물건종류코드_key",
    "r114_기본정보코드_key",
    "r114_평형_key",
    "r114_평형타입_key",
]
old_current_pk_set = set(map(
    tuple,
    old_current_compare[compare_pk_cols].to_numpy(),
))


# ---------------------------------------------------------------------------
# P_APTSUB에 실제 존재하는 아파트코드+평형+평형타입 조합의 집합을 만든다.
# NEW 후보는 반드시 이 집합에 포함되어야 하며, 불일치 후보는 제외 목록으로 보낸다.
# 4) p_aptsub 참조키
# ---------------------------------------------------------------------------
aptsub_reference = (
    p_apt_merged2_dp[["아파트코드", "평형", "평형타입"]]
    .dropna(subset=["아파트코드"])
    .drop_duplicates()
    .copy()
)
aptsub_reference["r114_기본정보코드"] = (
    aptsub_reference["아파트코드"].astype(str).str.strip()
)
aptsub_reference["r114_평형"] = (
    aptsub_reference["평형"].map(normalize_r114_pyung)
)
aptsub_reference["r114_평형타입"] = (
    aptsub_reference["평형타입"].map(normalize_r114_type)
)
aptsub_key_set = set(map(
    tuple,
    aptsub_reference[r114_cols].drop_duplicates().to_numpy(),
))


# ---------------------------------------------------------------------------
# mapping_history_df의 실제 P_APTSUB 선택 결과를 최종 스키마의 R114 컬럼으로 변환한다.
# 5) 실제 p_aptsub 매칭 이력에서 new 후보 생성
# ---------------------------------------------------------------------------
new_candidates = mapping_history_df[
    [
        "단지코드",
        "평코드",
        "114_아파트코드",
        "114_평형",
        "114_평형타입",
        "매핑수단",
    ]
].copy()
new_candidates = new_candidates.rename(columns={
    "114_아파트코드": "r114_기본정보코드",
    "114_평형": "r114_평형",
    "114_평형타입": "r114_평형타입",
    "매핑수단": "매핑단계",
})

for col in unit_cols:
    new_candidates[col] = pd.to_numeric(
        new_candidates[col], errors="coerce"
    ).astype("Int64")

new_candidates["r114_기본정보코드"] = (
    new_candidates["r114_기본정보코드"]
    .fillna("")
    .astype(str)
    .str.strip()
)
new_candidates["r114_평형"] = (
    new_candidates["r114_평형"].map(normalize_r114_pyung)
)
new_candidates["r114_평형타입"] = (
    new_candidates["r114_평형타입"].map(normalize_r114_type)
)
new_candidates["r114_물건종류코드"] = "A"
new_candidates = new_candidates.drop_duplicates().reset_index(drop=True)

# 5-1) 필수값 누락 NEW 후보 제외
# 최종 산출본에서는 제외목록을 만들지 않고 건수만 집계한다.
missing_required_mask = (
    new_candidates["r114_기본정보코드"].eq("")
    | new_candidates["r114_평형"].eq("")
    | new_candidates[unit_cols].isna().any(axis=1)
)
missing_required_count = int(missing_required_mask.sum())
new_candidates = new_candidates.loc[~missing_required_mask].copy()

# 코드만 존재하고 평형·타입 조합이 P_APTSUB에 없으면 잘못 생성된 R114 조합이다.
# 이런 후보가 최종 결과에 들어가는 과거 오류를 막기 위한 핵심 방어 로직이다.
# 5-2) 실제 p_aptsub에 없는 new 조합 제외
new_reference_keys = list(map(tuple, new_candidates[r114_cols].to_numpy()))
reference_valid_mask = pd.Series(
    [key in aptsub_key_set for key in new_reference_keys],
    index=new_candidates.index,
)
reference_invalid_count = int((~reference_valid_mask).sum())
new_candidates = new_candidates.loc[reference_valid_mask].copy()


# ---------------------------------------------------------------------------
# 단계별 표현 차이를 제거한 비교용 PK를 만든 뒤, 동일 REB 단위와 동일 R114 PK가
# 여러 매핑 단계에서 반복 생성된 경우 우선순위가 앞선 최초 행만 유지한다.
# 5-3) NEW 내부 DB PK 정규화
# ---------------------------------------------------------------------------
new_candidates["r114_물건종류코드_key"] = (
    new_candidates["r114_물건종류코드"].astype(str).str.strip().str.upper()
)
new_candidates["r114_기본정보코드_key"] = (
    new_candidates["r114_기본정보코드"].astype(str).str.strip()
)
new_candidates["r114_평형_key"] = (
    new_candidates["r114_평형"].map(normalize_r114_pyung)
)
new_candidates["r114_평형타입_key"] = (
    new_candidates["r114_평형타입"].map(normalize_r114_type)
)
new_candidates["_unit_key"] = (
    new_candidates["단지코드"].astype(str)
    + "|"
    + new_candidates["평코드"].astype(str)
)

# 같은 REB 단위+R114 PK가 여러 단계에서 중복 생성된 경우 앞선 단계만 유지한다.
new_candidates = new_candidates.drop_duplicates(
    subset=unit_cols + compare_pk_cols,
    keep="first",
).copy()


# ---------------------------------------------------------------------------
# 하나의 R114 DB PK가 서로 다른 REB 단지+평코드에 동시에 연결되면
# 자동으로 확정하지 않고 관련 NEW 후보 전체를 최종 채택에서 제외한다.
# 최종 산출본에서는 제외목록을 만들지 않고 건수만 집계한다.
# 5-4) 동일 R114 PK가 여러 REB 단지+평코드에 배정되면 모두 제외
pk_unit_count = (
    new_candidates.groupby(compare_pk_cols, dropna=False)["_unit_key"]
    .nunique()
    .reset_index(name="_unit_count")
)
ambiguous_pk = pk_unit_count[
    pk_unit_count["_unit_count"].gt(1)
][compare_pk_cols]

ambiguous_new_count = int(
    new_candidates.merge(
        ambiguous_pk,
        on=compare_pk_cols,
        how="inner",
    ).shape[0]
)

accepted_new = new_candidates.merge(
    ambiguous_pk.assign(_ambiguous=1),
    on=compare_pk_cols,
    how="left",
)
accepted_new = accepted_new[
    accepted_new["_ambiguous"].isna()
].copy()

helper_cols = compare_pk_cols + [
    "_ambiguous",
    "_unit_count",
    "_unit_key",
]
accepted_new = accepted_new.drop(columns=helper_cols, errors="ignore")
accepted_new = accepted_new.drop_duplicates(
    subset=unit_cols + pk_cols,
    keep="first",
).reset_index(drop=True)

new_compare = accepted_new.copy()
new_compare = accepted_new.copy()
new_compare["r114_물건종류코드_key"] = (
    new_compare["r114_물건종류코드"].astype(str).str.strip().str.upper()
)
new_compare["r114_기본정보코드_key"] = (
    new_compare["r114_기본정보코드"].astype(str).str.strip()
)
new_compare["r114_평형_key"] = (
    new_compare["r114_평형"].map(normalize_r114_pyung)
)
new_compare["r114_평형타입_key"] = (
    new_compare["r114_평형타입"].map(normalize_r114_type)
)
accepted_new_pk_set = set(map(
    tuple,
    new_compare[compare_pk_cols].to_numpy(),
))

old_fallback = old_current.copy()
old_fallback_compare = old_current_compare.copy()
old_same_pk_mask = pd.Series(
    list(map(tuple, old_fallback_compare[compare_pk_cols].to_numpy())),
    index=old_fallback_compare.index,
).isin(accepted_new_pk_set)

# 동일 PK OLD는 NEW로 대체되므로 최종 OLD에서는 제외하고 별도 목록에 기록한다.
old_replaced_count = int(old_same_pk_mask.sum())
old_fallback = old_fallback.loc[~old_same_pk_mask].copy()
old_fallback_compare = old_fallback_compare.loc[~old_same_pk_mask].copy()

# 검수용: 동일 단지+평코드에서 NEW와 다른 R114 조합으로 유지되는 OLD 수
new_unit_set_for_audit = set(map(
    tuple,
    accepted_new[unit_cols].dropna().drop_duplicates().to_numpy(),
))
old_fallback_unit_keys = list(map(
    tuple,
    old_fallback_compare[unit_cols].to_numpy(),
))
old_preserved_on_new_units_count = sum(
    key in new_unit_set_for_audit for key in old_fallback_unit_keys
)


# ---------------------------------------------------------------------------
# 검증된 NEW에 REB 단지명·주소·평형 상세를 붙이고 기존 OLD 테이블과 동일한
# 컬럼 순서로 변환한다. 신규 순번은 기존 OLD 최대 순번 다음 값부터 부여한다.
# ---------------------------------------------------------------------------
reb_detail_cols = [
    "단지코드",
    "평코드",
    "단지명",
    "시도명",
    "시군구명",
    "구명",
    "읍면동명",
    "리명",
    "번지",
    "세대수",
    "평형",
    "평타입",
    "공용면적",
    "전용면적",
    "평형별세대수",
]
reb_detail = (
    한국감정원_merged2[reb_detail_cols]
    .copy()
    .dropna(subset=unit_cols)
    .drop_duplicates(subset=unit_cols, keep="first")
)
for col in unit_cols:
    reb_detail[col] = pd.to_numeric(
        reb_detail[col], errors="coerce"
    ).astype("Int64")

accepted_new = accepted_new.merge(
    reb_detail,
    on=unit_cols,
    how="left",
)
accepted_new = accepted_new.rename(columns={
    "시도명": "도시",
    "시군구명": "구시군",
    "구명": "구",
    "읍면동명": "읍면동",
    "리명": "리",
})
accepted_new["입주일자"] = ""
accepted_new["분양일자"] = ""
accepted_new["매핑여부"] = 1
accepted_new["등록일시"] = pd.Timestamp.now().strftime("%Y%m%d%H%M%S")

seq_col = "한국감정원_R114_기본정보매핑순번"
old_max_seq = pd.to_numeric(old_full.get(seq_col), errors="coerce").max()
old_max_seq = 0 if pd.isna(old_max_seq) else int(old_max_seq)
accepted_new[seq_col] = np.arange(
    old_max_seq + 1,
    old_max_seq + 1 + len(accepted_new),
)

target_cols = [
    "한국감정원_R114_기본정보매핑순번",
    "r114_물건종류코드",
    "r114_기본정보코드",
    "r114_평형",
    "r114_평형타입",
    "단지코드",
    "단지명",
    "도시",
    "구시군",
    "구",
    "읍면동",
    "리",
    "번지",
    "세대수",
    "입주일자",
    "분양일자",
    "평코드",
    "평형",
    "평타입",
    "공용면적",
    "전용면적",
    "평형별세대수",
    "매핑여부",
    "등록일시",
]
for col in target_cols:
    if col not in old_fallback.columns:
        old_fallback[col] = np.nan
    if col not in accepted_new.columns:
        accepted_new[col] = np.nan

new_output = accepted_new[target_cols].copy()
old_output = old_fallback[target_cols].copy()


# ---------------------------------------------------------------------------
# NEW와 교체되지 않은 OLD를 결합한 뒤 운영상 필수 검증을 수행한다.
# 검증 실패 시 assert가 실행을 중단하므로 잘못된 결과 파일이 저장되는 것을 막는다.
# 8) 최종 결과: 검증된 NEW 우선 + NEW 실패분 OLD 보완
# ---------------------------------------------------------------------------
final_map_repl = pd.concat(
    [new_output, old_output],
    ignore_index=True,
    sort=False,
)

# NEW는 모두 실제 p_aptsub 조합이어야 한다.
new_final_keys = list(map(tuple, new_output[r114_cols].to_numpy()))
new_invalid_count = sum(key not in aptsub_key_set for key in new_final_keys)
assert new_invalid_count == 0, (
    f"p_aptsub에 없는 NEW R114 조합이 {new_invalid_count:,}건 있습니다."
)

# 동일 단지+평코드에 NEW와 서로 다른 R114 조합의 OLD가 함께 존재할 수 있다.
# 단, 정확히 동일한 DB PK는 OLD에서 모두 제거되어야 한다.
old_output_compare = old_output.copy()
old_output_compare["r114_물건종류코드_key"] = (
    old_output_compare["r114_물건종류코드"]
    .fillna("").astype(str).str.strip().str.upper()
)
old_output_compare["r114_기본정보코드_key"] = (
    old_output_compare["r114_기본정보코드"]
    .fillna("").astype(str).str.strip()
)
old_output_compare["r114_평형_key"] = (
    old_output_compare["r114_평형"].map(normalize_r114_pyung)
)
old_output_compare["r114_평형타입_key"] = (
    old_output_compare["r114_평형타입"].map(normalize_r114_type)
)
remaining_old_pk_set = set(map(
    tuple,
    old_output_compare[compare_pk_cols].to_numpy(),
))
assert not (accepted_new_pk_set & remaining_old_pk_set), (
    "NEW와 OLD 결과에 동일 DB PK가 남아 있습니다."
)

# 모든 결과는 현재 REB 모집단 안에 있어야 한다.
final_unit_compare = final_map_repl[unit_cols].copy()
for col in unit_cols:
    final_unit_compare[col] = pd.to_numeric(
        final_unit_compare[col], errors="coerce"
    ).astype("Int64")
final_unit_set = set(map(
    tuple,
    final_unit_compare.dropna().drop_duplicates().to_numpy(),
))
outside_reb_count = len(final_unit_set - reb_unit_set)
assert outside_reb_count == 0, (
    f"현재 REB 모집단 밖 결과가 {outside_reb_count:,}건 있습니다."
)

# 최종 DB PK는 중복x
final_compare = final_map_repl.copy()
final_compare["r114_물건종류코드_key"] = (
    final_compare["r114_물건종류코드"]
    .fillna("")
    .astype(str)
    .str.strip()
    .str.upper()
)
final_compare["r114_기본정보코드_key"] = (
    final_compare["r114_기본정보코드"]
    .fillna("")
    .astype(str)
    .str.strip()
)
final_compare["r114_평형_key"] = (
    final_compare["r114_평형"].map(normalize_r114_pyung)
)
final_compare["r114_평형타입_key"] = (
    final_compare["r114_평형타입"].map(normalize_r114_type)
)
final_duplicate_pk_count = int(
    final_compare.duplicated(subset=compare_pk_cols, keep=False).sum()
)
assert final_duplicate_pk_count == 0, (
    f"최종 DB PK 중복 관련 행이 {final_duplicate_pk_count:,}건 있습니다."
)

# 최종 결과에 포함된 REB 단지코드+평코드 수를 집계
final_current_units = final_unit_compare.dropna().drop_duplicates()


# =============================================================================
# STEP 15. 최종 결과 저장 및 운영 집계 출력
# 저장 파일:
# - 최종 NEW+OLD 매핑테이블 1개만 저장한다.
# - NEW 제외 목록, OLD 제외 목록, 미매핑 목록은 최종 산출본에서 생성하지 않는다.
# =============================================================================
os.makedirs("result", exist_ok=True)
run_date = datetime.today().strftime("%Y%m%d")
final_path = f"result/NEW+OLD_현재REB_최종매핑테이블_REB13_{run_date}.xlsx"

final_map_repl["r114_평형"] = final_map_repl["r114_평형"].map(normalize_r114_pyung)
final_map_repl.to_excel(final_path, index=False)

_reb_merged2 = globals()["한국감정원_merged2"]
_danji_col = "단지코드"
reb_total_danji_count = len(_reb_merged2.drop_duplicates(subset=[_danji_col]))
old_mapped_danji_count = old_current[_danji_col].nunique()
new_mapped_danji_count = reb_danji_suc[_danji_col].nunique()


print("=" * 72)
print("REB13 최종 결과: 실제 p_aptsub 기반 NEW 우선 + 동일 R114 PK OLD 교체")
print("=" * 72)
print("[단지 단위 집계]")
print(f"reb 전체 단지수                 : {reb_total_danji_count:,}")
print(f"reb 기존 수기 매핑 성공 단지수   : {old_mapped_danji_count:,}")
print(f"reb 고도화 후 매핑 성공 단지수   : {new_mapped_danji_count:,}")
print("-" * 72)
print("[단지+평코드 단위 집계]")
print(f"현재 REB 단지+평코드 모집단      : {len(reb_population):,}")
print(f"reb 고도화 후 매핑 성공 단지+평형수             : {len(final_map_repl):,}")
print(f"최종 매핑 단지+평코드            : {len(final_current_units):,}")
print(f"최종 미매핑 단지+평코드          : {len(reb_population) - len(final_current_units):,}")
print("-" * 72)






