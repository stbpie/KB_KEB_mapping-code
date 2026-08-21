

import pymysql
import pandas as pd
import numpy as np
import os

# ==========================================
# 1. DB 접속 정보 설정
# ==========================================
config_225 = {
    "host": "218.237.65.225",
    "user": "wjd2165_dev",
    "password": "K5jqKGWFZAg2RvT",
    "port": 3306,
    "charset": "utf8mb4",
    "read_timeout": 600
}

config_224 = {
    "host": "218.237.65.224",
    "user": "wjd2165_dev",
    "password": "K5jqKGWFZAg2RvT",
    "port": 3306,
    "charset": "utf8mb4",
    "read_timeout": 600
}

# ==========================================
# 2. 데이터 로드 (단지 및 평형 데이터 모두 로드)
# ==========================================
def load_all_data():
    target_date = '20260403'
    
    conn_225 = pymysql.connect(**config_225)
    cursor_225 = conn_225.cursor()
    try:
        print(f"225 서버: 조사일 {target_date} 기준 데이터 로드 중...")
        
        subquery_apt = f"SELECT DISTINCT 아파트코드 FROM moduintra.r114_bigdata_aptprice WHERE 조사일 = '{target_date}'"
        df_apt = pd.read_sql(f"SELECT * FROM moduintra.p_apt WHERE 아파트코드 IN ({subquery_apt})", conn_225)
        
        query_sub = f"""
            SELECT DISTINCT s.* FROM moduintra.p_aptsub s
            JOIN moduintra.r114_bigdata_aptprice p
              ON s.아파트코드 = p.아파트코드 
             AND s.평형 = p.평형 
             AND IFNULL(s.평형타입, '') = IFNULL(p.평형타입, '')
            WHERE p.조사일 = '{target_date}'
        """
        df_sub = pd.read_sql(query_sub, conn_225)
        
    finally:
        cursor_225.close()
        conn_225.close()
    
    conn_224 = pymysql.connect(**config_224)
    cursor_224 = conn_224.cursor()
    try:
        print("224 서버: 네이버 단지 및 평형 데이터 로드 중...")
        df_naver_apt = pd.read_sql("SELECT * FROM MODUMEMUL.네이버전송매물_api_아파트단지 WHERE aptTypeName in ('아파트', '재건축', '재개발')", conn_224)
        df_detail = pd.read_sql("SELECT * FROM MODUMEMUL.네이버전송매물_api_아파트단지상세", conn_224)
    finally:
        cursor_224.close()
        conn_224.close()
        
    return df_apt, df_sub, df_naver_apt, df_detail

