"""绘图工具：统一中文字体与配色，供训练评估、看板截图复用。"""
from __future__ import annotations

from pathlib import Path

import matplotlib
matplotlib.use("Agg")

from matplotlib import font_manager, pyplot as plt  # noqa: E402

_CJK_CANDIDATES = [
    "Noto Sans CJK SC", "Noto Sans CJK JP", "WenQuanYi Zen Hei",
    "Source Han Sans SC", "SimHei", "Microsoft YaHei",
]

C_MAIN = "#2b5cff"
C_FAULT = "#e5484d"
C_OK = "#16a34a"
C_GREY = "#8b8f96"


def setup(font_size: int = 11) -> bool:
    """设置中文字体；返回是否成功找到中文字体。"""
    ok = False
    for name in _CJK_CANDIDATES:
        try:
            font_manager.findfont(name, fallback_to_default=False)
            plt.rcParams["font.sans-serif"] = [name, "DejaVu Sans"]
            ok = True
            break
        except Exception:
            continue
    plt.rcParams.update({
        "font.size": font_size,
        "axes.unicode_minus": False,
        "axes.spines.top": False,
        "axes.spines.right": False,
        "axes.grid": True,
        "grid.alpha": 0.25,
        "figure.dpi": 130,
        "savefig.bbox": "tight",
    })
    return ok


def save(fig, path: Path) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    fig.savefig(path)
    plt.close(fig)
    return path
