"""包与宿主之间的三个端口。

这个包不知道 FastAPI、不知道 SQLAlchemy、不知道有没有数据库——它只认这三个
Protocol。宿主提供真实现（env+DB 凭据、文件系统 raw、DB 状态），测试提供假实现
（dict / 内存）。这是「加数据源不用改核心代码」能成立的结构保障：
包 import 不到 src/，想抄近路也没得抄。
"""

from __future__ import annotations

from typing import Protocol, runtime_checkable


@runtime_checkable
class CredentialStore(Protocol):
    """凭据来源。宿主实现为「env 覆盖 > DB 解密」，测试实现就是一个 dict。"""

    def get(self, key: str) -> str | None: ...


@runtime_checkable
class RawStore(Protocol):
    """原始件读写——「凡是从外部收到的先原样落盘」那条规则的落点。

    key 是相对路径（如 "sales/2026-08-05.tsv"）；前缀（provider / 连接 / target）
    由宿主拼好，采集器不关心自己被存在哪。

    mtime() 不是便利函数：Play 的月度报告文件每天都在追加，必须比对远端 updated
    与本地修改时间才能发现「文件还在但内容变了」。按「本地存在就跳过」的老写法，
    数据卡了 15 天没人发现——这个方法就是那次修复留下的接口要求。
    """

    def exists(self, key: str) -> bool: ...
    def read(self, key: str) -> bytes: ...
    def write(self, key: str, data: bytes | str) -> None: ...
    def list(self, prefix: str) -> list[str]: ...
    def mtime(self, key: str) -> float | None: ...


@runtime_checkable
class StateStore(Protocol):
    """解析产物（状态）的读写。

    这是步骤 A/B 的接缝：宿主可以把它实现成落文件（旧布局）或写 series 表（现行），
    采集器代码不用动。key 是短名（"sales_daily"），作用域前缀由宿主拼。
    """

    def load(self, key: str, default): ...
    def save(self, key: str, value) -> None: ...


@runtime_checkable
class RunLogger(Protocol):
    """采集器只管打日志；trace id 由宿主经 contextvar 注入，包本身不知道有这回事。"""

    def info(self, msg: str) -> None: ...
    def warning(self, msg: str) -> None: ...
    def error(self, msg: str, exc: BaseException | None = None) -> None: ...
