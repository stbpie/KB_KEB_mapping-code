# -*- coding: utf-8 -*-
from pathlib import Path

from docx import Document
from docx.enum.table import WD_CELL_VERTICAL_ALIGNMENT, WD_TABLE_ALIGNMENT
from docx.enum.text import WD_ALIGN_PARAGRAPH
from docx.oxml import OxmlElement
from docx.oxml.ns import qn
from docx.shared import Inches, Pt


BASE_DIR = Path(__file__).resolve().parent
OUT_DIR = BASE_DIR / "result"
OUT_DIR.mkdir(exist_ok=True)
OUT_PATH = OUT_DIR / "REB16_매핑프로세스_보고서_20260707.docx"


def set_font(run, size=10, bold=False):
    run.font.name = "Malgun Gothic"
    run._element.rPr.rFonts.set(qn("w:eastAsia"), "Malgun Gothic")
    run.font.size = Pt(size)
    run.bold = bold


def set_cell_shading(cell, fill):
    tc_pr = cell._tc.get_or_add_tcPr()
    shd = OxmlElement("w:shd")
    shd.set(qn("w:fill"), fill)
    tc_pr.append(shd)


def set_cell_text(cell, text, bold=False):
    cell.text = ""
    p = cell.paragraphs[0]
    run = p.add_run(str(text))
    set_font(run, size=9, bold=bold)
    cell.vertical_alignment = WD_CELL_VERTICAL_ALIGNMENT.CENTER


def add_table(doc, headers, rows, widths=None):
    table = doc.add_table(rows=1, cols=len(headers))
    table.style = "Table Grid"
    table.alignment = WD_TABLE_ALIGNMENT.CENTER

    for i, header in enumerate(headers):
        cell = table.rows[0].cells[i]
        set_cell_text(cell, header, bold=True)
        set_cell_shading(cell, "D9EAF7")
        if widths:
            cell.width = Inches(widths[i])

    for row in rows:
        cells = table.add_row().cells
        for i, value in enumerate(row):
            set_cell_text(cells[i], value)
            if widths:
                cells[i].width = Inches(widths[i])
    doc.add_paragraph("")


def add_heading(doc, text, level=1):
    p = doc.add_heading(text, level=level)
    for run in p.runs:
        set_font(run, size=14 if level == 1 else 12, bold=True)


def add_para(doc, text):
    p = doc.add_paragraph(text)
    for run in p.runs:
        set_font(run, size=10)


def add_bullets(doc, items):
    for item in items:
        p = doc.add_paragraph(style="List Bullet")
        run = p.add_run(item)
        set_font(run, size=10)


