"""通知渠道：声明式字段 + 纯函数构造请求 + 发送。

与 Provider 凭据同一个套路：CHANNEL_TYPES 声明字段结构，前端据此渲染表单，
config 加密入库。构造请求（build_request）与发送（send）分离——
构造是纯函数，离线可测；网络只在 send 里发生。

全部走 urllib（宿主已有），零新依赖。urllib 默认尊重 HTTP_PROXY 等环境变量，
与采集器 0.1.2 之后的语义一致。
"""

from __future__ import annotations

import json
import logging
import urllib.parse
import urllib.request

from ..config import get_settings

logger = logging.getLogger("appdials.notify")


def _field(key: str, label: str, type: str = "text", required: bool = True,
           help: str = "", placeholder: str = "") -> dict:
    return {"key": key, "label": label, "type": type, "required": required,
            "help": help, "placeholder": placeholder}


# 渠道声明。加渠道 = 加一个条目 + build_request 里一个分支，前端零改动。
CHANNEL_TYPES: dict[str, dict] = {
    "telegram": {
        "name": "Telegram",
        "fields": [
            _field("bot_token", "Bot Token", "secret",
                   help="@BotFather 创建 bot 后给的 token"),
            _field("chat_id", "Chat ID",
                   help="个人：给 @userinfobot 发消息拿数字 ID；群组是负数 ID"),
        ],
    },
    "bark": {
        "name": "Bark（iOS 推送）",
        "fields": [
            _field("device_key", "Device Key", "secret",
                   help="Bark App 首页那串 key"),
            _field("server", "服务器", required=False,
                   help="自建 Bark 服务时填，留空用官方 https://api.day.app",
                   placeholder="https://api.day.app"),
        ],
    },
    "feishu": {
        "name": "飞书群机器人",
        "fields": [
            _field("webhook_url", "Webhook 地址", "secret",
                   help="群设置 → 群机器人 → 自定义机器人；若开了关键词校验，"
                        "把「周报」加进关键词"),
        ],
    },
    "dingtalk": {
        "name": "钉钉群机器人",
        "fields": [
            _field("webhook_url", "Webhook 地址", "secret",
                   help="安全设置选「自定义关键词」并加入「周报」——加签模式暂不支持"),
        ],
    },
    "wecom": {
        "name": "企业微信群机器人",
        "fields": [
            _field("webhook_url", "Webhook 地址", "secret",
                   help="群右键 → 添加群机器人"),
        ],
    },
    "webhook": {
        "name": "通用 Webhook",
        "fields": [
            _field("url", "URL", "secret",
                   help="POST JSON：{title, body, url}。ntfy / 自建服务用这个"),
        ],
    },
}


def secret_keys(channel_type: str) -> set[str]:
    spec = CHANNEL_TYPES.get(channel_type) or {}
    return {f["key"] for f in spec.get("fields", []) if f["type"] == "secret"}


def build_request(channel_type: str, config: dict, title: str, body: str,
                  url: str | None, *, lang: str = "en",
                  data: dict | None = None) -> tuple[str, bytes, dict]:
    """→ (请求 URL, POST body, headers)。纯函数，测试直接断言 payload。

    data 只对通用 Webhook 生效：合并进 JSON，给自建服务逐条深链用（如早报的 items）。
    """
    link_label = "详情" if lang.lower().startswith("zh") else "Details"
    text = f"{title}\n{body}" + (f"\n\n{link_label} → {url}" if url else "")

    if channel_type == "telegram":
        api = f"https://api.telegram.org/bot{config['bot_token']}/sendMessage"
        payload = {"chat_id": config["chat_id"], "text": text,
                   "disable_web_page_preview": True}
        return api, json.dumps(payload).encode(), {"Content-Type": "application/json"}

    if channel_type == "bark":
        server = (config.get("server") or "https://api.day.app").rstrip("/")
        payload = {"title": title, "body": body + (f"\n\n{url}" if url else ""),
                   "group": "AppDials"}
        if url:
            payload["url"] = url   # Bark 点通知直接跳转
        return (f"{server}/{config['device_key']}",
                json.dumps(payload).encode(), {"Content-Type": "application/json"})

    if channel_type == "feishu":
        payload = {"msg_type": "text", "content": {"text": text}}
        return config["webhook_url"], json.dumps(payload).encode(), \
            {"Content-Type": "application/json"}

    if channel_type == "dingtalk":
        payload = {"msgtype": "text", "text": {"content": text}}
        return config["webhook_url"], json.dumps(payload).encode(), \
            {"Content-Type": "application/json"}

    if channel_type == "wecom":
        payload = {"msgtype": "text", "text": {"content": text}}
        return config["webhook_url"], json.dumps(payload).encode(), \
            {"Content-Type": "application/json"}

    if channel_type == "webhook":
        payload = {"title": title, "body": body, "url": url, **(data or {})}
        return config["url"], json.dumps(payload, ensure_ascii=False).encode(), \
            {"Content-Type": "application/json"}

    raise ValueError(f"未知渠道类型 {channel_type}")


def send(channel_type: str, config: dict, title: str, body: str,
         url: str | None = None, *, timeout: int = 20, data: dict | None = None) -> None:
    """发送。失败抛 RuntimeError（带响应摘要），由调用方记录。"""
    api, body_bytes, headers = build_request(channel_type, config, title, body, url,
                                             lang=get_settings().report_lang, data=data)
    req = urllib.request.Request(api, data=body_bytes, headers=headers, method="POST")
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            raw = resp.read()[:500].decode("utf-8", "replace")
    except urllib.error.HTTPError as exc:
        detail = exc.read()[:300].decode("utf-8", "replace")
        raise RuntimeError(f"HTTP {exc.code}：{detail}") from exc
    except Exception as exc:  # noqa: BLE001
        raise RuntimeError(str(exc)[:300]) from exc

    # 飞书/钉钉/企微把错误裹在 200 里返回，必须解 body 判断
    try:
        parsed = json.loads(raw)
        code = parsed.get("code", parsed.get("errcode", 0))
        if code not in (0, None):
            raise RuntimeError(f"渠道返回错误：{raw[:200]}")
        if channel_type == "telegram" and parsed.get("ok") is False:
            raise RuntimeError(f"Telegram 返回错误：{raw[:200]}")
    except json.JSONDecodeError:
        pass   # 非 JSON 响应（如 ntfy 返回纯文本）按成功处理

    logger.info("通知已发送（%s）：%s", channel_type, title)
