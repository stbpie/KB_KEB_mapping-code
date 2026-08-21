os.makedirs("result", exist_ok=True)
run_date = datetime.today().strftime("%Y%m%d")

final_path = f"result/NEW+OLD_현재REB_최종매핑테이블_REB10_{run_date}.xlsx"
rejected_path = f"result/REB10_NEW_제외목록_{run_date}.xlsx"
unmapped_path = f"result/REB10_단지평형_미매핑목록_{run_date}.xlsx"

final_map_repl.to_excel(final_path, index=False)
new_rejected.to_excel(rejected_path, index=False)
unmapped_reb_units.to_excel(unmapped_path, index=False)

print("최종 결과 저장:", final_path)
print("new 제외 목록 저장:", rejected_path)
print("미매핑 목록 저장:", unmapped_path)
