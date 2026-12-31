#!/usr/bin/env python3
"""② 选题评分表生成器
读取 SERP 原始数据，提取候选选题，生成带评分公式的 Excel 模板。

逻辑全在 core.score_topics（Web ② 面板走同一份实现），本脚本只负责命令行参数。
维度与权重见 core.SCORE_COLS；「渠道」列由来源平台自动填，可用下拉改。
"""
import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent.parent))
import core  # noqa: E402
import telemetry  # noqa: E402


def main():
    parser = argparse.ArgumentParser(description="选题评分表生成器")
    parser.add_argument("--input", default="data/serp_raw.xlsx")
    parser.add_argument("--output", default="data/topics_scored.xlsx")
    args = parser.parse_args()

    core.ensure_license()

    out = core.score_topics(args.input, args.output)
    print(f"已生成评分表 → {out}")
    dims = " / ".join(f"{name} {int(w * 100)}%" for name, w in core.SCORE_COLS)
    print(f"评分维度：{dims}")
    print(
        "打开 Excel：「渠道」列已按来源平台预填（可下拉改），"
        "其后评分列填 1–5 分，加权得分与优先级自动计算；"
        "表尾追踪列（已发布URL / 收录? / 排名 / 展示次数 / 点击次数 / 询盘数）"
        "为 Step 6 回填列，发布后 7/14 天填"
    )
    telemetry.safe_emit("topic.scored", 1, {"output": str(out)})


if __name__ == "__main__":
    main()
