"""把 packages/ 下的本地包挂上 sys.path。

不强制 `pip install -e`：CLI / cron / 容器三种场景都能零安装直接跑。
包边界仍然成立——appdials_providers 有自己的 pyproject，且 CI 检查它
不许 import src/；这里只是宿主单方面知道包在哪，不是反向依赖。

必须被 server.py / cli.py / tests/conftest.py 最先 import。
"""

from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
_PKG = ROOT / "packages" / "appdials_providers" / "src"
if str(_PKG) not in sys.path:
    sys.path.insert(0, str(_PKG))
