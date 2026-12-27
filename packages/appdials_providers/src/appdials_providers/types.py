"""核心类型：采集上下文、结果、声明式规格。

"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Callable, Literal

from .ports import CredentialStore, RawStore, RunLogger, StateStore


class CollectError(RuntimeError):
    """采集器主动报出的、带人话解释的失败。runner 原样记进 Run.error。"""


class MissingCredential(CollectError):
    """缺凭据。单独成类，runner/doctor 据此给出「去哪配」的指引而不是堆栈。"""

    def __init__(self, key: str, hint: str = ""):
        self.key = key
        super().__init__(f"缺少凭据 {key}" + (f"——{hint}" if hint else ""))


@dataclass
class CollectContext:
    """一次采集运行的全部依赖，由宿主装配。

    conn_state 是连接作用域的状态只读入口：target 级采集器偶尔要跨读账号级状态
    （apple.ratings 的商店清单要从销售数据里动态取），但绝不该写它。
    """

    cred: CredentialStore
    raw: RawStore
    state: StateStore
    log: RunLogger
    external_id: str | None = None      # target 级采集器：App ID / 包名 / 仓库名
    options: dict = field(default_factory=dict)
    conn_state: StateStore | None = None

    def require(self, key: str, hint: str = "") -> str:
        value = self.cred.get(key)
        if not value:
            raise MissingCredential(key, hint)
        return value


@dataclass
class RunResult:
    """结构化的执行结果——执行记录能否有用的关键。

    旧实现全部返回 None，「更新 11 个，未变 154 个」只存在于日志里，进不了数据库，
    界面上只剩一个绿勾。有了 fetched/skipped 才可能自动发现「连续 15 天 fetched=0」
    这类异常（正是这次卡了半个月才被人工发现的那个 bug）。
    """

    fetched: int = 0            # 真正抓下来的条目数
    skipped: int = 0            # 已是最新而跳过的
    stats: dict = field(default_factory=dict)   # 采集器自定义，展示在 Run 详情
    partial_error: str | None = None


@dataclass(frozen=True)
class DataLine:
    """一个采集器产出的一条数据线及其正常滞后。

    expected_lag_days 放在数据线而不是采集器上：play.gcs_reports 一次拉四类报告，
    崩溃落后 4 天而装机落后 15 天——放在采集器上要么天天误报、要么真出问题也不报。
    """

    key: str
    name: str
    expected_lag_days: int


@dataclass(frozen=True)
class CollectorSpec:
    key: str                    # "apple.sales"
    provider: str
    name: str
    # connection：一次请求覆盖该账号全部 App（如苹果销售 TSV）；target：按 App 一跑一个
    scope: Literal["connection", "target"]
    default_cron: str           # 5 段 cron
    run: Callable[[CollectContext], RunResult]
    produces: tuple[DataLine, ...] = ()
    description: str = ""


@dataclass(frozen=True)
class Field:
    """凭据/目标字段声明。前端据此渲染表单——加 Provider 不需要改前端一行代码。

    help 文本是资产不是装饰：每一条都对应一次实际踩过的坑。
    """

    key: str
    label: str
    type: Literal["text", "secret", "file"] = "text"
    required: bool = False
    help: str = ""
    placeholder: str = ""


@dataclass
class TestResult:
    ok: bool
    message: str
    duration_ms: int = 0
    detail: dict = field(default_factory=dict)


@dataclass(frozen=True)
class ProviderSpec:
    key: str
    name: str
    collectors: tuple[CollectorSpec, ...]
    credential_fields: tuple[Field, ...]
    target_field: Field
    # 错误特征子串 → 可执行的提示。runner 与「测试连接」共用。
    error_hints: tuple[tuple[str, str], ...] = ()
    test: Callable[[CollectContext], TestResult] | None = None

    def explain(self, error_text: str) -> str | None:
        for needle, hint in self.error_hints:
            if needle in error_text:
                return hint
        return None
