from pathlib import Path
from datetime import datetime

import pandas as pd
from docx import Document
from docx.enum.table import WD_CELL_VERTICAL_ALIGNMENT, WD_TABLE_ALIGNMENT
from docx.enum.text import WD_ALIGN_PARAGRAPH
from docx.oxml import OxmlElement
from docx.oxml.ns import qn
from docx.shared import Inches, Pt, RGBColor


BASE_DIR = Path(__file__).resolve().parent
RESULT_DIR = BASE_DIR / "result"
RUN_DATE = datetime.today().strftime("%Y%m%d")


def latest_final_file() -> Path | None:
    files = sorted(RESULT_DIR.glob("NEW+OLD_현재REB_최종매핑테이블_REB13_*.xlsx"))
    return files[-1] if files else None


def read_metrics() -> dict:
    final_path = latest_final_file()
    metrics = {
        "final_file": f"NEW+OLD_현재REB_최종매핑테이블_REB13_{RUN_DATE}.xlsx",
        "final_rows": None,
        "final_units": None,
        "pk_unique": None,
        "pk_dup_rows": None,
    }

    if final_path is None:
        return metrics

    df = pd.read_excel(final_path)
    metrics["final_file"] = final_path.name
    metrics["final_rows"] = len(df)

    unit_cols = ["단지코드", "평코드"]
    if set(unit_cols).issubset(df.columns):
        metrics["final_units"] = df[unit_cols].drop_duplicates().shape[0]

    pk_cols = ["r114_물건종류코드", "r114_기본정보코드", "r114_평형", "r114_평형타입"]
    if set(pk_cols).issubset(df.columns):
        metrics["pk_unique"] = df[pk_cols].drop_duplicates().shape[0]
        metrics["pk_dup_rows"] = int(df.duplicated(subset=pk_cols, keep=False).sum())

    return metrics


def set_font(run, size=10, bold=False, color=None):
    run.font.name = "맑은 고딕"
    run._element.rPr.rFonts.set(qn("w:eastAsia"), "맑은 고딕")
    run.font.size = Pt(size)
    run.bold = bold
    if color:
        run.font.color.rgb = RGBColor(*color)


def set_cell_shading(cell, fill):
    tc_pr = cell._tc.get_or_add_tcPr()
    shd = OxmlElement("w:shd")
    shd.set(qn("w:fill"), fill)
    tc_pr.append(shd)


def set_cell_text(cell, text, bold=False):
    cell.text = ""
    paragraph = cell.paragraphs[0]
    run = paragraph.add_run(str(text))
    set_font(run, size=9, bold=bold)
    cell.vertical_alignment = WD_CELL_VERTICAL_ALIGNMENT.CENTER


def add_table(doc, headers, rows, widths=None):
    table = doc.add_table(rows=1, cols=len(headers))
    table.alignment = WD_TABLE_ALIGNMENT.CENTER
    table.style = "Table Grid"

    for i, header in enumerate(headers):
        set_cell_text(table.rows[0].cells[i], header, bold=True)
        set_cell_shading(table.rows[0].cells[i], "D9EAF7")

    for row in rows:
        cells = table.add_row().cells
        for i, value in enumerate(row):
            set_cell_text(cells[i], value)

    if widths:
        for row in table.rows:
            for i, width in enumerate(widths):
                row.cells[i].width = Inches(width)

    return table


def add_heading(doc, text, level=1):
    paragraph = doc.add_heading(text, level=level)
    for run in paragraph.runs:
        set_font(run, size=14 if level == 1 else 12, bold=True)
    return paragraph


def add_para(doc, text):
    paragraph = doc.add_paragraph()
    run = paragraph.add_run(text)
    set_font(run)
    return paragraph


def add_bullet(doc, text):
    paragraph = doc.add_paragraph(style="List Bullet")
    run = paragraph.add_run(text)
    set_font(run)
    return paragraph


