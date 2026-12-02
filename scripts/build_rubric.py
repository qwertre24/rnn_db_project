"""生成评分标准 Excel（4 个工作表）。

用法：python -m scripts.build_rubric
"""
from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from openpyxl import Workbook  # noqa: E402
from openpyxl.styles import Alignment, Border, Font, PatternFill, Side  # noqa: E402
from openpyxl.utils import get_column_letter  # noqa: E402

# 交付目录：原布局要求本仓库位于 <交付>/RNN与数据库大作业_教师包/03_参考实现/ 下。
# 单独 clone 出来时三级父目录可能是系统目录（不可写），此时回退到项目内的 交付/。
_PKG_ROOT = ROOT.parent.parent.parent / "交付" / "RNN与数据库大作业_教师包"
try:
    _PKG_ROOT.mkdir(parents=True, exist_ok=True)
except OSError:
    _PKG_ROOT = ROOT / "交付" / "RNN与数据库大作业_教师包"
OUT_DIR = _PKG_ROOT / "02_评分标准"
OUT_DIR.mkdir(parents=True, exist_ok=True)

FONT_CN = "微软雅黑"
TITLE_FILL = PatternFill("solid", fgColor="3370FF")
HEAD_FILL = PatternFill("solid", fgColor="E1EAFF")
SUB_FILL = PatternFill("solid", fgColor="F4F7FB")
LINE = Side(style="thin", color="B8C7D9")
THIN = Border(left=LINE, right=LINE, top=LINE, bottom=LINE)
NO_BORDER = Border()


def style_title(ws, text, last_col, sub=None):
    ws.merge_cells(start_row=1, start_column=1, end_row=1, end_column=last_col)
    c = ws.cell(1, 1, text)
    c.fill = TITLE_FILL
    c.font = Font(name=FONT_CN, size=14, bold=True, color="FFFFFF")
    c.alignment = Alignment(horizontal="left", vertical="center", indent=1)
    ws.row_dimensions[1].height = 32
    if sub:
        ws.merge_cells(start_row=2, start_column=1, end_row=2, end_column=last_col)
        c2 = ws.cell(2, 1, sub)
        c2.font = Font(name=FONT_CN, size=9, color="595959")
        c2.alignment = Alignment(horizontal="left", vertical="center", indent=1)
        ws.row_dimensions[2].height = 20


def style_header(ws, row, ncol):
    for col in range(1, ncol + 1):
        c = ws.cell(row, col)
        c.fill = HEAD_FILL
        c.font = Font(name=FONT_CN, size=10, bold=True, color="133C9A")
        c.alignment = Alignment(horizontal="center", vertical="center", wrap_text=True)
        c.border = Border(left=LINE, right=LINE, top=LINE,
                          bottom=Side(style="medium", color="3370FF"))
    ws.row_dimensions[row].height = 30


def write_row(ws, row, values, aligns, height=52, fill=None, bold=False, size=10):
    for i, v in enumerate(values, start=1):
        c = ws.cell(row, i, v)
        c.font = Font(name=FONT_CN, size=size, bold=bold)
        c.alignment = Alignment(horizontal=aligns[i - 1], vertical="center", wrap_text=True)
        c.border = THIN
        if fill:
            c.fill = fill
        if isinstance(v, float) and v < 1:
            c.number_format = "0%"
        elif isinstance(v, int):
            c.number_format = "0"
    ws.row_dimensions[row].height = height


def set_widths(ws, widths):
    for i, w in enumerate(widths, start=1):
        ws.column_dimensions[get_column_letter(i)].width = w


