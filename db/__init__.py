"""db 包：把项目根加入 sys.path，保证 `import config` 在任何入口都能工作。"""
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from . import db  # noqa: E402,F401
