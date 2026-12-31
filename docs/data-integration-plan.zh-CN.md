# AppDials 三渠道数据接入规划

**2026-12-31 · v0.13.0 统一交付，以 v0.12.0 为基线**

本轮范围是 **App Store、Google Play、GitHub**。逐项盘点三个渠道能通过官方接口、通知或授权报表获取的应用经营、发布与分发数据。常用指标进入现有看板，适用场景较少的数据也能在详情中查询或导出。按每个应用实际绑定的账号和权限启用，核心流程继续无需新增应用内 SDK。

## 一、先核实已经接入的数据

当前代码已覆盖 Apple 销售、Analytics、订阅和财务、公开 ASO、评价、版本和诊断，Play GCS、评价、Vitals、收入和灰度，GitHub 仓库、流量、资产和 Issue 概况。代码路径和演示样本可以证明能力存在。生产可用性要逐项记录真实账号、有效报告、数据起止日和与平台后台的差异。

| 优先复核 | 当前风险 | 处理 |
| --- | --- | --- |
| 数据健康 | 目前按平台显示固定的 11 条数据线中的适用项。已有「立即刷新」工作区改动，订阅、财务、Vitals、流量等尚缺对应健康记录 | 依采集器声明和真实能力生成目录，补每条数据的最近尝试、最近成功、资料截止日与覆盖范围 |
| Apple Analytics | 采集白名单和日期验证依赖既有报表。新的订阅事件用 `Event Date`，报表修订还可能重发过去日期 | 按报告登记字段、业务日期、粒度和修订策略。按完整分片和报告规则更新已有日期。官方 [订阅事件](https://developer.apple.com/documentation/analytics-reports/subscription-event) · [完整性与修订](https://developer.apple.com/documentation/analytics-reports/data-completeness-corrections) |
| Play Vitals | 当前慢启动查询缺 `startType`，ANR 只取总体口径，慢渲染和后台唤醒锁字段需与对应 API 核对 | 按每个指标集的实际版本、字段、必选维度和发布水位重验。只有拿到用户感知口径才显示对应官方阈值。官方 [Reporting API](https://developers.google.com/play/developer/reporting/reference/rest) · [指标及维度](https://developers.google.com/play/developer/reporting/metricset-intro) |
| Play 买家与订阅 | 旧买家获客报表不再持续生成。现有订阅明细按日期、SKU 或国家归并，多方案数据可能相互覆盖 | 旧报表保留为历史。新买家指标仅在可验证的交易覆盖范围内重建。订阅按 SKU、Base Plan、Offer 和国家保留明细。官方 [Play 批量报表](https://support.google.com/googleplay/android-developer/answer/6135870) |
| Play 发布采集 | 定时读取轨道当前会创建临时 edit，同一身份新建 edit 可能使已有 edit 失效 | 审核状态使用独立 GET。必须用 edit 读灰度比例或写入时，按应用和凭据与 AppDials 的其他编辑串行，避免定时任务争用。 [Google Edits](https://developers.google.com/android-publisher/edits) |
| 商业化对账 | 日预估与月结的差值可能包括交易时点、退款、税费、汇兑等 | 按支付渠道、结算周期、币种、交易类型分项。佣金读取报告字段或用官方定义计算，无法拆出的差异单独展示。官方 [Play 财务报表](https://support.google.com/googleplay/android-developer/answer/2482017) |
| 活跃指标 | iOS 共享诊断样本、Play 活跃装机、Vitals 分母来自不同总体 | 分开展示 DAU／WAU／MAU、活跃装机和样本量。缺少官方分母或窗口未齐时，保留空值。抽样、阈值隐藏、真实零与缺报分别标记。官方 [Apple 报表隐私](https://developer.apple.com/help/app-store-connect-analytics/overview/analytics-reports-api/) · [Play 崩溃率分母](https://developers.google.com/play/developer/reporting/reference/rest/v1beta1/vitals.crashrate/query) |
| GitHub 下载与社区 | Play 页直装趋势目前使用仓库所有 Release 资产下载，内部还有活跃人数下限字段。社区近 30 天统计只检查最近更新的 50 条 Issue | 安卓侧下载只取可识别 APK 资产，古老累计样本展示自己的覆盖期，移除活跃推算口径。社区完整分页或标注样本。 [Release Assets](https://docs.github.com/en/rest/releases/assets) |

现有实现入口见 [采集器规范](../packages/appdials_providers/src/appdials_providers/types.py)、[Apple 白名单](../packages/appdials_providers/src/appdials_providers/apple/collectors.py)、[Play 采集](../packages/appdials_providers/src/appdials_providers/play/collectors.py)、[看板数据构建](../src/services/dashboard/build.py)。

## 二、现有三大平台的接入清单

每条能力先确定官方来源，再用实际账号探测可用性。表中的「接入」指实施范围，账号授权和样本验收单独记录。

### App Store Connect

| 数据 | 接入及用途 | 条件或口径 |
| --- | --- | --- |
| Analytics 商业化 | `Subscription Event`、`Subscription State`、Purchases 详细报表。按下载来源、地区、商品、活动及优惠下钻试用转正、续费、流失和收益。留存消息与 `WIN_BACK_ELIGIBILITY` 分开呈现挽回结果和有资格回流的用户规模 | 按报表支持的维度和时间粒度展示。付费人数取官方聚合行。与现有 Sales and Trends 平行对照后逐项切换。 [Analytics 报表](https://developer.apple.com/help/app-store-connect-analytics/overview/analytics-reports-api/) · [Retention Messaging](https://developer.apple.com/documentation/analytics-reports/app-store-retention-messaging) · [Win-back 报告](https://developer.apple.com/help/app-store-connect/reference/reporting/win-back-eligibility-report) |
| 获客、安装及使用 | 补齐 Discovery、Downloads、Web Preview、预订及安装的有效细分。校验 Search、Browse、App/Web Referrer、Campaign、CPP、PPO 和 App Events。保留下载日、地区、版本、设备及安装渠道可用字段 | 对齐标准版与详细版及隐私阈值。公开榜单和搜索 API 记录采样结果，搜索结果样本加明确定义。历史 `INSTALLS` 保留导入，后续使用 Analytics 安装报表。 [Analytics 目录](https://developer.apple.com/documentation/analytics-reports/) · [Sales Reports](https://developer.apple.com/documentation/appstoreconnectapi/get-v1-salesreports) |
| 稳定性和性能 | `performanceOverviews`，补齐 `perfPowerMetrics`、`diagnosticSignatures/logs`、Expanded Crashes、会话上下文及官方可用的启动、内存、磁盘、网络、卡顿和耗电报告 | 按版本、设备和系统下钻。调用栈按需读取并限制保存范围。细分报表随 OS、数据共享、样本门槛和适用框架变化。 [Performance API 更新](https://developer.apple.com/documentation/appstoreconnectapi/app-store-connect-api-4-5-release-notes) · [Analytics 目录](https://developer.apple.com/documentation/analytics-reports/) |
| TestFlight、审核与分发 | `builds`、渠道和测试组、内测崩溃与截图反馈、`reviewSubmissions`、地区上架状态、放量。组合构建处理、内测、送审、审核到上架时间轴 | 先轮询。对应角色才显示内测数据，截图和测试员反馈仅授权查看。关联明确的构建 ID、版本和平台。 [TestFlight](https://developer.apple.com/documentation/appstoreconnectapi/prerelease-versions-and-beta-testers) · [审核提交](https://developer.apple.com/documentation/appstoreconnectapi/get-v1-apps-_id_-reviewsubmissions) |
| 评价和评论 | 扩大现有 Customer Reviews、回复状态和各区评分的覆盖。评论按地区、星级、时间和平台实际提供的版本字段归档，连接现有收件箱 | 分页、保留原文、明确未知版本。一条评论的回复状态由商店回读确认。公开各区评分保留商店地区和截点。 [App Store Customer Reviews](https://developer.apple.com/documentation/appstoreconnectapi/customer-reviews) |
| 商品与区域可售 | 读取内购、订阅组、优惠、价格、可售地区与已排定变更。给定地区检查价格或商品缺项。按需支持已采用的特殊订阅方案 | 标明地区、原币和生效日，按日快照。读取与已有商店操作权限分别呈现。 [内购与订阅 API](https://developer.apple.com/documentation/appstoreconnectapi/in-app-purchases-and-subscriptions) · [订阅价格](https://developer.apple.com/documentation/appstoreconnectapi/get-v1-subscriptions-_id_-prices) |
| 长尾框架 | 按应用探测 App Clips、Widgets、Shortcuts、CarPlay、AirPlay 等官方报告，面向采用相应能力的应用提供数据目录、维度查看和导出 | 每种数据先验字段和报告版本。没有对应功能或低于门槛时保留适用性状态。 [Analytics 目录](https://developer.apple.com/documentation/analytics-reports/) |
| 服务器事件 | App Store Connect Webhooks 接构建、审核或测试事件。App Store Server Notifications V2 接购买、退款、试用及订阅生命周期。用 Server API 查已知交易并重放漏收通知 | 两类通知独立配置和验签。交易查询依赖已有交易 ID。生产的通知历史限于已尝试投递的近 180 天，沙盒近 30 天。支付数据仍以销售和财务报表核对。 [Connect Webhooks](https://developer.apple.com/documentation/appstoreconnectapi/webhook-events) · [交易历史](https://developer.apple.com/documentation/appstoreserverapi/get-transaction-history) · [通知历史](https://developer.apple.com/documentation/appstoreserverapi/get-notification-history) |

### Google Play

| 数据 | 接入及用途 | 条件或口径 |
| --- | --- | --- |
| GCS 批量报告 | 对现行安装、卸载、设备／版本／系统、评分、评论、地区转化、来源和搜索词／UTM、销量、结算、订阅逐个建立字段目录。保留平台提供的日、周、月各自口径 | 以真实桶中的对象、编码、月份、对象版本和实际字段为准，兼容历史。重新拉取修订过的月文件，先校验再替换分区。 [批量报告字段](https://support.google.com/googleplay/android-developer/answer/6135870) |
| Vitals 和错误报告 | 用户感知崩溃与 ANR、启动、渲染、唤醒锁、LMK 和内存分位按支持维度拆版本、机型、API Level、国家及测试群。需要时查 `errorReports:search` 和样本堆栈 | 每个指标探测版本、粒度、维度、阈值和数据水位。以发布版本同期比较，保留分母。受限或预览指标按账号启用。 [Reporting API](https://developers.google.com/play/developer/reporting/reference/rest) · [错误报告](https://developers.google.com/play/developer/reporting/reference/rest/v1beta1/vitals.errors.reports/search) |
| 审核、轨道、版本 | 在已有 Tracks 灰度基础上，读取 `applications.tracks.releases.list` 的送审、审核、批准及可用状态。读取可用包、Listing、地区和测试组配置 | 直接查询审核轨道，记录接口所能返回的范围并本地存档。写入能力另用已授权的发布流程。 [轨道审核状态](https://developers.google.com/android-publisher/api-ref/rest/v3/applications.tracks.releases/list) · [Publisher API](https://developers.google.com/android-publisher/api-ref/rest) |
| 评论与预发布 | 近 7 天官方 Reviews API 补原文、设备／版本和回复状态。GCS 保历史。Console 预发布报告、内测反馈、商店实验／同行基准等先验证可授权导出的格式 | 无稳定接口的功能按实测提供导入或控制台直达。有覆盖重叠时去重。 [Reviews API](https://developers.google.com/android-publisher/reply-to-reviews) · [GCS 评论](https://support.google.com/googleplay/android-developer/answer/6135870) |
| 商品、订单、作废 | 读取订阅、基础方案、优惠、一次性商品及地区可售。订单、退款和作废做售后与对账。已有外部计费资格的应用对照 `invoice_billing_reports` | 订单查询依赖订单 ID，订单/购买查询以已有标识或可用报告为起点。作废购买接口有时间窗口。 [Publisher API](https://developers.google.com/android-publisher/api-ref/rest) · [Voided Purchases](https://developers.google.com/android-publisher/api-ref/rest/v3/purchases.voidedpurchases/list) · [外部计费报表](https://support.google.com/googleplay/android-developer/answer/6135870) |
| RTDN | 通过 Pub/Sub 拉取购买和订阅变更，再用 Publisher API 确认最新状态。输出续费、退款、异常变更和账务差异告警 | 配置应用的通知主题和读取权限。NAS 可用 Pull。消息去重、处理后确认、支持乱序。触发范围由已有计费集成和 Play 通知决定。 [RTDN](https://developer.android.com/google/play/billing/rtdn-reference) · [Pub/Sub Pull](https://cloud.google.com/pubsub/docs/pull) |

### GitHub

| 数据 | 接入及用途 | 条件或口径 |
| --- | --- | --- |
| CI 到正式发布 | Actions Runs／Jobs、Releases 和 Deployments。把耗时、失败阶段、同一构建反复重跑和正式发布按 commit、tag、构建号串起来 | 私有仓库需要相应读取权限。长期归档聚合和链接，按需查看允许访问的详情。 [Workflow Runs](https://docs.github.com/en/rest/actions/workflow-runs) · [Deployments](https://docs.github.com/en/rest/deployments/deployments) |
| 分发与回流 | 按 asset ID 快照。显示版本、平台、架构、发布后 24 小时／7 天下载变化。Traffic 补归档热门路径、引荐站以及各仓库覆盖期 | 资产新增、重传、下架和累计重置分别处理。流量 14 天窗口内按日存档，日 UV 和日独立克隆数保留各自粒度。 [Release Assets](https://docs.github.com/en/rest/releases/assets) · [Traffic](https://docs.github.com/en/rest/metrics/traffic) |
| 社区 | Issues、PR、Reviews、Discussions 与里程碑。按人类首响、处理周期、积压时长和版本问题统计，可从商店问题追到发布版本 | 状态和标签变更保留时间证据，过滤机器人和重复问题，公开面板仅出用户授权汇总。 [Issues Timeline](https://docs.github.com/en/rest/issues/timeline) · [Discussions](https://docs.github.com/en/graphql/guides/using-the-graphql-api-for-discussions) |
| GitHub Packages | 接入与仓库关联的 GitHub Packages／GHCR 版本、标签、可见性和可用状态，可在版本复盘中核对包与 Release | 仅展示官方 API 返回的字段。缺少拉取次数时展示版本状态。 [GitHub Packages](https://docs.github.com/en/rest/packages/packages) |
| 开源赞助 | GitHub Sponsors 授权报表到商业化的「赞助」分组，展示新增、续期、取消与入账 | 优先官方 CSV/JSON，按账号归属。仓库归属未知的赞助保留在账号层。 [赞助数据导出](https://docs.github.com/en/sponsors/receiving-sponsorships-through-github-sponsors/viewing-your-sponsors-and-sponsorships) |
| 仓库事件 | 可选接收 Release、Workflow、Issue、PR、Discussion 等 GitHub 事件，触发增量刷新及通知 | 优先轮询并保留校验基线。启用 Webhook 时按投递 ID 去重，按仓库映射到 App。 [GitHub Webhook 事件](https://docs.github.com/en/webhooks/webhook-events-and-payloads) |

## 三、覆盖如何验收

- **逐项登记。** 初版以 App Store Analytics 报告目录、Play GCS 与 Reporting API 指标集、GitHub 应用相关 API 为核对清单。每个数据集有明确入口、授权范围、适用应用、字段口径和历史窗口。分开记录目前能取到什么，以及对应账号实际有多少数据。
- **优先自动采集。** 有稳定接口就安排自动同步。有授权报表且结构可验时提供导入和重放。只能在控制台查看的指标标注可用范围并给出直达链接。已经停更的报表保留历史与终止日期。
- **数据到得了产品。** 每项自动接入要求能追溯最近成功、有效覆盖和操作记录，能在看板或数据详情中查询并导出。具备真实账号权限后用实际报表核对至少一个完整报告周期，再把该项标记为生产可用。
- **同一用途可以有不同来源。** 例如 Play GCS 崩溃计数、Vitals 用户感知崩溃率、错误报告样本各自都有用。覆盖记录追踪三个数据集，发布结论按各自分母、采样和发布水位给出。

## 四、数据在产品里怎么用

| 现有入口 | 增强内容 | 发布验收 |
| --- | --- | --- |
| 全部应用、总览 | 对照最新可比周期，突出版本风险、渠道变动、收益和迟报。点数字进入对应 App、日期和来源 | 任一来源缺报时，能看到缺失范围及有效周期。表内比较使用同一口径 |
| 获客 | App Store 与 Play 提供的商店来源、搜索、引荐、Campaign、地区、素材实验和付费结果。GitHub 显示仓库流量及引荐 | 明确显示官方归因和来源覆盖。有数据且口径一致的分段才出转化率 |
| 收入与订阅 | 从各渠道收入、退款税费、结算到账，下钻到 SKU、基础方案、优惠、币种及订阅留存 | 交易和状态来源并列。相同交易计一次。核对月底负调整及跨月退款 |
| 版本复盘 | CI → 内测 → 审核 → 灰度 → 正式 → 版本接受度与质量。同一窗口对比新旧版，展开出问题的机型和错误样本 | 能定位同版多个构建、临时重跑、灰度变化和未知版本反馈。证据不足时显示待确认 |
| 社区、分发与收件箱 | GitHub 社区与 Release 资产分发、双商店评论、内测反馈可关联到应用和版本 | 下载、安装、访问的统计单位随来源展示。内测反馈及证据仅授权可见 |
| 数据健康与导出 | 数据目录、按应用或数据源立即刷新、按批次重放、历史修订和导出 | 可分辨未配置、等待出报、没有变化、迟报、权限不足、限流、部分入库和重建失败。每个状态有对应动作 |
| 周报、月报、每日简报 | 复用已有信号体系，汇报有结论的报告变化、待补数据和可处理的发布／评论事件 | 相同事件重放只发一次。待补数据说明截止日期。涉及商业与反馈数据的公开分享按字段授权 |

## 五、通用能力和计量约定

1. **数据目录。** 沿用现有 Provider、Collector 和 DataLine，逐项登记数据集、应用绑定标识、所需角色、发布周期、日期字段、历史窗口、保留、修订规则和支持的维度。继续使用内部应用主键，以 App Store ID、Play 包名和 GitHub 仓库绑定应用。商品 ID、构建号和资产 ID 保留各自来源，歧义留待确认。连接测试能发现单项能力，例如 Analytics 可读但财务缺权限。记录线上脱敏样本的验证状态。
2. **同步与恢复。** 继续采用自托管向外轮询。只要有官方批量文件即可导入和重放。刷新、定时、补采按数据源作用域共享互斥。分页、游标、限额、退避、跨日迟到、有新版本替换旧分区、多段缺失和下载校验都要可重试。采集状态与看板重建状态分别记录。
3. **存储和增长。** 复用现有 SQLite、原件归档和按看板分片。保留按业务日期及版本重算的能力。对高维数据先测量规模再落分区、使用有界查询或冷归档。概览和每日简报只取汇总，按需加载明细。
4. **统一指标语义。** 数值带来源、报告期、时区、币种、计量单位和覆盖范围。独立访客、活跃用户、设备、安装、下载和克隆各保留原指标定义。只合并可相加的度量。人群去重仅在官方或已获授权的共同标识支持时计算。资金报表分开原币销售额、退款、平台费用、净收益与结算到账。
5. **事件和数据保护。** NAS 优先轮询或使用 Play Pub/Sub 出站拉取。Webhook 作为单独可选入口，复用已有中继可免公开 NAS 工作台。使用平台验证方式，持久化后确认、幂等重放、区分沙盒和生产。最小读取权限、密钥脱离日志和导出、用聚合替代没用途的个人明细。按取得数据的规则和实际运维需要限定原件保存周期。

## 六、实施与发布顺序

三个渠道并行开发，以下三组工作统一纳入 v0.13.0 并分别验收。

| 里程碑 | 首批工作 | 通过条件 |
| --- | --- | --- |
| **数据可信与刷新** | 完成工作区刷新改动，建立数据目录和真实覆盖清单。补新鲜度和执行记录。核实 Apple 报表、Play Vitals、买家历史、订阅及财务口径。 | 从 NAS 上一个已连接应用走完刷新、局部失败、迟报和历史重放。逐项能从看板追到报告与运行。 |
| **三渠道重点数据与看板** | 并行完成 Apple 渠道商业化、商品与 TestFlight，Play 地区／方案细分、Vitals 和审核，GitHub Actions、社区与资产历史。并入获客、收入和版本复盘。 | 两个商店各核对一个完整结算月。用一次真实灰度校验版本和质量指标，并核对 GitHub 发布和资产的有效观察期。 |
| **补齐适用报告与事件** | 补 Apple 的适用框架和细分报表、Play 订单／作废和能导出的控制台报表、GitHub Packages 和 Sponsors。接三渠道的适用事件入口。 | 逐项复核目录里的数据集。真实样本覆盖批量同步、官方导入和已启用的近实时事件。演练重复投递、断网补收、私网部署和从备份重建。 |

- **并行方式。** Apple、Play、GitHub 分别交付采集适配、脱敏样本和校验，复用数据健康、总览、复盘和收入入口。需要新权限的数据集先完成离线验证，再用真实账号验收。
- **有明确窗口的工作提前。** 第一期就登记正在使用的短窗口数据，优先保存 GitHub 流量和 Apple 可下载的报表实例。
- **首轮验收对象。** 优先选 BeeCount 的商店与 GitHub 数据，以及 XPlayer 的商店发布或 GitHub 资产分发数据。按 NAS 实际已连接项定样本。
- **每项完成标准。** 一条数据从读取到归档、重算、看板、健康状态和导出能走通。脱敏或合成测试覆盖空档、重复、迟报、修订、限流和权限不足。标注已在真实数据上对账的时间与范围。
- **发布验证。** 拿既有数据卷副本验证升级、回退、备份恢复和不同来源独立失败。观察同步和明细加载开销，再开启需要持续轮询的新数据集。发布记录分别标出本地回归、容器升级与真实账号数据验证的覆盖范围。