# ==========================================
# 3. 메인 매칭 실행 블록
# ==========================================
if __name__ == "__main__":
    df_apt, df_sub, df_naver_apt, df_detail = load_all_data()

    if df_apt.empty or df_sub.empty:
        print("⚠️ 조건에 맞는 데이터가 없습니다.")
    else:
        # ------------------------------------------
        # [STEP 1] 단지 매칭
        # ------------------------------------------
        print("🔄 단지 매칭 로직 수행 중...")
        
        df_naver_apt['planTypeCount'] = pd.to_numeric(df_naver_apt['planTypeCount'], errors='coerce').fillna(0)
        df_naver_apt['update_ymd'] = df_naver_apt['updateDate'].fillna('').astype(str).str[:8]
        df_naver_apt['is_valid_count'] = df_naver_apt['planTypeCount'] > 0
        df_naver_apt = df_naver_apt.sort_values(by=['addr', 'aptName', 'is_valid_count', 'update_ymd'], ascending=[True, True, False, False])
        df_naver_apt = df_naver_apt.drop_duplicates(subset=['addr', 'aptName'], keep='first')
        
        city_map = {'강원도': '강원특별자치도', '광주시': '광주광역시', '대전시': '대전광역시', '대구시': '대구광역시', 
                    '부산시': '부산광역시', '서울시': '서울특별시', '세종시': '세종특별자치시', '울산시': '울산광역시', 
                    '인천시': '인천광역시', '전북도': '전라북도'}
        df_naver_apt['normalized_city'] = df_naver_apt['city'].replace(city_map)
        df_naver_apt['join_key_addr'] = (df_naver_apt['normalized_city'].fillna('') + df_naver_apt['dvsn'].fillna('') + 
                                          df_naver_apt['sec'].fillna('') + df_naver_apt['dtlAddr'].fillna('')).str.replace(' ', '')
        df_naver_apt['totHsehCnt_num'] = pd.to_numeric(df_naver_apt['totHsehCnt'], errors='coerce')
        df_naver_apt['aptName_clean'] = df_naver_apt['aptName'].str.replace(' ', '')
        df_naver_apt['join_key_name'] = (df_naver_apt['normalized_city'].fillna('') + df_naver_apt['dvsn'].fillna('') + 
                                          df_naver_apt['sec'].fillna('') + df_naver_apt['aptName_clean']).str.replace(' ', '')
        
        df_apt['key_default'] = (df_apt['도시'].fillna('') + df_apt['구시군'].fillna('') + df_apt['구'].fillna('') + 
                                 df_apt['읍면동'].fillna('') + df_apt['주소상세'].fillna('') + df_apt['번지'].fillna('')).str.replace(' ', '')
        df_apt['총세대수_num'] = pd.to_numeric(df_apt['총세대수'], errors='coerce')
        df_apt['아파트명_clean'] = df_apt['아파트명'].str.replace(' ', '')
        df_apt['join_key_name'] = (df_apt['도시'].fillna('') + df_apt['구시군'].fillna('') + 
                                  df_apt['읍면동'].fillna('') + df_apt['아파트명_clean']).str.replace(' ', '')

        df_apt_exploded = df_apt.copy()
        df_apt_exploded['기타리스트'] = df_apt_exploded['기타번지'].fillna('').str.split(',')
        df_apt_exploded = df_apt_exploded.explode('기타리스트')
        df_apt_exploded['key_etc'] = (df_apt_exploded['도시'].fillna('') + df_apt_exploded['구시군'].fillna('') + 
                                      df_apt_exploded['구'].fillna('') + df_apt_exploded['읍면동'].fillna('') + 
                                      df_apt_exploded['주소상세'].fillna('') + df_apt_exploded['기타리스트'].fillna('').str.strip()).str.replace(' ', '')

        apt_keys_addr = pd.concat([
            df_apt[['아파트코드', 'key_default', '총세대수_num', '아파트명_clean']].rename(columns={'key_default': 'join_key_addr'}),
            df_apt_exploded[df_apt_exploded['기타리스트'].str.strip().fillna('') != ''][['아파트코드', 'key_etc', '총세대수_num', '아파트명_clean']].rename(columns={'key_etc': 'join_key_addr'})
        ]).drop_duplicates()

        bridge_addr_raw = pd.merge(apt_keys_addr, df_naver_apt[['aptNo', 'join_key_addr', 'totHsehCnt_num', 'aptName_clean']], on='join_key_addr', how='inner')
        bridge_addr = bridge_addr_raw[bridge_addr_raw['총세대수_num'] == bridge_addr_raw['totHsehCnt_num']][['아파트코드', 'aptNo']].drop_duplicates()
        
        matched_codes = bridge_addr['아파트코드'].unique()
        bridge_name_raw = pd.merge(
            df_apt[~df_apt['아파트코드'].isin(matched_codes)][['아파트코드', 'join_key_name', '총세대수_num']], 
            df_naver_apt[['aptNo', 'join_key_name', 'totHsehCnt_num']], 
            on='join_key_name', how='inner'
        )
        bridge_name = bridge_name_raw[bridge_name_raw['총세대수_num'] == bridge_name_raw['totHsehCnt_num']][['아파트코드', 'aptNo']].drop_duplicates()
        
        apt_bridge = pd.concat([bridge_addr, bridge_name]).drop_duplicates()
        print("✅ 단지 매칭 완료.")

        # ------------------------------------------
        # [STEP 2] 평형 매칭 (4단계로 수정)
        # ------------------------------------------
        print("🔄 평형 매칭 로직 수행 중 (1-4단계)...")
        
        # --- [전처리] ---
        df_sub['sub_size_key'] = (pd.to_numeric(df_sub['주택형'], errors='coerce').fillna(0).astype(int).astype(str) + 
                                  df_sub['평형타입'].fillna('').astype(str).str.strip()).str.replace(' ', '').str.upper()
        df_sub['sub_hseh_cnt'] = pd.to_numeric(df_sub['세대수'], errors='coerce').fillna(-1)
        df_sub['sub_exls_val'] = np.floor(pd.to_numeric(df_sub['세대별전용면적'], errors='coerce') * 100).fillna(-1).astype(int)
        df_sub['sub_sply_val_int'] = np.floor(pd.to_numeric(df_sub['주택형'], errors='coerce')).fillna(-1).astype(int)

        df_detail['naver_size_key'] = df_detail['planTypeName'].fillna('').astype(str).str.replace(' ', '').str.replace('-', '').str.upper()
        df_detail['naver_hseh_cnt'] = pd.to_numeric(df_detail['hsehCnt'], errors='coerce').fillna(-1)
        df_detail['naver_exls_val'] = np.floor(pd.to_numeric(df_detail['exclsSpc'], errors='coerce') * 100).fillna(-1).astype(int)
        df_detail['naver_sply_val_int'] = np.floor(pd.to_numeric(df_detail['splySpc'], errors='coerce')).fillna(-1).astype(int)

        df_sub_unmatched = pd.merge(df_sub, apt_bridge, on='아파트코드', how='inner')
        df_detail_unmatched = df_detail.copy()
        
        def filter_matched(df_sub_unmatched, df_detail_unmatched, df_match):
            if not df_match.empty:
                sub_keys = df_match[['아파트코드', '주택형', '평형타입']].drop_duplicates(); sub_keys['is_matched'] = True
                df_sub_unmatched = pd.merge(df_sub_unmatched, sub_keys, on=['아파트코드', '주택형', '평형타입'], how='left')
                df_sub_unmatched = df_sub_unmatched[df_sub_unmatched['is_matched'] != True].drop(columns=['is_matched'])
                
                naver_keys = df_match[['aptNo', 'planTypeName']].drop_duplicates(); naver_keys['is_matched'] = True
                df_detail_unmatched = pd.merge(df_detail_unmatched, naver_keys, on=['aptNo', 'planTypeName'], how='left')
                df_detail_unmatched = df_detail_unmatched[df_detail_unmatched['is_matched'] != True].drop(columns=['is_matched'])
            return df_sub_unmatched, df_detail_unmatched

        # --- [1차 매칭] 이름 + 전용면적 + 세대수 ---
        df_match_raw_1 = pd.merge(df_sub_unmatched, df_detail_unmatched, on='aptNo', how='inner')
        cond_1st = (df_match_raw_1['sub_size_key'] == df_match_raw_1['naver_size_key']) & \
                   (df_match_raw_1['sub_exls_val'] == df_match_raw_1['naver_exls_val']) & \
                   (df_match_raw_1['sub_hseh_cnt'] == df_match_raw_1['naver_hseh_cnt'])
        
        df_match_1st = df_match_raw_1[cond_1st].copy().drop_duplicates(subset=['아파트코드', '주택형', '평형타입', 'aptNo', 'planTypeName'])
        df_match_1st['비고'] = '1'
        df_sub_unmatched, df_detail_unmatched = filter_matched(df_sub_unmatched, df_detail_unmatched, df_match_1st)

        # --- [2차 매칭] 공급면적(정수) + 전용면적 + 세대수 ---
        if not df_sub_unmatched.empty and not df_detail_unmatched.empty:
            df_match_raw_2 = pd.merge(df_sub_unmatched, df_detail_unmatched, on='aptNo', how='inner')
            cond_2nd = (df_match_raw_2['sub_sply_val_int'] == df_match_raw_2['naver_sply_val_int']) & \
                       (df_match_raw_2['sub_exls_val'] == df_match_raw_2['naver_exls_val']) & \
                       (df_match_raw_2['sub_hseh_cnt'] == df_match_raw_2['naver_hseh_cnt'])
            
            df_match_2nd = df_match_raw_2[cond_2nd].copy().drop_duplicates(subset=['아파트코드', '주택형', '평형타입', 'aptNo', 'planTypeName'])
            df_match_2nd['비고'] = '2'
            df_sub_unmatched, df_detail_unmatched = filter_matched(df_sub_unmatched, df_detail_unmatched, df_match_2nd)
        else:
            df_match_2nd = pd.DataFrame(columns=df_match_1st.columns)
            
        # --- [3차 매칭] 전용면적 + 세대수 ---
        if not df_sub_unmatched.empty and not df_detail_unmatched.empty:
            df_match_raw_3 = pd.merge(df_sub_unmatched, df_detail_unmatched, on='aptNo', how='inner')
            cond_3rd = (df_match_raw_3['sub_exls_val'] == df_match_raw_3['naver_exls_val']) & \
                       (df_match_raw_3['sub_hseh_cnt'] == df_match_raw_3['naver_hseh_cnt'])

            df_match_3rd = df_match_raw_3[cond_3rd].copy().drop_duplicates(subset=['아파트코드', '주택형', '평형타입', 'aptNo', 'planTypeName'])
            df_match_3rd['비고'] = '3'
            df_sub_unmatched, df_detail_unmatched = filter_matched(df_sub_unmatched, df_detail_unmatched, df_match_3rd)
        else:
            df_match_3rd = pd.DataFrame(columns=df_match_1st.columns)

        # --- [4차 매칭] 전용면적 ---
        if not df_sub_unmatched.empty and not df_detail_unmatched.empty:
            df_match_raw_4 = pd.merge(df_sub_unmatched, df_detail_unmatched, on='aptNo', how='inner')
            cond_4th = (df_match_raw_4['sub_exls_val'] == df_match_raw_4['naver_exls_val'])

            df_match_4th = df_match_raw_4[cond_4th].copy().drop_duplicates(subset=['아파트코드', '주택형', '평형타입', 'aptNo', 'planTypeName'])
            df_match_4th['비고'] = '4'
        else:
            df_match_4th = pd.DataFrame(columns=df_match_1st.columns)
            
        print("✅ 평형 매칭 완료.")
        
        # ------------------------------------------
        # [STEP 3] 리포트 산출
        # ------------------------------------------
        total_apt_cnt = len(df_apt)
        matched_apt_cnt = apt_bridge['아파트코드'].nunique()
        apt_success_rate = (matched_apt_cnt / total_apt_cnt * 100) if total_apt_cnt > 0 else 0
        
        total_sub_cnt = len(df_sub)
        match_1st_cnt = len(df_match_1st)
        match_2nd_cnt = len(df_match_2nd)
        match_3rd_cnt = len(df_match_3rd)
        match_4th_cnt = len(df_match_4th)
        matched_sub_cnt = match_1st_cnt + match_2nd_cnt + match_3rd_cnt + match_4th_cnt
        unmatched_sub_cnt = total_sub_cnt - matched_sub_cnt
        sub_success_rate = (matched_sub_cnt / total_sub_cnt * 100) if total_sub_cnt > 0 else 0

        print("\n" + "="*65)
        print(f"   [ 최종 4단계 로직 기반 단지 및 평형 매칭 분석 리포트 ]")
        print("-" * 65)
        print(f" 1. 단지 매칭 결과: {matched_apt_cnt:,} / {total_apt_cnt:,} 단지 성공 ({apt_success_rate:.1f}%)")
        print(f" 2. 평형 전체 매칭: {matched_sub_cnt:,} / {total_sub_cnt:,} 건 성공 ({sub_success_rate:.1f}%)")
        print(f"    ▶ 1차 매칭 성공 (이름 & 전용 & 세대수): {match_1st_cnt:,}건")
        print(f"    ▶ 2차 매칭 성공 (공급 & 전용 & 세대수): {match_2nd_cnt:,}건")
        print(f"    ▶ 3차 매칭 성공 (전용 & 세대수): {match_3rd_cnt:,}건")
        print(f"    ▶ 4차 매칭 성공 (전용): {match_4th_cnt:,}건")
        print(f"    ▶ 최종 미매칭: {unmatched_sub_cnt:,}건")
        print("="*65 + "\n")
