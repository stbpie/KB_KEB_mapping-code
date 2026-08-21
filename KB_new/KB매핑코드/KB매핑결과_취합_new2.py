# -*- coding: utf-8 -*-
"""
Created on Thu May 21 09:19:14 2026

@author: cuiyi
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



LOG_DIR = r"C:\Users\USER\Desktop\jw\KB,REB매핑\KB_new\result"  # 결과 CSV 저장 폴더

#KB시세 최종 매핑 파일 업로드 
otel = pd.read_csv(LOG_DIR + '/' + "otel_mapping_success_v2.csv")
apt = pd.read_csv(LOG_DIR + '/' + "apt_mapping_success_v2.csv")
new_mapping = pd.concat([apt,otel],axis = 0)

check = new_mapping[new_mapping['물건식별자']=='KBA028042']

new_mapping = new_mapping[['시도명', '시군구명', '구명', '읍면동명', '리명',
                     '단지명','물건식별자', '평형순번',
                     'R114단지코드', 'R114평형', 'R114평형타입']]


#신규 매핑 테이블 
new_mapping.columns = ['시도명', '시군구명', '구명', '읍면동명', '리명', '단지명',
                    'KB단지코드','KB평형코드','R114단지코드','R114평형','R114평형타입']


# 주소 개편 전 명칭 잔존 여부 확인
bad_city = new_mapping['시도명'].isin(['광주', '광주광역시', '전남', '전라남도'])
bad_incheon = new_mapping['시도명'].isin(['인천', '인천광역시']) & new_mapping['시군구명'].isin(['동구', '서구', '중구'])
bad_address = new_mapping[bad_city | bad_incheon]
if not bad_address.empty:
    sample_cols = ['시도명', '시군구명', '구명', '읍면동명', '리명', '단지명', 'KB단지코드']
    raise ValueError('주소 개편 전 명칭이 남아 있습니다.\n' + bad_address[sample_cols].drop_duplicates().head(20).to_string(index=False))
#%%

df_total = new_mapping.copy()
df_total.insert(0, "순번", range(1, len(df_total) + 1))
df_total.insert(1, "네이버단지코드", np.nan)
df_total.insert(2, "네이버평형코드", np.nan)

df_total = df_total[['순번','네이버단지코드','네이버평형코드','R114단지코드',
                     'R114평형','R114평형타입','KB단지코드','KB평형코드']]

df_total = df_total[df_total['R114평형'].notnull()]
df_total['R114평형'] = df_total['R114평형'].astype(int).astype(str).str.zfill(5)

df_total['R114_KB_관계'] = '1'
df_total['등록일시'] =  datetime.now().strftime("%Y%m%d%H%M%S")
df_total['R114평형타입'] = df_total['R114평형타입'].fillna('')

df_total.to_excel(LOG_DIR + '/' + f"KB매핑_최종결과_new2_{datetime.now().strftime('%Y%m%d')}.xlsx", index=False)

#%%
'''
try:
    conn = pymysql.connect(
        host="218.237.65.224",
        port=3306,
        user="yingmei_dev",
        password="llqjOJi8LAQPGtt",
        database="moduintra"
    )
    print("MariaDB에 연결되었습니다.")

    cursor = conn.cursor()

    # SQL INSERT 쿼리 준비
    insert_query = """
        INSERT INTO SELECT * FROM moduwww.r114_kb_단지_매핑정보 (순번, 네이버단지코드, 네이버평형코드,
                                                     R114단지코드,R114평형,R114평형타입,KB단지코드,
                                                     KB평형코드,R114_KB_관계,등록일시)
        VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
    """

    
    # DataFrame을 튜플 리스트로 변환
    data_tuples = [tuple(x) for x in df_total.to_numpy()]
    
    cursor.executemany(insert_query, data_tuples)
    conn.commit()

finally:
    cursor.close()
    conn.close()

'''