def build_report():
    doc = Document()
    section = doc.sections[0]
    section.top_margin = Inches(0.7)
    section.bottom_margin = Inches(0.7)
    section.left_margin = Inches(0.75)
    section.right_margin = Inches(0.75)

    styles = doc.styles
    styles["Normal"].font.name = "Malgun Gothic"
    styles["Normal"]._element.rPr.rFonts.set(qn("w:eastAsia"), "Malgun Gothic")
    styles["Normal"].font.size = Pt(10)

    p = doc.add_paragraph()
    p.alignment = WD_ALIGN_PARAGRAPH.CENTER
    run = p.add_run("REB 단지·평형 매핑 프로세스 보고서")
    set_font(run, size=18, bold=True)

    p = doc.add_paragraph()
    p.alignment = WD_ALIGN_PARAGRAPH.CENTER
    run = p.add_run("기준 코드: 미매핑_REB16.py / 작성일: 2026-07-07")
    set_font(run, size=10)

    doc.add_paragraph("")

    add_heading(doc, "1. 목적")
    add_para(
        doc,
        "본 프로세스는 한국부동산원(REB)의 단지코드·평코드를 R114 아파트코드·평형·평형타입과 "
        "연결하여 운영 적재용 최종 매핑 테이블을 생성하는 작업이다. 최신본은 NEW 매핑을 우선 "
        "적용하고, NEW와 동일한 R114 조합만 OLD에서 교체하며, 그 외 기존 수기 매핑은 현재 REB "
        "모집단 안에서 보존하는 구조이다.",
    )

    add_heading(doc, "2. 최종 산출물")
    add_table(
        doc,
        ["구분", "파일명", "용도"],
        [
            [
                "운영 적재용",
                "NEW+OLD_현재REB_최종매핑테이블_REB16_{run_date}.xlsx",
                "기존 최종 스키마 기준 산출물. 매핑방식 컬럼 없음.",
            ],
            [
                "검수용",
                "NEW+OLD_현재REB_최종매핑테이블_REB16_check_{run_date}.xlsx",
                "운영 적재용과 동일한 행에 매핑방식(new/old) 컬럼을 추가한 검수 파일.",
            ],
        ],
        [1.1, 3.0, 3.0],
    )

    add_heading(doc, "3. 전체 처리 흐름")
    add_table(
        doc,
        ["단계", "처리 내용", "주요 산출/기준"],
        [
            ["1", "R114 P_APT/P_APTSUB 로드", "자사 아파트 단지 및 평형 기준정보 준비"],
            ["2", "REB APT/ADDR/PYN 로드 및 결합", "한국감정원_merged2 생성. 현재 REB 단지+평코드 모집단의 원천"],
            ["3", "주소정보 및 주소 개편 보정정보 로드", "법정동코드 매핑, 전남광주통합특별시 및 인천 구 개편 반영"],
            ["4", "R114 단지 전처리", "주소 정규화, 법정동코드 부여, 번지/기타번지 정리"],
            ["5", "REB 단지 전처리", "도시형 제외, 평형별세대수 합산으로 총세대수 계산, 법정동코드 생성 및 변경후 코드 적용"],
            ["6", "REB 단지 매핑", "법정동코드+번지, 법정동코드+단지명+총세대수, 단지명 유사도 순서로 아파트코드 확정"],
            ["7", "평형 매핑", "단지 매핑 성공분 대상으로 평형/타입 및 면적 기준 매핑"],
            ["8", "매핑 이력 생성", "각 평형 매핑 단계에서 선택된 R114 조합을 mapping_history_df로 구성"],
            ["9", "NEW 후보 검증 및 채택", "필수값, 기준 조합, 동일 PK 복수배정 여부 검증"],
            ["10", "OLD 보완 및 최종 결합", "현재 REB 모집단 안의 OLD를 유지하되 NEW와 동일 R114 PK인 OLD만 교체"],
            ["11", "주소/PK 검증 및 저장", "주소 개편 전 명칭 잔존, 모집단 밖 결과, DB PK 충돌 검증 후 저장"],
        ],
        [0.6, 3.0, 3.5],
    )

    add_heading(doc, "4. REB 모집단 생성 기준")
    add_para(
        doc,
        "REB 모집단은 한국감정원_APT, 한국감정원_ADDR, 한국감정원_PYN을 결합하여 생성한다. "
        "APT와 ADDR은 행정구역 코드로 결합하고, 여기에 PYN을 단지코드 기준으로 결합한다. "
        "최종적으로 한국감정원_merged2의 고유 단지코드가 단지 모집단이며, 고유 단지코드+평코드가 "
        "단지+평형 모집단이다.",
    )
    add_table(
        doc,
        ["구분", "기준"],
        [
            ["단지 모집단", "한국감정원_merged2의 단지코드 고유값"],
            ["단지+평코드 모집단", "한국감정원_merged2의 단지코드+평코드 고유값"],
            ["총세대수", "한국감정원_PYN의 평형별세대수를 단지코드 기준으로 합산"],
        ],
        [1.7, 5.4],
    )

    add_heading(doc, "5. 주소 개편 반영")
    add_para(
        doc,
        "REB16에는 2026년 2분기 주소 개편 사항을 반영한다. 첨부된 "
        "주소정보_법정동코드_변경전후_20262Q.xlsx를 이용하여 변경전 법정동코드를 변경후 "
        "법정동코드로 치환하고, 최종 결과 주소도 변경후 주소명 기준으로 보정한다.",
    )
    add_table(
        doc,
        ["대상", "처리 기준"],
        [
            ["전라남도/광주광역시", "최종 결과에서 전남광주통합특별시 기준으로 보정"],
            ["인천광역시 동구/서구/중구", "제물포구, 검단구, 서해구, 영종구 등 변경후 구명 기준으로 보정"],
            ["검증", "최종 결과에 광주/광주광역시/전남/전라남도 또는 인천 동구/서구/중구가 남으면 중단"],
        ],
        [2.0, 5.1],
    )

    add_heading(doc, "6. 단지 매핑 로직")
    add_table(
        doc,
        ["단계", "매칭 기준", "설명"],
        [
            ["1차", "법정동코드 + 번지", "R114 번지/기타번지와 REB 번지를 정리한 뒤 동일 법정동코드 안에서 지번 일치 여부를 확인한다."],
            ["2차", "법정동코드 + 단지명 + 총세대수", "1차 실패 단지를 대상으로 동일 조합에서 R114 후보가 유일할 때만 매핑한다."],
            ["3차", "법정동코드 내 단지명 유사도", "동일 법정동코드 안에서 rapidfuzz 유사도 기준을 적용한다. 1위와 2위 점수차가 작아 모호한 경우는 제외한다."],
        ],
        [0.8, 2.2, 4.1],
    )

    add_heading(doc, "7. 평형 매핑 로직")
    add_table(
        doc,
        ["단계", "매칭 기준", "설명"],
        [
            ["1차", "아파트코드 + 평형 + 평형타입", "R114 평형/타입과 REB 평형/타입이 직접 일치하는 경우를 우선 채택한다."],
            ["1.5차", "아파트코드 + 전용면적 + 공용면적", "평형/타입 직접 일치 실패건 중 전용·공용면적 조합이 R114 기준에서 유일할 때 채택한다."],
            ["2차", "아파트코드 + 전용면적", "전용면적 기준으로 R114 후보가 유일한 경우 채택하며, 정확일치 후 허용오차 ±0.01, ±0.02 순서로 적용한다."],
        ],
        [0.8, 2.3, 4.0],
    )

    add_heading(doc, "8. NEW와 OLD 결합 방식")
    add_para(
        doc,
        "최신 로직은 단순히 단지코드+평코드 기준으로 OLD를 통째로 제거하지 않는다. NEW로 채택된 "
        "R114 DB PK와 동일한 OLD만 교체하고, 같은 REB 단위에 대해 다른 R114 조합으로 존재하던 "
        "OLD는 보존한다. 이는 기존 수기 매핑의 복수 타입 정보를 가능한 한 유지하기 위한 구조이다.",
    )
    add_table(
        doc,
        ["구분", "처리"],
        [
            ["NEW 후보", "mapping_history_df에서 생성 후 필수값, 기준 조합, 동일 PK 복수배정을 검증한다."],
            ["OLD 유지 대상", "현재 REB 단지코드+평코드 모집단 안에 존재하는 OLD 행만 유지한다."],
            ["OLD 교체 기준", "NEW와 동일한 R114 DB PK를 가진 OLD만 제거한다."],
            ["OLD 보존 기준", "NEW와 다른 R114 조합인 OLD는 보존한다."],
        ],
        [1.6, 5.5],
    )

    add_heading(doc, "9. 검수용 매핑방식 컬럼")
    add_para(
        doc,
        "REB16에서는 운영 적재용 파일과 별도로 검수용 파일을 저장한다. 검수용 파일에는 매핑방식 "
        "컬럼이 추가되며, new_output에서 온 행은 new, old_output에서 온 행은 old로 표시한다.",
    )
    add_table(
        doc,
        ["값", "의미"],
        [
            ["new", "현재 자동 매핑 로직으로 채택된 신규 매핑 행"],
            ["old", "기존 수기 매핑에서 승계된 행"],
        ],
        [1.2, 5.9],
    )

    add_heading(doc, "10. 최종 검증 항목")
    add_table(
        doc,
        ["검증 항목", "검증 목적"],
        [
            ["현재 REB 모집단 밖 결과 여부", "현재 매핑 대상이 아닌 단지코드+평코드가 결과에 포함되지 않도록 확인"],
            ["주소 개편 전 명칭 잔존 여부", "개편 전 주소명이 최종 결과에 남지 않도록 확인"],
            ["NEW 기준 조합 검증", "NEW 후보의 R114 조합이 기준정보와 일치하는지 확인"],
            ["동일 R114 DB PK 충돌", "동일 R114 조합이 최종 결과에서 중복 적재되지 않도록 확인"],
            ["r114_평형 5자리 처리", "최종 저장 전 r114_평형을 5자리 문자열로 통일"],
        ],
        [2.4, 4.7],
    )

    add_heading(doc, "11. 최근 실행 기준 집계 예시")
    add_para(doc, "2026-07-03 실행 결과 기준 집계는 아래와 같다. DB 원천이 갱신되면 REB 모집단 수는 달라질 수 있다.")
    add_table(
        doc,
        ["구분", "매핑 대상", "매핑 건수", "매핑률", "미매핑"],
        [
            ["단지", "24,366", "23,285", "95.56%", "1,081"],
            ["단지+평형", "95,079", "85,865", "90.31%", "9,214"],
        ],
        [1.3, 1.4, 1.4, 1.2, 1.2],
    )
    add_para(
        doc,
        "위 수치는 한국감정원 원천 테이블의 현재 상태를 기준으로 산출된다. 2026-06-26 대비 매핑 대상이 "
        "증가한 것은 한국감정원_APT/PYN 원천 모집단 증가에 따른 것으로 확인되었다.",
    )

    add_heading(doc, "12. 운영 시 유의사항")
    add_bullets(
        doc,
        [
            "운영 적재에는 REB16 최종 파일을 사용하고, NEW/OLD 출처 확인이 필요할 때는 REB16_check 파일을 사용한다.",
            "한국감정원 원천 테이블이 갱신되면 매핑 대상 단지 수와 평코드 수가 변동될 수 있다.",
            "OLD에서 승계된 행 중 일부는 과거 수기 매핑 오류가 남아 있을 수 있으므로, 이상 케이스는 check 파일의 매핑방식 컬럼으로 출처를 확인한다.",
            "주소 개편 엑셀 파일은 미매핑_REB16.py와 같은 폴더에 두고 실행한다.",
        ],
    )

    doc.save(OUT_PATH)


if __name__ == "__main__":
    build_report()
    print(OUT_PATH)
