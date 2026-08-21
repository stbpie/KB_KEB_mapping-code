### REB10 최종 결합: 현재 REB 대상 old 전부 유지 + 실제 p_aptsub 기반 new 추가

# ---------------------------------------------------------------------------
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

rejected_parts = []

# 5-1) 필수값 누락 제외
missing_required_mask = (
    new_candidates["r114_기본정보코드"].eq("")
    | new_candidates["r114_평형"].eq("")
    | new_candidates[unit_cols].isna().any(axis=1)
)
missing_required = new_candidates.loc[missing_required_mask].copy()
if not missing_required.empty:
    missing_required["제외사유"] = "missing_required_new_mapping_value"
    rejected_parts.append(missing_required)
new_candidates = new_candidates.loc[~missing_required_mask].copy()

# 5-2) 실제 p_aptsub에 없는 new 조합 제외
new_reference_keys = list(map(tuple, new_candidates[r114_cols].to_numpy()))
reference_valid_mask = pd.Series(
    [key in aptsub_key_set for key in new_reference_keys],
    index=new_candidates.index,
)
reference_invalid = new_candidates.loc[~reference_valid_mask].copy()
if not reference_invalid.empty:
    reference_invalid["제외사유"] = "r114_combination_not_found_in_p_aptsub"
    rejected_parts.append(reference_invalid)
new_candidates = new_candidates.loc[reference_valid_mask].copy()

# 5-3) 현재 REB 대상 old에 동일 단지+평코드가 있으면 new 제외
new_candidates = new_candidates.merge(
    old_current_units.assign(_old_unit_exists=1),
    on=unit_cols,
    how="left",
)
old_unit_conflict = new_candidates[
    new_candidates["_old_unit_exists"].eq(1)
].copy()
if not old_unit_conflict.empty:
    old_unit_conflict["제외사유"] = "old_unit_key_already_exists"
    rejected_parts.append(old_unit_conflict)
new_candidates = new_candidates[
    new_candidates["_old_unit_exists"].isna()
].drop(columns=["_old_unit_exists"])

# 5-4) 현재 REB 대상 old가 점유한 DB PK와 충돌하면 new 제외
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
new_candidates["_pk"] = list(map(
    tuple,
    new_candidates[compare_pk_cols].to_numpy(),
))

old_pk_conflict = new_candidates[
    new_candidates["_pk"].isin(old_current_pk_set)
].copy()
if not old_pk_conflict.empty:
    old_pk_conflict["제외사유"] = "r114_pk_already_used_by_current_old"
    rejected_parts.append(old_pk_conflict)
new_candidates = new_candidates[
    ~new_candidates["_pk"].isin(old_current_pk_set)
].copy()

# 5-5) 동일 R114 PK가 여러 REB 단지+평코드에 배정되면 모두 제외
new_candidates["_unit_key"] = (
    new_candidates["단지코드"].astype(str)
    + "|"
    + new_candidates["평코드"].astype(str)
)
pk_unit_count = (
    new_candidates.groupby(compare_pk_cols, dropna=False)["_unit_key"]
    .nunique()
    .reset_index(name="_unit_count")
)
ambiguous_pk = pk_unit_count[
    pk_unit_count["_unit_count"].gt(1)
][compare_pk_cols]

ambiguous_new = new_candidates.merge(
    ambiguous_pk,
    on=compare_pk_cols,
    how="inner",
)
if not ambiguous_new.empty:
    ambiguous_new["제외사유"] = "same_r114_pk_assigned_to_multiple_reb_units"
    rejected_parts.append(ambiguous_new)

accepted_new = new_candidates.merge(
    ambiguous_pk.assign(_ambiguous=1),
    on=compare_pk_cols,
    how="left",
)
accepted_new = accepted_new[
    accepted_new["_ambiguous"].isna()
].copy()

helper_cols = compare_pk_cols + ["_ambiguous", "_pk", "_unit_key"]
accepted_new = accepted_new.drop(columns=helper_cols, errors="ignore")
accepted_new = accepted_new.drop_duplicates(
    subset=unit_cols + pk_cols,
    keep="first",
).reset_index(drop=True)

new_rejected = (
    pd.concat(rejected_parts, ignore_index=True, sort=False)
    if rejected_parts
    else pd.DataFrame(columns=unit_cols + pk_cols + ["매핑단계", "제외사유"])
)
new_rejected = new_rejected.drop(
    columns=compare_pk_cols + ["_pk", "_unit_key", "_old_unit_exists"],
    errors="ignore",
)