# ---------------------------------------------------------------- 数据
DIMENSIONS = [
    ("一、数据库设计", 0.25, [
        ("D1", "ER 与表结构", 8,
         "实体关系完整、基数正确；表结构支撑三类查询；范式判断有理有据；反范式处有说明",
         "ER 完整、表结构合理，能说清取舍",
         "ER 齐全，表结构可用但存在冗余或字段缺失",
         "表够用，ER 有遗漏，主外键不完整",
         "表结构无法支撑查询，无 ER 或明显错误"),
        ("D2", "索引与查询优化", 5,
         "复合索引针对真实查询；有 EXPLAIN 加索引前后对比与耗时数据",
         "索引有依据，附 EXPLAIN",
         "加了索引但说不清服务哪个查询",
         "索引随意加，无验证",
         "无索引设计或索引无效"),
        ("D3", "视图与触发器", 6,
         "视图被接口真实使用；触发器承担业务职责（如自动建告警与抑制），并能解释规则",
         "对象可用且有业务意义",
         "视图是摆设或触发器仅演示语法",
         "仅有对象定义，未被使用",
         "无视图或无触发器"),
        ("D4", "存储过程与事务", 3,
         "存储过程/函数可调用出结果；批量写入分批提交并给出耗时",
         "有实现，事务使用基本正确",
         "有实现但无批量优化",
         "仅单条写入，无事务说明",
         "未实现"),
        ("D5", "数据血缘与数据字典", 3,
         "能说清每张表由谁、何时、以什么参数写入；附数据字典",
         "血缘基本清楚",
         "有说明但存在缺口",
         "仅列出表名",
         "无血缘说明"),
    ]),
    ("二、模型与实验", 0.30, [
        ("M1", "数据切分与信息泄漏", 5,
         "严格按时间切分，训练/校准/测试互不重叠，无标签泄漏",
         "切分正确，口径清楚",
         "切分正确但校准集来源含糊",
         "随机切分或测试集参与调参",
         "存在标签泄漏"),
        ("M2", "序列建模合理性", 8,
         "结构清晰（编码—瓶颈—解码），前向传播与张量形状说明准确，只用正常样本训练的动机讲透",
         "结构正确、动机清楚",
         "结构正确，动机表述一般",
         "结构有误或不完整",
         "非 RNN 或无法解释结构"),
        ("M3", "特征工程", 6,
         "≥8 维且含趋势特征，逐项说明物理含义与针对的故障形态",
         "特征齐全，有针对性说明",
         "特征齐全但缺趋势特征或说明单薄",
         "特征不足 8 维",
         "特征与故障类型无关"),
        ("M4", "阈值标定与评估口径", 5,
         "阈值取自校准集分位数，给出不同分位的对比，精确率/召回率/F1/AUC 齐全",
         "阈值有依据，指标齐全",
         "阈值有依据，指标缺 1 项",
         "阈值来源不清",
         "用测试集定阈值"),
        ("M5", "对比与按类型召回", 4,
         "≥3 组对比（模型/聚合方式/超参），按故障类型报召回并解释差异",
         "有对比与分类召回",
         "仅 1 组对比",
         "有对比但无分析",
         "无对比实验"),
        ("M6", "错误分析深度", 2,
         "≥3 类错误，每类有现象、原因、改法与验证",
         "2 类错误且有分析",
         "有错误描述但无原因",
         "无错误分析",
         "只罗列指标，不谈问题"),
    ]),
    ("三、系统实现", 0.20, [
        ("A1", "接口设计与可用性", 6,
         "≥5 个接口且含写接口；入参校验、错误处理、返回结构清晰",
         "接口齐备可用",
         "接口齐备但无错误处理",
         "接口不足 5 个",
         "接口不可用"),
        ("A2", "看板信息设计", 6,
         "三块核心内容齐全；曲线带异常标记；一屏能判断“哪台设备、多严重”",
         "功能齐全，可读",
         "缺一块核心内容",
         "仅静态表格",
         "无前端"),
        ("A3", "告警闭环", 5,
         "支持接单、处置、闭环；处置记录落库；状态与记录一致",
         "闭环可用，记录完整",
         "闭环可用但记录不全",
         "仅状态字段，无记录",
         "无闭环"),
        ("A4", "一键脚本与代码规范", 3,
         "一条命令跑通全流程；README 能让陌生人复现；命名与结构清晰",
         "脚本可用，文档基本够",
         "需手工改几处才能跑",
         "无一键脚本",
         "无法复现"),
    ]),
    ("四、报告质量", 0.15, [
        ("R1", "结构与论证", 5,
         "按模板章节完整；每个设计选择都有理由与代价分析",
         "结构完整、论证到位",
         "结构完整，论证较空泛",
         "缺章节或前后矛盾",
         "结构残缺"),
        ("R2", "图表与数据规范", 4,
         "图表连续编号、有图题表题、单位与口径清楚、数据与代码一致",
         "图表规范，数据一致",
         "图表齐全但编号或口径有小错",
         "图表不规范",
         "无图表或数据前后矛盾"),
        ("R3", "表达与可读性", 3,
         "术语准确、行文平实、无套话与错别字",
         "通顺清楚",
         "可用但冗长",
         "表达混乱",
         "难以读懂"),
        ("R4", "参考文献与附录", 3,
         "≥5 条可查证文献、格式统一；附录含分工、代码说明、运行说明",
         "文献与附录齐全",
         "文献或附录缺 1 项",
         "格式不统一",
         "无参考文献"),
    ]),
    ("五、答辩表现", 0.10, [
        ("P1", "现场演示", 5,
         "按脚本演示，一键跑通，看板与告警处置现场可操作，数据与报告一致",
         "演示顺畅，基本可复现",
         "演示需临时救场",
         "演示失败但能解释",
         "无法演示"),
        ("P2", "追问回答", 3,
         "能回答数据库、模型、工程三类追问，答不上时能说出边界",
         "大部分能答",
         "能答一半",
         "多数答不上",
         "无法回答"),
        ("P3", "分工清晰", 2,
         "每人能讲清自己那部分的设计与实现",
         "分工明确",
         "分工含糊",
         "仅一人讲解",
         "讲不出自己的部分"),
    ]),
]


