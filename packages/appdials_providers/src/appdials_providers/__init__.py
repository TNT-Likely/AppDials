"""AppDials 数据源包。

对外只暴露 registry 与类型；宿主经三个 Protocol 端口（ports.py）注入依赖。
禁止本包 import 宿主的 src/ ——这条由 CI 检查强制。
"""

from .registry import COLLECTORS, PROVIDERS  # noqa: F401
from .types import (  # noqa: F401
    CollectContext,
    CollectError,
    CollectorSpec,
    DataLine,
    Field,
    MissingCredential,
    ProviderSpec,
    RunResult,
    TestResult,
)
