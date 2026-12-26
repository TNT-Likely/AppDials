"""唯一真相源：全部 Provider 与 Collector。

COLLECTORS 由 PROVIDERS 派生，不是另写一份——手写两份清单必然漂移，
派生结构让「改了实现忘了改权威表」在结构上不可能发生。

宿主启动时拿 COLLECTORS 做幂等对账（补新增、删废弃、保留用户改过的配置），
镜像升级后新采集器自动出现。
"""

from __future__ import annotations

from .apple.provider import PROVIDER as APPLE
from .github.provider import PROVIDER as GITHUB
from .play.provider import PROVIDER as PLAY
from .types import CollectorSpec, ProviderSpec

PROVIDERS: dict[str, ProviderSpec] = {
    APPLE.key: APPLE,
    PLAY.key: PLAY,
    GITHUB.key: GITHUB,
}

COLLECTORS: dict[str, CollectorSpec] = {
    spec.key: spec
    for provider in PROVIDERS.values()
    for spec in provider.collectors
}