def build_rubric(ws):
    headers = ["编号", "评分维度", "评分点", "权重", "分值", "优秀（A）", "良好（B）", "合格（C）", "不合格（D）"]
    style_title(ws, "《RNN 与数据库综合大作业》评分标准（总分 100 分）", len(headers),
                "说明：各维度小计为 100 分；等级描述为评分参照，教师可按实际表现落在等级之间。"
                "现场演示为必要条件，详见「扣分与红线」工作表。")
    ws.append([])
    row = 3
    for i, h in enumerate(headers, start=1):
        ws.cell(row, i, h)
    style_header(ws, row, len(headers))
    set_widths(ws, [7, 14, 20, 8, 7, 40, 32, 30, 30])
    ws.freeze_panes = "A4"

    aligns = ["center", "left", "left", "center", "center", "left", "left", "left", "left"]
    cur = 4
    total = 0
    for dim_name, weight, items in DIMENSIONS:
        start = cur
        for it in items:
            code, point, score = it[0], it[1], it[2]
            desc = list(it[3:7]) + [""] * 4
            a, b, c_, d = desc[0], desc[1], desc[2], desc[3]
            write_row(ws, cur, [code, dim_name if cur == start else "", point, 0, score, a, b, c_, d], aligns,
                      height=58)
            ws.cell(cur, 4).value = weight
            ws.cell(cur, 5).number_format = "0"
            total += score
            cur += 1
        ws.merge_cells(start_row=start, start_column=2, end_row=cur - 1, end_column=2)
        ws.cell(start, 2).alignment = Alignment(horizontal="left", vertical="center", wrap_text=True)
        # 小计行
        sub_total = sum(it[2] for it in items)
        write_row(ws, cur, ["", "", f"{dim_name}　小计", weight, sub_total,
                            "本维度按评分点得分累加，不额外加分", "", "", ""],
                  aligns, height=24, fill=SUB_FILL, bold=True)
        ws.cell(cur, 4).number_format = "0%"
        cur += 1

    write_row(ws, cur, ["", "", "合计", 1.0, total, "五个维度相加即为总分；无额外加分项", "", "", ""],
              aligns, height=26, fill=SUB_FILL, bold=True)
    ws.cell(cur, 4).number_format = "0%"
    ws.freeze_panes = "A4"


def build_deduction(ws):
    headers = ["类别", "情形", "处理方式", "说明"]
    style_title(ws, "扣分项与红线（在总分基础上执行）", len(headers))
    ws.append([])
    for i, h in enumerate(headers, start=1):
        ws.cell(3, i, h)
    style_header(ws, 3, len(headers))
    set_widths(ws, [14, 46, 32, 52])
    ws.freeze_panes = "A4"

    rows = [
        ("红线", "把故障标签作为模型输入特征", "判定不合格，总分 0", "标签只能用于评估；教师抽查训练脚本特征列"),
        ("红线", "用测试集选择阈值或早停轮数", "模型与实验维度按 0 分计", "报告中须说明阈值来源样本"),
        ("红线", "伪造未实际运行的指标或截图", "该维度 0 分，并在总评中降一等", "教师现场重跑并核对至少三处数字"),
        ("红线", "两组提交代码完全相同", "两组均判定不合格", "含改注释、改变量名的实质性复制"),
        ("必要条件", "现场无法跑通一键流程", "总分上限 60 分", "允许现场修复后重试一次，限时 5 分钟"),
        ("必要条件", "报告数字与现场重跑结果明显不符", "总分上限 60 分", "误差在合理范围内不扣分"),
        ("扣分", "缺少 README，或按 README 无法复现", "系统实现维度扣 5 分", "README 须含依赖、命令、常见问题"),
        ("扣分", "报告无错误分析小节", "模型与实验维度扣 5 分", "只报指标不谈失败原因"),
        ("扣分", "逾期提交", "每天扣 5 分，超过 3 天不再受理", "以平台上传时间为准"),
        ("扣分", "报告保留模板灰色提示文字未删除", "报告质量维度扣 2 分", "反映提交前的整理程度"),
        ("扣分", "告警无抑制导致刷屏（日均超过 100 条）", "系统实现维度扣 3 分", "需说明抑制规则或解释为何不做"),
    ]
    r = 4
    for row in rows:
        fill = PatternFill("solid", fgColor="FBEAEA") if row[0] == "红线" else None
        write_row(ws, r, list(row), ["center", "left", "left", "left"], height=40, fill=fill)
        if row[0] == "红线":
            ws.cell(r, 1).font = Font(name=FONT_CN, size=10, bold=True, color="C00000")
        r += 1


