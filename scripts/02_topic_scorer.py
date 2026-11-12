#!/usr/bin/env python3
"""② 选题评分表生成器
读取 SERP 原始数据，提取候选选题，生成带评分公式的 Excel 模板。
打开 Excel 填写 D–J 列（1–5 分），K/L 列自动计算加权得分和优先级。
"""
import argparse
import sys
from pathlib import Path

import pandas as pd
from openpyxl import load_workbook
from openpyxl.styles import Alignment, Font, PatternFill
from openpyxl.utils import get_column_letter

sys.path.insert(0, str(Path(__file__).parent.parent))
import core  # noqa: E402

SCORE_COLS = [
    ("受众相关", 0.20),
    ("痛点强度", 0.20),
    ("商业距离", 0.20),
    ("能力匹配", 0.15),
    ("SEO/GEO潜力", 0.10),
    ("证据强度", 0.10),
    ("差异化", 0.05),
]


def extract_topics(df):
    """从原始数据提取候选选题（PAA 问题 + 竞品标题）"""
    topics = []
    for _, r in df[df["type"] == "PAA"].iterrows():
        topics.append({
            "topic": r["title"],
            "source": f"PAA: {r['query']}",
            "source_url": r["url"],
        })
    for _, r in df[df["type"] == "organic"].iterrows():
        topics.append({
            "topic": r["title"],
            "source": f"竞品: {r['query']}",
            "source_url": r["url"],
        })
    return pd.DataFrame(topics).drop_duplicates(subset=["topic"]).reset_index(drop=True)


def main():
    parser = argparse.ArgumentParser(description="选题评分表生成器")
    parser.add_argument("--input", default="data/serp_raw.xlsx")
    parser.add_argument("--output", default="data/topics_scored.xlsx")
    args = parser.parse_args()

    df = pd.read_excel(args.input)
    topics = extract_topics(df)

    start_col = len(topics.columns)  # 在现有列之后追加评分列（pandas 3.x 安全）
    for i, (name, _weight) in enumerate(SCORE_COLS):
        topics.insert(start_col + i, name, None)
    topics["加权得分"] = None
    topics["优先级"] = None
    for name in core.TRACKING_COLS:
        topics[name] = None
    topics["备注"] = None

    out = Path(args.output)
    out.parent.mkdir(parents=True, exist_ok=True)
    topics.to_excel(out, index=False)

    wb = load_workbook(out)
    ws = wb.active
    for cell in ws[1]:
        cell.font = Font(bold=True)
        cell.fill = PatternFill("solid", start_color="D9E1F2")
        cell.alignment = Alignment(horizontal="center")

    score_start = 4
    score_end = 4 + len(SCORE_COLS) - 1
    total_col = score_end + 1
    band_col = total_col + 1

    for row in range(2, ws.max_row + 1):
        formula = "=" + "+".join(
            f"{w}*{get_column_letter(score_start + i)}{row}"
            for i, (_, w) in enumerate(SCORE_COLS)
        )
        ws.cell(row=row, column=total_col, value=formula).number_format = "0.00"
        band = (
            f'=IF({get_column_letter(total_col)}{row}>=4,"P1",'
            f'IF({get_column_letter(total_col)}{row}>=3,"P2","P3"))'
        )
        ws.cell(row=row, column=band_col, value=band)

    for col in range(1, ws.max_column + 1):
        ws.column_dimensions[get_column_letter(col)].width = 18
    ws.column_dimensions["A"].width = 8
    ws.column_dimensions["B"].width = 50
    ws.column_dimensions["C"].width = 30
    for i, _name in enumerate(core.TRACKING_COLS):
        ws.column_dimensions[get_column_letter(band_col + 1 + i)].width = 14

    wb.save(out)
    print(f"已生成评分表 → {out}")
    print(
        "请打开 Excel 填写 D–J 列评分（1–5），K 列加权得分和 L 列优先级自动计算；"
        f"{get_column_letter(band_col + 1)}–{get_column_letter(band_col + len(core.TRACKING_COLS))} 列"
        "为 Step 6 回填列（发布后 7/14 天填）"
    )


if __name__ == "__main__":
    main()