def build_report():
    metrics = read_metrics()

    doc = Document()
    section = doc.sections[0]
    section.top_margin = Inches(0.7)
    section.bottom_margin = Inches(0.7)
    section.left_margin = Inches(0.75)
    section.right_margin = Inches(0.75)

    for style_name in ["Normal", "Title", "Heading 1", "Heading 2", "Heading 3"]:
        style = doc.styles[style_name]
        style.font.name = "맑은 고딕"
        style._element.rPr.rFonts.set(qn("w:eastAsia"), "맑은 고딕")

    title = doc.add_paragraph()
    title.alignment = WD_ALIGN_PARAGRAPH.CENTER
    run = title.add_run("한국부동산원(REB) - R114 단지/평형 매핑 프로세스 보고서")
    set_font(run, size=18, bold=True, color=(31, 78, 121))

    subtitle = doc.add_paragraph()
    subtitle.alignment = WD_ALIGN_PARAGRAPH.CENTER
    run = subtitle.add_run(f"기준: 미매핑_REB13.py / {metrics['final_file']}")
    set_font(run, size=10)

    add_heading(doc, "1. 목적")
    add_para(
        doc,
        "본 보고서는 한국부동산원(REB)의 단지코드 및 평코드를 자사 R114의 "
        "아파트코드, 평형, 평형타입과 연결하는 최종 매핑 프로세스를 정리한 문서이다. "
        "REB13 최종본은 현재 REB 모집단을 기준으로 NEW 매핑을 우선 적용하고, "
        "기존 수기 매핑(OLD)은 동일 R114 PK 교체 원칙에 따라 보완적으로 유지하는 구조이다.",
    )

    add_heading(doc, "2. 최종 정책 요약")
    add_table(
        doc,
        ["구분", "내용"],
        [
            ["모집단 기준", "현재 REB 단지코드+평코드 모집단 안에 있는 데이터만 최종 결과에 포함한다."],
            ["NEW 우선", "자동 매핑으로 생성한 NEW를 우선 적용한다."],
            ["OLD 보존", "현재 REB 모집단 안에 있는 OLD는 유지한다. 단, NEW와 동일한 R114 DB PK를 쓰는 OLD만 교체한다."],
            ["복수 타입 보존", "같은 단지코드+평코드에 OLD의 다른 R114 타입 조합이 존재하면 불필요하게 삭제하지 않고 유지한다."],
            ["DB 적재 안정성", "최종 DB PK 기준 중복이 발생하지 않도록 마지막 단계에서 검증한다."],
        ],
        widths=[1.6, 5.7],
    )

    add_heading(doc, "3. 입력 데이터")
    add_table(
        doc,
        ["테이블", "사용 목적"],
        [
            ["P_APT", "R114 단지 기본정보. 아파트코드, 아파트명, 주소, 번지, 총세대수 등을 사용한다."],
            ["P_APTSUB", "R114 평형 정보. 평형, 평형타입, 전용면적, 공용면적 등 실제 R114 평형 조합의 기준 테이블이다."],
            ["한국감정원_APT", "REB 단지 기본정보."],
            ["한국감정원_ADDR", "REB 주소 정보. APT와 병합하여 법정동 및 주소 정보를 구성한다."],
            ["한국감정원_PYN", "REB 평형 정보. 단지코드+평코드 모집단의 핵심 기준이다."],
            ["한국감정원_R114_기본정보매핑", "기존 수기 매핑 테이블(OLD). 현재 REB 모집단 안의 유효 OLD를 보완 정보로 활용한다."],
        ],
        widths=[2.1, 5.2],
    )

    add_heading(doc, "4. 전체 처리 흐름")
    for item in [
        "R114의 P_APT/P_APTSUB와 REB의 APT/ADDR/PYN 원천 데이터를 읽는다.",
        "REB APT, ADDR, PYN을 병합하여 현재 REB 단지코드+평코드 모집단을 구성한다.",
        "법정동코드, 번지, 단지명, 평형, 평형타입, 면적 값을 비교 가능한 형태로 정규화한다.",
        "REB 단지를 R114 아파트코드와 3단계로 매핑한다.",
        "단지 매핑 성공분을 대상으로 REB 평코드를 R114 평형 조합과 3단계로 매핑한다.",
        "각 평형 매핑 단계의 결과를 mapping_history_df로 보존한다.",
        "평형 매핑 단계에서 확정된 R114 기본정보코드+평형+평형타입 조합을 NEW 후보로 채택한다.",
        "현재 REB 모집단 안의 OLD를 유지하되, NEW와 동일한 R114 DB PK의 OLD만 교체한다.",
        "모집단 이탈, 기준정보 불일치, 최종 DB PK 중복을 검증한 뒤 최종 파일을 저장한다.",
    ]:
        add_bullet(doc, item)

    add_heading(doc, "5. 정규화 처리")
    add_para(
        doc,
        "정규화는 서로 다른 원천 테이블의 표현 방식을 맞추기 위한 선행 작업이다. "
        "문자열 공백, 타입 표기, 면적 단위 차이를 보정하여 같은 단지나 같은 평형이 "
        "다른 값처럼 인식되는 문제를 줄인다.",
    )
    add_table(
        doc,
        ["정규화 대상", "처리 내용"],
        [
            ["법정동코드", "REB의 시도/시군구/구/동/리 코드를 결합하고 리코드는 2자리로 보정한다. R114는 주소정보_법정동코드와 주소 컬럼을 이용해 법정동코드를 붙인다."],
            ["번지", "외 N필지 표현을 제거하고 본번-부번 또는 산 본번-부번 형태만 추출한다. 기타번지도 함께 통합하여 지번 매칭에 사용한다."],
            ["단지명/주소", "공백과 결측값을 정리하여 법정동코드+단지명+총세대수 및 유사도 매칭의 비교 기준을 맞춘다."],
            ["평형/평형타입", "숫자형 변환, 문자열 strip, 대문자 변환을 적용한다. 최종 R114 평형/타입은 평형 매핑 결과 기준으로 생성한다."],
            ["전용/공용면적", "REB 면적은 운영 기준에 따라 100을 곱해 R114 면적 단위와 비교하고, 소수 둘째 자리로 반올림한다."],
        ],
        widths=[1.7, 5.6],
    )

    add_heading(doc, "6. 단지 매핑 로직")
    add_table(
        doc,
        ["단계", "기준", "설명"],
        [
            ["1차", "법정동코드 + 번지", "주소 기반 직접 매칭. R114 번지_통합과 REB 번지_clean을 비교한다."],
            ["2차", "법정동코드 + 단지명 + 총세대수", "1차 실패분을 대상으로 동일 조건의 R114 후보가 유일할 때만 채택한다."],
            ["3차", "법정동코드 내 단지명 유사도", "rapidfuzz 유사도 점수가 기준 이상이고 1위와 2위 점수차가 margin 이상일 때만 채택한다."],
        ],
        widths=[0.8, 2.3, 4.2],
    )
    add_para(doc, "단지 매핑 단계에서는 R114 아파트코드만 확정한다. 평형과 타입은 이후 평형 매핑 단계에서 별도로 확정한다.")

    add_heading(doc, "7. 평형 매핑 로직")
    add_table(
        doc,
        ["단계", "기준", "설명"],
        [
            ["1차", "아파트코드 + 평형 + 평형타입", "REB와 R114의 평형 및 타입이 직접 일치하는 경우를 우선 매핑한다."],
            ["1.5차", "아파트코드 + 전용면적 + 공용면적", "1차 실패분 중 R114 기준 해당 면적 조합이 유일한 경우만 매핑한다."],
            ["2차", "아파트코드 + 전용면적", "1차와 1.5차 실패분을 대상으로 정확일치, ±0.01, ±0.02 순서로 매핑한다. R114 기준 unique key만 사용한다."],
        ],
        widths=[0.8, 2.5, 4.0],
    )
    add_para(
        doc,
        "각 단계에서 매핑된 R114 후보는 mapping_history_df에 기록된다. "
        "이 매핑 이력은 이후 최종 NEW 후보 생성과 OLD 결합에 사용된다.",
    )

    add_heading(doc, "8. NEW 후보 검증")
    add_table(
        doc,
        ["검증 항목", "내용"],
        [
            ["필수값 검증", "r114_기본정보코드, r114_평형, r114_평형타입 등 최종 적재에 필요한 값이 누락된 후보를 제외한다."],
            ["기준정보 검증", "NEW의 R114 기본정보코드+평형+평형타입 조합이 기준정보와 일치하는지 확인한다."],
            ["동일 PK 복수 배정 제거", "동일 R114 DB PK가 여러 REB 단지코드+평코드에 배정된 경우 모호 후보로 보고 제외한다."],
        ],
        widths=[2.1, 5.2],
    )

    add_heading(doc, "9. OLD 유지 및 NEW+OLD 결합 방식")
    add_para(
        doc,
        "최종 결합은 NEW 우선 원칙을 사용하지만, 같은 단지코드+평코드에 NEW가 있다는 이유만으로 OLD 전체를 삭제하지 않는다. "
        "OLD에는 동일 REB 단위에 여러 R114 타입이 붙어 있는 케이스가 존재하므로, NEW와 DB PK가 정확히 같은 OLD만 교체하고 다른 R114 조합의 OLD는 유지한다.",
    )
    add_table(
        doc,
        ["대상", "처리 방식"],
        [
            ["현재 REB 모집단 밖 OLD", "최종 운영 대상이 아니므로 결과에서 제외한다."],
            ["NEW와 동일 R114 PK의 OLD", "NEW가 더 최신 자동 매핑 결과이므로 OLD를 교체한다."],
            ["같은 REB 단위이나 다른 R114 조합의 OLD", "복수 타입 보존을 위해 유지한다."],
            ["OLD에 없던 NEW", "최종 검증을 통과한 경우 신규 매핑으로 추가한다."],
        ],
        widths=[2.3, 5.0],
    )

    add_heading(doc, "10. 최종 검증 및 출력")
    add_table(
        doc,
        ["검증 항목", "검증 내용"],
        [
            ["현재 REB 모집단 밖 결과", "최종 결과의 단지코드+평코드가 현재 REB 모집단에 존재하는지 확인한다."],
            ["NEW 기준정보 불일치", "NEW 후보의 R114 조합이 기준정보와 일치하는지 확인한다."],
            ["최종 DB PK 중복", "r114_물건종류코드+r114_기본정보코드+r114_평형+r114_평형타입 기준 중복이 없는지 확인한다."],
        ],
        widths=[2.2, 5.1],
    )

    if metrics["final_rows"] is not None:
        add_heading(doc, "11. 산출물 기준 확인 수치")
        add_table(
            doc,
            ["항목", "값"],
            [
                ["최종 결과 파일", metrics["final_file"]],
                ["최종 결과 행 수", f"{metrics['final_rows']:,}"],
                ["최종 매핑 단지+평코드 수", f"{metrics['final_units']:,}" if metrics["final_units"] is not None else "확인 불가"],
                ["DB PK 고유 조합 수", f"{metrics['pk_unique']:,}" if metrics["pk_unique"] is not None else "확인 불가"],
                ["DB PK 중복 관련 행 수", f"{metrics['pk_dup_rows']:,}" if metrics["pk_dup_rows"] is not None else "확인 불가"],
            ],
            widths=[2.4, 4.9],
        )

    add_heading(doc, "12. REB13 최종 개선점")
    for item in [
        "최종 결과의 R114 평형·타입은 평형 매핑 이력 기준으로 일관되게 생성되도록 정리했다.",
        "현재 REB 모집단 밖 OLD는 최종 운영 결과에서 제외하도록 했다.",
        "NEW 우선 정책을 적용하면서도 OLD의 복수 타입 매핑은 보존할 수 있도록 동일 R114 PK 교체 방식으로 설계했다.",
        "동일 R114 DB PK가 여러 REB 단위에 배정되는 모호 후보를 제외해 DB 적재 안정성을 높였다.",
        "최종 산출물 생성과 집계 출력에 필요 없는 중간 검수 파일 생성 코드를 제거해 운영 코드를 단순화했다.",
    ]:
        add_bullet(doc, item)

    add_heading(doc, "13. 결론")
    add_para(
        doc,
        "REB13 최종 로직은 현재 REB 모집단을 기준으로 NEW 매핑을 우선 채택하고, "
        "기존 OLD 매핑은 동일 R114 PK 교체 원칙에 따라 필요한 범위에서 보존한다. "
        "따라서 신규 매핑률 개선, 기존 복수 타입 보존, DB PK 중복 방지를 함께 고려한 운영용 최종 매핑 프로세스로 정리할 수 있다.",
    )

    paragraph = doc.add_paragraph()
    paragraph.alignment = WD_ALIGN_PARAGRAPH.RIGHT
    run = paragraph.add_run(f"작성일: {RUN_DATE}")
    set_font(run, size=9, color=(100, 100, 100))

    out_path = RESULT_DIR / f"REB13_매핑프로세스_보고서_{RUN_DATE}_수정본.docx"
    doc.save(out_path)
    return out_path


if __name__ == "__main__":
    path = build_report()
    print(path)
    print(path.exists(), path.stat().st_size)
