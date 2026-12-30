"""HTTP / SSL / 时间 / 日志基建。

刻意零第三方依赖（Python 标准库 + 系统 openssl）：这些代码握着 App Store 私钥，
少一个依赖少一条供应链风险；且公司网络下装依赖经常卡住。

由旧 metrics/core.py 迁入。SSL 那段注释是几小时排障换来的，别删。
"""

from __future__ import annotations

import base64
import gzip
import json
import logging
import os
import ssl
import time
import urllib.error
import urllib.request
from datetime import date, datetime, timezone

# 包内统一走 stdlib logging：宿主把 handler 挂上来（run_log 表 + 环形缓冲 + stdout），
# trace id 经 contextvar 注入，采集器代码对此无感。
_logger = logging.getLogger("appdials.providers")


def log(msg: str) -> None:
    _logger.info(msg)


# ── SSL ────────────────────────────────────────────────────────────────

CA_BUNDLES = (
    "/opt/homebrew/etc/openssl@3/cert.pem",
    "/opt/homebrew/etc/ca-certificates/cert.pem",
    "/etc/ssl/cert.pem",
)


def _ssl_context() -> ssl.SSLContext:
    """把信任库补全。

    这台机器的 SSL_CERT_FILE 指向 Zscaler 的**单张**根证书——那是为走代理时验证被拦截重签
    的证书准备的。但我们默认绕过代理直连，拿到的是站点真实证书链（DigiCert 等），只信 Zscaler
    那一张自然验不过，报 CERTIFICATE_VERIFY_FAILED。

    所以这里两边都装：系统完整 CA bundle + 原本那张企业根证书，代理开或关都能走。
    """
    probe = ssl.create_default_context()
    if len(probe.get_ca_certs()) >= 20:
        return probe  # 信任库正常（如 Docker 容器里），不动它

    source = next((b for b in CA_BUNDLES if os.path.exists(b)), None)
    if not source:
        return probe

    # 两处都必须动，少一处都连不上：
    # ① 用 cafile 传 bundle —— create_default_context() 不带参数会自动加载
    #    SSL_CERT_FILE（本机指向 Zscaler 单证书），事后追加无法把它挤出去。
    # ② 关掉 VERIFY_X509_STRICT —— Python 3.13 起它默认开启，会要求 CA 证书的
    #    Basic Constraints 标 critical。而 Starfield Class 2 / Go Daddy Class 2
    #    这些老根没标（历史遗留），Amazon S3 的证书链恰好交叉签名到 Starfield，
    #    于是苹果 Analytics 报告全部下载失败。curl 能通就是因为它不做这项严格检查。
    #    注意不能改用剔除这些老根的办法——剔掉之后链就断了，报 "unable to get
    #    local issuer certificate"。
    ctx = ssl.create_default_context(cafile=source)
    ctx.verify_flags &= ~ssl.VERIFY_X509_STRICT

    if not _bypass_proxy():
        # 走代理时补上企业代理的根证书（若有）——MITM 型代理重签的证书链靠它验证
        enterprise_ca = ssl.get_default_verify_paths().cafile
        if enterprise_ca and os.path.exists(enterprise_ca):
            try:
                ctx.load_verify_locations(enterprise_ca)
            except ssl.SSLError:
                pass

    return ctx


def _bypass_proxy() -> bool:
    return os.environ.get("METRICS_BYPASS_PROXY", "0") == "1"


def _opener() -> urllib.request.OpenerDirector:
    """默认尊重 HTTP_PROXY / HTTPS_PROXY 等环境变量——容器部署的正常行为：
    compose 里配了代理就走代理（国内 NAS 访问 Google 靠它），没配就直连。

    METRICS_BYPASS_PROXY=1 时塞空 ProxyHandler 强制直连：这是**开发机特例**——
    企业 MITM 代理（Zscaler）会把 api.github.com / api.appstoreconnect.apple.com
    的 TLS 流掐断（broken pipe / INTERNAL_ERROR），直连反而通。
    """
    https = urllib.request.HTTPSHandler(context=_ssl_context())
    if _bypass_proxy():
        return urllib.request.build_opener(urllib.request.ProxyHandler({}), https)
    return urllib.request.build_opener(https)


OPENER = _opener()


class PermissionDenied(RuntimeError):
    """API 权限不足（HTTP 403）。

    单独成一类，好让采集逻辑跳过这一块继续跑别的，而不是整轮中断——
    苹果的密钥角色生成后改不了，换密钥是人工动作，脚本只能先绕开。
    """


