# 三渠道数据目录使用说明

AppDials 0.13.0 · [接入规划](data-integration-plan.zh-CN.md) · [项目介绍](../README.zh-CN.md)

在「数据健康 → 数据目录」选择应用和平台。每项显示数据截至日、最近采集尝试和当前状态。展开名称查看明细、CSV/JSON 导出与单项刷新。平台角色、样本量、上报窗口及账号配置会影响报表的实际覆盖。

## App Store

- App Store Connect API 密钥沿用原连接。「收入分析」查看订阅来源、购买明细、回流资格与挽回报表。「版本复盘」查看 TestFlight 和审核进度。 [Apple Analytics 目录](https://developer.apple.com/documentation/analytics-reports/)
- 使用 App Store Connect Webhook 时，在「管理 → 应用 → 平台回调」复制该应用的回调路径与签名短语，再配置到 App Store Connect。连接保存主密钥，每个应用使用单独派生短语。 [Apple Webhook 验证](https://developer.apple.com/documentation/appstoreconnectapi/configuring-webhook-notifications)
- App Store Server Notifications V2 用于订阅、购买与退款事件。先同步「App Store 应用元数据」，再把 [Apple PKI](https://www.apple.com/certificateauthority/) 的 DER 根证书放进数据卷的 `apple-root-certificates/` 目录。也可以用 `APPDIALS_APPLE_ROOT_CERT_DIR` 指定容器内路径。将生产和沙盒回调分别配置为 `/api/events/app-store-server/<target_id>/production` 和 `/api/events/app-store-server/<target_id>/sandbox`，使用实际目标 ID 和 HTTPS 域名。
- 补采通知或查询已知交易时，在 Apple 连接中配置 In-App Purchase key，然后展开「数据目录 → App Store 购买与订阅事件 → 通知补采与交易查询」。Apple 历史仅覆盖已尝试投递的通知，生产最多 180 天，沙盒最多 30 天。本地保存验证过的摘要。 [通知历史](https://developer.apple.com/documentation/appstoreserverapi/get-notification-history) · [交易历史](https://developer.apple.com/documentation/appstoreserverapi/get-transaction-history)

## Google Play

- GCS、Developer Reporting API 与 Publisher API 使用连接中已有的账号，三个接口的权限各自验证。商店审核、Vitals 按版本和机型下钻、订阅基础方案及订单摘要均可从现有看板进入。
- RTDN 需要 Play 通知主题、Pub/Sub 拉取订阅及读取权限。在 Play 连接的 RTDN 配置中填包名映射，例如 `{"com.example.app":"projects/example/subscriptions/play-events"}`。NAS 主动拉取并在处理后确认消息。 [Google RTDN](https://developer.android.com/google/play/billing/rtdn-reference) · [Pub/Sub Pull](https://cloud.google.com/pubsub/docs/pull)
- 订单样本从已存的销售报表取最近的可用订单，最多查询 50 笔并输出汇总。旧 7 日买家数据属于历史报告。 [Play 报表](https://support.google.com/googleplay/android-developer/answer/6135870)

## GitHub

- 在「版本复盘 → 构建与审核」查看 Actions 与部署记录。在 GitHub 看板查看发布资产及其 24 小时／7 天观察窗口、Issue、PR 和 Discussions。详情标明实际覆盖范围。
- 在「管理 → 应用」给对应仓库绑定 GitHub Packages 并授予读取权限。在 GitHub 连接保存 Webhook Secret 后，可从「平台回调」获取仓库的回调路径。 [GitHub Packages](https://docs.github.com/en/rest/packages/packages) · [GitHub Webhook 验证](https://docs.github.com/en/webhooks/using-webhooks/validating-webhook-deliveries)

## 导入授权报表中的汇总数据

数据目录支持 App Store 安装历史、Play Console 报告和 GitHub Sponsors 汇总。按页面给出的列准备 UTF-8 CSV 或 JSON 数组，日期使用 `YYYY-MM-DD`，金额保留原币。先预览日期和行数，再确认导入。相同日期及维度的汇总在重新导入时替换，历史其余行保留。源报表里的个人标识可在本机汇总时去掉。
