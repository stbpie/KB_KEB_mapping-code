import json
from pathlib import Path


path = Path("미매핑_REB13.ipynb")
notebook = json.loads(path.read_text(encoding="utf-8"))

old_block = '''def fuzzy_match_one(row, threshold=80):
    key = row['법정동코드']
    q = str(row['아파트명']) if pd.notna(row['아파트명']) else ''

    if key not in grp.groups or q.strip() == '':
        return pd.Series([None, None, None, 0, 0, '후보없음'])

    cand = grp.get_group(key).reset_index(drop=True)
    choices = cand['아파트명'].tolist()

    all_matches = process.extract(q, choices, scorer=fuzz.WRatio, limit=None)
    if not all_matches:
        return pd.Series([None, None, None, len(cand), 0, '후보없음'])

    similar = [m for m in all_matches if m[1] >= threshold]
    similar_cnt = len(similar)
    top_score = all_matches[0][1]

    if similar_cnt != 1:
        reason = '유사후보복수' if similar_cnt >= 2 else '임계치미달'
        return pd.Series([None, None, top_score, len(cand), similar_cnt, reason])

    matched_name, score, idx = similar[0]
    apt_code = cand.iloc[idx]['아파트코드']
    return pd.Series([apt_code, matched_name, score, len(cand), similar_cnt, '매칭'])

remain_df[['아파트코드_유사','매칭아파트명_114','매칭점수','후보수','유사후보개수','판정']] = (
    remain_df.apply(fuzzy_match_one, axis=1, threshold=80)
)'''

new_block = '''def fuzzy_match_one(row, threshold=80, margin=5):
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
)'''

changed = False
for cell in notebook["cells"]:
    source = "".join(cell.get("source", []))
    if old_block in source:
        source = source.replace(old_block, new_block)
        source = source.replace(
            "# 같은 법정동코드 내 유사 단지명 복수로 제외된 리스트",
            "# 같은 법정동코드 내 복수 후보 또는 점수차 미달 제외 리스트",
        )
        source = source.replace(
            "excluded_ambiguous = remain_df[remain_df['판정'] == '유사후보복수'].copy()",
            "excluded_ambiguous = remain_df[remain_df['판정'].isin(['유사후보복수', '점수차미달'])].copy()",
        )
        source = source.replace(
            "print('복수 유사후보 제외 건수:', len(excluded_ambiguous))",
            "print('유사도 모호 후보 제외 건수:', len(excluded_ambiguous))\n"
            "print(remain_df['판정'].value_counts(dropna=False))",
        )
        cell["source"] = [line + "\n" for line in source.splitlines()]
        changed = True
        break

if not changed:
    raise RuntimeError("Target fuzzy matching block was not found.")

# Update REB12 labels and output filenames without touching unrelated dates/data.
for cell in notebook["cells"]:
    source = "".join(cell.get("source", []))
    source = source.replace("REB12 최종 결합", "REB13 최종 결합")
    source = source.replace("REB12 최종 결과", "REB13 최종 결과")
    source = source.replace("_REB12_", "_REB13_")
    source = source.replace("REB12_NEW_", "REB13_NEW_")
    source = source.replace("REB12_OLD_", "REB13_OLD_")
    source = source.replace("REB12_단지평형_", "REB13_단지평형_")
    cell["source"] = [line + "\n" for line in source.splitlines()]

path.write_text(
    json.dumps(notebook, ensure_ascii=False, indent=1),
    encoding="utf-8",
)