def http_get(
    url: str,
    headers: dict[str, str] | None = None,
    *,
    retries: int = 3,
    timeout: int = 60,
) -> bytes:
    """GET，返回原始 body（gzip 已解压）。失败按指数退避重试。"""
    last_error: Exception | None = None
    for attempt in range(retries):
        req = urllib.request.Request(url, headers=headers or {}, method="GET")
        try:
            with OPENER.open(req, timeout=timeout) as resp:
                body = resp.read()
                # 苹果的报告接口返回 application/a-gzip，且不带 Content-Encoding
                if body[:2] == b"\x1f\x8b":
                    body = gzip.decompress(body)
                return body
        except urllib.error.HTTPError as exc:
            detail = exc.read().decode("utf-8", "replace")[:600]
            if exc.code == 403:
                raise PermissionDenied(f"HTTP 403 {url}\n{detail}") from exc
            # 其余 4xx 是请求本身的问题，重试没有意义
            if 400 <= exc.code < 500 and exc.code not in (429,):
                raise RuntimeError(f"HTTP {exc.code} {url}\n{detail}") from exc
            last_error = RuntimeError(f"HTTP {exc.code} {url}\n{detail}")
        except Exception as exc:  # noqa: BLE001 — 网络层什么都可能抛
            last_error = exc
        if attempt < retries - 1:
            time.sleep(2 ** attempt)
    raise RuntimeError(f"GET 失败 {url}: {last_error}")


def http_post_json(url: str, payload: dict, headers: dict[str, str], *, timeout: int = 60) -> dict:
    data = json.dumps(payload).encode()
    merged = {"Content-Type": "application/json", **headers}
    req = urllib.request.Request(url, data=data, headers=merged, method="POST")
    try:
        with OPENER.open(req, timeout=timeout) as resp:
            return json.loads(resp.read() or b"{}")
    except urllib.error.HTTPError as exc:
        detail = exc.read().decode("utf-8", "replace")[:600]
        if exc.code == 403:
            raise PermissionDenied(f"HTTP 403 POST {url}\n{detail}") from exc
        raise RuntimeError(f"HTTP {exc.code} POST {url}\n{detail}") from exc


def http_patch_json(url: str, payload: dict, headers: dict[str, str], *, timeout: int = 60) -> dict:
    data = json.dumps(payload).encode()
    merged = {"Content-Type": "application/json", **headers}
    req = urllib.request.Request(url, data=data, headers=merged, method="PATCH")
    try:
        with OPENER.open(req, timeout=timeout) as resp:
            return json.loads(resp.read() or b"{}")
    except urllib.error.HTTPError as exc:
        detail = exc.read().decode("utf-8", "replace")[:600]
        if exc.code == 403:
            raise PermissionDenied(f"HTTP 403 PATCH {url}\n{detail}") from exc
        raise RuntimeError(f"HTTP {exc.code} PATCH {url}\n{detail}") from exc


def http_put_json(url: str, payload: dict, headers: dict[str, str], *, timeout: int = 60) -> dict:
    data = json.dumps(payload).encode()
    merged = {"Content-Type": "application/json", **headers}
    req = urllib.request.Request(url, data=data, headers=merged, method="PUT")
    try:
        with OPENER.open(req, timeout=timeout) as resp:
            return json.loads(resp.read() or b"{}")
    except urllib.error.HTTPError as exc:
        detail = exc.read().decode("utf-8", "replace")[:600]
        if exc.code == 403:
            raise PermissionDenied(f"HTTP 403 PUT {url}\n{detail}") from exc
        raise RuntimeError(f"HTTP {exc.code} PUT {url}\n{detail}") from exc


def http_delete(url: str, headers: dict[str, str], *, timeout: int = 60) -> None:
    req = urllib.request.Request(url, headers=headers, method="DELETE")
    try:
        with OPENER.open(req, timeout=timeout) as resp:
            resp.read()
    except urllib.error.HTTPError as exc:
        detail = exc.read().decode("utf-8", "replace")[:600]
        if exc.code == 403:
            raise PermissionDenied(f"HTTP 403 DELETE {url}\n{detail}") from exc
        raise RuntimeError(f"HTTP {exc.code} DELETE {url}\n{detail}") from exc


def http_post_form(url: str, form: dict[str, str], *, timeout: int = 60) -> dict:
    import urllib.parse

    body = urllib.parse.urlencode(form).encode()
    req = urllib.request.Request(
        url, data=body,
        headers={"Content-Type": "application/x-www-form-urlencoded"}, method="POST",
    )
    with OPENER.open(req, timeout=timeout) as resp:
        return json.loads(resp.read())


# ── 时间 ────────────────────────────────────────────────────────────────


def today_utc() -> date:
    return datetime.now(timezone.utc).date()


def now_iso() -> str:
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat()


# ── base64url（JWT 用）──────────────────────────────────────────────────


def b64u(raw: bytes) -> str:
    return base64.urlsafe_b64encode(raw).rstrip(b"=").decode()