# ---------------------------------------------------------------------------
# 6) accepted new를 old 스키마로 변환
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
    if col not in old_current.columns:
        old_current[col] = np.nan
    if col not in accepted_new.columns:
        accepted_new[col] = np.nan

old_output = old_current[target_cols].copy()
new_output = accepted_new[target_cols].copy()


# ---------------------------------------------------------------------------
# 7) 최종 결과: 현재 REB 대상 old + accepted new
# ---------------------------------------------------------------------------
final_map_repl = pd.concat(
    [old_output, new_output],
    ignore_index=True,
    sort=False,
)

assert len(old_output) == old_current_count
assert len(final_map_repl) == old_current_count + len(new_output)
assert len(final_map_repl) >= old_current_count

new_final_keys = list(map(tuple, new_output[r114_cols].to_numpy()))
new_invalid_count = sum(key not in aptsub_key_set for key in new_final_keys)
assert new_invalid_count == 0, (
    f"p_aptsub에 없는 new R114 조합이 {new_invalid_count:,}건 있습니다."
)

# new 추가로 DB PK 중복이 증가하지 않아야 한다.
final_compare = final_map_repl.copy()
final_compare["r114_물건종류코드_key"] = (
    final_compare["r114_물건종류코드"].fillna("").astype(str).str.strip().str.upper()
)
final_compare["r114_기본정보코드_key"] = (
    final_compare["r114_기본정보코드"].fillna("").astype(str).str.strip()
)
final_compare["r114_평형_key"] = (
    final_compare["r114_평형"].map(normalize_r114_pyung)
)
final_compare["r114_평형타입_key"] = (
    final_compare["r114_평형타입"].map(normalize_r114_type)
)
old_duplicate_pk_count = int(
    old_current_compare.duplicated(subset=compare_pk_cols, keep=False).sum()
)
final_duplicate_pk_count = int(
    final_compare.duplicated(subset=compare_pk_cols, keep=False).sum()
)
assert final_duplicate_pk_count == old_duplicate_pk_count, (
    "new 추가로 DB PK 중복이 증가했습니다: "
    f"current old={old_duplicate_pk_count:,}, final={final_duplicate_pk_count:,}"
)

final_current_units = final_map_repl[unit_cols].copy()
for col in unit_cols:
    final_current_units[col] = pd.to_numeric(
        final_current_units[col], errors="coerce"
    ).astype("Int64")
final_current_units = final_current_units.dropna().drop_duplicates()
unmapped_reb_units = reb_population.merge(
    final_current_units,
    on=unit_cols,
    how="left",
    indicator=True,
)
unmapped_reb_units = unmapped_reb_units[
    unmapped_reb_units["_merge"].eq("left_only")
].drop(columns=["_merge"])

print("=" * 72)
print("REB10 최종 결과: 현재 REB 대상 old + 실제 p_aptsub 기반 new")
print("=" * 72)
print(f"old 원본 전체 행 수             : {old_full_count:,}")
print(f"현재 REB 대상 old 행 수         : {old_current_count:,}")
print(f"현재 REB 대상이 아닌 과거 old   : {old_history_count:,}")
print(f"최종 채택 new 행 수             : {len(new_output):,}")
print(f"최종 old+new 행 수              : {len(final_map_repl):,}")
print(f"행 수 검산                      : {old_current_count:,} + {len(new_output):,}")
print(f"new p_aptsub 불일치             : {new_invalid_count:,}")
print(f"현재 old DB PK 중복 관련 행     : {old_duplicate_pk_count:,}")
print(f"최종 DB PK 중복 관련 행         : {final_duplicate_pk_count:,}")
print(f"new 제외 후보                   : {len(new_rejected):,}")
print(f"현재 REB 단지+평코드 모집단     : {len(reb_population):,}")
print(f"현재 REB 매핑 단지+평코드       : {len(final_current_units):,}")
print(f"현재 REB 미매핑 단지+평코드     : {len(unmapped_reb_units):,}")
print("=" * 72)

if not new_rejected.empty:
    print("new 제외 사유:")
    print(new_rejected["제외사유"].value_counts(dropna=False))

display(final_map_repl.head(20))