def build_grade(ws):
    headers = ["总分区间", "等级", "成绩表述", "典型特征"]
    style_title(ws, "等级对照表", len(headers))
    ws.append([])
    for i, h in enumerate(headers, start=1):
        ws.cell(3, i, h)
    style_header(ws, 3, len(headers))
    set_widths(ws, [16, 12, 16, 78])
    ws.freeze_panes = "A4"
    rows = [
        ("90 — 100", "A", "优秀", "数据库设计有取舍并能自证；模型有对比实验与可复现的错误分析；系统可一键复现；报告能让陌生人照着重建"),
        ("80 — 89", "B", "良好", "链路完整、指标扎实；个别环节（如索引验证、对比实验）不够充分，但整体自洽"),
        ("70 — 79", "C", "中等", "功能都做了，但多为“能跑就行”：设计理由薄弱，错误分析流于表面"),
        ("60 — 69", "D", "及格", "链路勉强跑通，存在明显缺陷（如告警未闭环、阈值来源不清），但核心知识点有体现"),
        ("0 — 59", "F", "不及格", "流程跑不通、或触碰红线、或未体现序列建模与数据库设计两门课的核心要求"),
    ]
    r = 4
    for row in rows:
        write_row(ws, r, list(row), ["center", "center", "center", "left"], height=46)
        r += 1


def build_record(ws):
    headers = ["编号", "评分点", "满分", "第 1 组", "第 2 组", "第 3 组", "第 4 组", "第 5 组", "备注"]
    style_title(ws, "现场评分记录表（打印或投屏填写）", len(headers),
                "使用说明：按「评分标准」工作表的评分点逐项打分；空缺视为未评。")
    ws.append([])
    for i, h in enumerate(headers, start=1):
        ws.cell(3, i, h)
    style_header(ws, 3, len(headers))
    set_widths(ws, [7, 26, 8, 12, 12, 12, 12, 12, 26])
    ws.freeze_panes = "A4"

    r = 4
    for dim_name, _, items in DIMENSIONS:
        for code, point, score, *_ in items:
            write_row(ws, r, [code, f"{dim_name[2:]}　{point}", score, "", "", "", "", "", ""],
                      ["center", "left", "center", "center", "center", "center", "center", "center", "left"],
                      height=26)
            ws.cell(r, 3).fill = SUB_FILL
            r += 1
        sub = sum(it[2] for it in items)
        write_row(ws, r, ["", f"{dim_name}　小计", sub, "", "", "", "", "", ""],
                  ["center", "left", "center", "center", "center", "center", "center", "center", "left"],
                  height=24, fill=SUB_FILL, bold=True)
        r += 1
    write_row(ws, r, ["", "总分", 100, "", "", "", "", "", "五个维度相加"],
              ["center", "left", "center", "center", "center", "center", "center", "center", "left"],
              height=26, fill=SUB_FILL, bold=True)
    r += 2
    ws.cell(r, 1, "评分人：").font = Font(name=FONT_CN, size=10)
    ws.cell(r, 4, "日期：").font = Font(name=FONT_CN, size=10)


def main():
    wb = Workbook()
    ws1 = wb.active
    ws1.title = "评分标准"
    build_rubric(ws1)
    build_deduction(wb.create_sheet("扣分与红线"))
    build_grade(wb.create_sheet("等级对照"))
    build_record(wb.create_sheet("评分记录表"))

    for ws in wb.worksheets:
        ws.sheet_view.showGridLines = False
        ws.sheet_properties.pageSetUpPr.fitToPage = True
        ws.page_setup.orientation = "landscape" if ws.title in ("评分标准", "评分记录表") else "portrait"
        ws.print_title_rows = "1:3"

    path = OUT_DIR / "大作业评分标准.xlsx"
    wb.save(path)
    print(f"[xlsx] 评分标准已生成 {path}（{path.stat().st_size // 1024} KB）")


if __name__ == "__main__":
    main()
