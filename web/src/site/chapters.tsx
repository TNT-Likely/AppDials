import { Link } from "react-router-dom";
import { t } from "../i18n";

const compose = `services:
  appdials:
    image: ghcr.io/tnt-likely/appdials:${__APP_VERSION__}
    ports:
      - "\${APPDIALS_BIND:-127.0.0.1}:\${APPDIALS_PORT:-8080}:8080"
    environment:
      TZ: \${TZ:-Asia/Shanghai}
      APPDIALS_REPORT_LANG: \${APPDIALS_REPORT_LANG:-en}
      APPDIALS_ADMIN_PASSWORD: \${APPDIALS_ADMIN_PASSWORD:-}
      APPDIALS_SECRET_KEY: \${APPDIALS_SECRET_KEY:-}
    volumes:
      - ./data:/app/data
    restart: unless-stopped`;

export const chapters = [
  {
    id: "start", title: t("Getting started", "快速开始"),
    content: <>
      <h2>{t("Create a free yearly recap", "免费生成年度成绩单")}</h2>
      <p><Link to="/demo/import">{t("Open the report importer", "打开报表导入页")}</Link>{t(" and choose an Apple daily sales report, a Google Play installs overview or a sample. Select your app and choose Create recap. Your files stay in your browser. You can download the image without an account or server.",
        "，选择 Apple 销售日报、Google Play 安装概览或内置样例。选好应用，点击「生成成绩单」即可预览和下载图片。报表仅在本机浏览器中处理，无需注册或部署。")}</p>
      <h2>{t("Try a release review", "从一次版本复盘开始")}</h2>
      <p><Link to="/demo/overview">{t("Open the live demo", "打开在线演示")}</Link>{t(" and pick a metric. Select a bar to see which days account for the change. Check the latest report date before drawing a conclusion. The demo uses fictional apps and synthetic data.",
        "，选择一项指标，点柱子查看哪些日期带来了变化。判断趋势前先核对最新报表日期。演示使用虚构应用和合成数据。")}</p>
      <h2>{t("Collect reports on a schedule", "在自己的服务器上定时采集")}</h2>
      <ol>
        <li><Link to="?section=docker">{t("Deploy AppDials", "部署 AppDials")}</Link>{t(" and sign in to your own instance.", "，登录自己的实例。")}</li>
        <li>{t("Use the setup wizard to verify a platform account and select an app.", "按接入向导验证平台账号并选择应用。")}</li>
        <li>{t("In Settings → Apps, link the store IDs and repositories for the same product to one app. Reuse a connection for other apps on the account. Adjust the schedule in Settings → Collectors.",
          "在「管理 → 应用」下，将同一产品的商店标识与仓库绑定到同一款应用。同一账号下的多款应用可以共用连接。在「管理 → 采集器」调整运行时间。")}</li>
      </ol>
      <p><Link to="?section=apple">App Store Connect</Link> · <Link to="?section=play">Google Play</Link> · <Link to="?section=github">GitHub</Link></p>
    </>,
  },
  {
    id: "new", title: t(`New in ${__APP_VERSION__}`, `${__APP_VERSION__} 新功能`),
    content: <>
      <h2>{t("Cross-app commercial cockpit & subscriber renewal cohorts", "跨应用经营驾驶舱与订阅续费留存矩阵")}</h2>
      <p>{t("All apps, scheduled reports, daily briefs, public profiles/SVG badges and recap cards now unify 30-day USD proceeds, active paid subscribers, trial pools, live WAU/MAU and 14-day GitHub traffic. App Store Revenue adds privacy-preserving M0–M12 subscriber renewal cohort matrices, Offer Code redemptions, and honest per-currency monthly fee reconciliation for both App Store and Google Play.",
        "「全部应用」、周报月报、每日简报、公开主页/动态 SVG 徽章与成绩单全面打通近 30 天双端收益、活跃付费订阅、试用池、实测 WAU/MAU 与 GitHub 流量。收入看板新增匿名订户 M0–M12 续费留存矩阵、优惠码统计，以及 Apple 与 Play 严格按原币种的月度预估与结算抽成对账。")}</p>
      <p><a href={t("./images/overview.png", "./images/overview-zh.png")}>
        <img width="2048" height="1168" loading="lazy" src={t("./images/overview.png", "./images/overview-zh.png")}
          alt={t("See a full-size overview dashboard with sample data", "查看用样例数据展示的总览看板原图")} />
      </a></p>
      <h2>{t("ASO keyword/chart tracking, storefront experiments & launch attribution", "ASO 排名追踪、商店实验与全局营销归因")}</h2>
      <p>{t("Track App Store keyword rankings and Top Free/Paid charts daily with zero credentials, inspect Custom Product Pages (CPP), Product Page Optimization A/B tests (PPO), In-App Events and Pre-Order velocity, and log app-wide launch or campaign events on Overview to quantify honest +3d / +7d lift across downloads, installs, proceeds and GitHub views.",
        "免凭据每日追踪 App Store 关键词与免费/付费榜名次，同屏查看自定义产品页（CPP）、A/B 实验（PPO）、App 内活动与预订转化；支持在总览页直接记录发帖、推广或限免事件，自动计算前后 +3 天 / +7 天的跨平台增量归因。")}</p>
      <h2>{t("Dual-store staged rollout controls, Android Vitals thresholds & OS asset breakdown", "双端灰度放量控制、Vitals 降权红线与跨平台安装包拆解")}</h2>
      <p>{t("Control Google Play staged rollouts (Halt / Resume / Update % / Release 100%) right beside iOS Phased Releases, inspect Xcode diagnostic call stacks on demand in a drawer, diagnose per-country Play listing conversion and Google Bad Behavior Vitals thresholds, and break down GitHub Release downloads by OS (macOS, Windows, Linux, Android APK).",
        "在版本复盘页与 iOS 分阶段放量并排支持 Google Play 灰度放量控制（暂停 / 恢复 / 调比例 / 100% 全量）与按需展开 Xcode 诊断堆栈；新增 Play 分国家商店转化率诊断、7 日买家与 Google 降权红线预警，以及 GitHub Release 按 macOS / Windows / Linux / APK 拆解。")}</p>
      <p><Link to="/demo/portfolio">{t("Open All apps cockpit", "查看全部应用驾驶舱")} →</Link> · <Link to="/demo/acquisition?tab=aso">{t("Explore ASO & experiments", "体验 ASO 与商店实验")} →</Link> · <Link to="/demo/releases">{t("Explore dual-store releases", "体验双端放量复盘")} →</Link></p>
      <h2>{t("Browser-only yearly recaps", "免部署生成年度成绩单")}</h2>
      <p>{t("You can also turn an Apple daily sales report, a Google Play installs overview or a sample into a shareable PNG straight in your browser, with no account or server required.",
        "你也可以直接在浏览器中将 Apple 销售日报、Google Play 安装概览或内置样例生成可分享的 PNG 成绩单，无需注册或部署服务器。")}</p>
      <p><Link to="/demo/import">{t("Create a yearly recap", "生成年度成绩单")} →</Link></p>
      <p><Link to="?section=overview">{t("Overview & releases", "总览与版本复盘")}</Link> · <Link to="?section=import">{t("Supported files", "支持的报表格式")}</Link> · <Link to="?section=recap">{t("Recap options", "成绩单设置")}</Link></p>
    </>,
  },
  {
    id: "docker", title: t("Install with Docker", "Docker 部署"),
    content: <>
      <p>{t("Use Docker with Compose on Linux amd64 or arm64. Create a folder for the installation and save this file as compose.yml.",
        "镜像支持 Linux amd64 和 arm64。安装 Docker 和 Compose 后，新建部署目录，将下面的内容保存为 compose.yml。")}</p>
      <pre><code>{compose}</code></pre>
      <p>{t(`To pull from Docker Hub, use sunxiao0721/appdials:${__APP_VERSION__} in the image field. Run these commands from the installation folder.`,
        `如需从 Docker Hub 拉取，将 image 改为 sunxiao0721/appdials:${__APP_VERSION__}。在部署目录运行以下命令。`)}</p>
      <pre><code>{"docker compose up -d\ndocker compose logs appdials"}</code></pre>
      <h2>{t("First sign-in", "首次登录")}</h2>
      <p>{t("On the Docker host, open ", "在 Docker 主机上打开 ")}<a href="http://localhost:8080">localhost:8080</a>{t(". Find the generated administrator password in the first startup logs or data/.initial_admin_password. Change it in Settings → System.",
        "。从首次启动日志或 data/.initial_admin_password 获取生成的管理员密码，登录后在「管理 → 系统」修改密码。")}</p>
      <h2>{t("Network, time and language", "网络、时间与语言")}</h2>
      <p>{t("The default binding accepts local connections only. To use a NAS on your LAN, set APPDIALS_BIND to its LAN address in a .env file beside compose.yml. Set APPDIALS_PORT to change the host port. Apply edits with docker compose up -d.",
        "默认仅允许本机访问。如需从局域网访问 NAS，在 compose.yml 同目录创建 .env 文件，将 APPDIALS_BIND 设为 NAS 的局域网地址。宿主机端口由 APPDIALS_PORT 控制。修改后运行 docker compose up -d 生效。")}</p>
      <p>{t("TZ controls collection and delivery times. APPDIALS_REPORT_LANG accepts en or zh for scheduled reports and alerts. The language switch changes the interface for this browser.",
        "TZ 决定采集与投递时间。将 APPDIALS_REPORT_LANG 设为 zh 可用中文发送定时报表和提醒，默认 en。界面语言由当前浏览器的语言按钮控制。")}</p>
      <h2>{t("Other hosts", "其他部署环境")}</h2>
      <p>{t("Keep one instance running, expose container port 8080 and mount persistent storage at /app/data. On Render, choose a paid instance with a persistent disk.",
        "保持单实例常驻运行，使用容器端口 8080，并在 /app/data 挂载持久化存储。在 Render 上请选择带持久化磁盘的付费实例。")}</p>
      <a href="https://render.com/deploy?repo=https://github.com/TNT-Likely/AppDials">{t("Deploy to Render", "部署到 Render")} ↗</a>
    </>,
  },
  {
    id: "import", title: t("Import a report", "导入报表"),
    content: <>
      <p><Link to="/demo/import">{t("Open the report importer", "打开报表导入页")}</Link>{t(" to work with your own files or try a sample. You can preview a report and export a recap without saving anything to the site.",
        "，选择自己的文件或试用内置样例。无需保存报表即可预览数据、导出成绩单。")}</p>
      <ol>
        <li>{t("Drop in Apple daily sales reports (TSV or TXT) or Google Play installs overview files (CSV). Keep the original headers. Each batch can contain up to 16 MB after decompression. If the browser cannot open a gzip file, decompress it first.",
          "拖入 Apple 销售日报（TSV 或 TXT）或 Google Play 安装概览（CSV），保留原始表头。每批解压后最多 16 MB。若浏览器无法读取 gzip 文件，请先解压。")}</li>
        <li>{t("Select an app and check its dates. Choose Create recap to use only the files in the current preview.",
          "选择应用，核对日期。此时点击「生成成绩单」只会使用本次预览中的文件。")}</li>
        <li>{t("To include earlier imports, check which days will be added or replaced. Save the selected app, then open its saved report to create a recap with the combined history.",
          "如需合并以往导入的数据，先核对新增和将被替换的日期，点击「保存当前应用」。再从已保存的报表生成包含历史数据的成绩单。")}</li>
      </ol>
      <h2>{t("Where reports are saved", "报表保存在哪里？")}</h2>
      <p>{t("Files stay on your device. Saving keeps app identifiers and daily totals in this browser. The demo site and your own dashboard store separate copies. Keep the originals. Clearing site data removes saved reports and server backups cover only server data.",
        "文件只在本机解析。选择保存后，应用标识与每日汇总会留在当前浏览器中，演示站和自托管看板各自独立。请保留原文件。清除网站数据会删除本地记录，服务器备份仅覆盖服务端数据。")}</p>
      <h2>{t("If an import fails", "导入失败怎么办？")}</h2>
      <p>{t("Check the headers and file format. Spreadsheet software can change separators, dates and numeric IDs. If two files disagree about the same day for one app, keep the corrected file and try again.",
        "检查表头和文件格式。电子表格软件可能改变分隔符、日期和数字 ID。若同一应用同一天的数据冲突，请保留修正后的文件重试。")}</p>
    </>,
  },
  {
    id: "apple", title: "App Store Connect",
    content: <>
      <ol>
        <li>{t("In App Store Connect → Users and Access → Integrations, locate the team’s Issuer ID and Key ID. Save the matching .p8 private key when creating the key. Apple offers one download.",
          "在 App Store Connect「用户和访问 → 集成」查找团队的 Issuer ID 和 Key ID。创建密钥时保存对应的 .p8 私钥，只有一次下载机会。")}</li>
        <li>{t("Find the Vendor Number in Sales and Trends. Enter the digits beside the vendor name. The account’s Team ID is a different identifier.", "在「销售和趋势」查找 Vendor Number，填写供应商名称旁的数字。账号的 Team ID 是另一项标识。")}</li>
        <li>{t("Create an Apple connection with those four items. Verify access, select your app or enter its numeric Apple ID, then run the first collection.", "使用以上四项信息创建 Apple 连接。验证访问权限，选择应用或填写数字 Apple ID，开始首次采集。")}</li>
      </ol>
      <h2>{t("Check report availability", "检查报表是否可用")}</h2>
      <p>{t("Sales reports cover downloads and updates. Analytics supplies impressions, sessions, retention and purchases. Verify access to each feed separately. Reviews have a separate collector.",
        "销售报表提供下载和更新，Analytics 提供展示、会话、留存和购买。逐项检查报表权限。评论由单独的采集器获取。")}</p>
      <p>{t("By default AppDials reads existing Analytics requests. If one is missing, create it in App Store Connect or allow the wizard to create it with an Admin key. The first report can take 24–48 hours.",
        "默认读取已有的 Analytics 请求。若缺少请求，可在 App Store Connect 创建，或允许向导使用管理员密钥创建。首份报表可能需要 24 至 48 小时生成。")}</p>
    </>,
  },
  {
    id: "play", title: "Google Play",
    content: <>
      <ol>
        <li>{t("Create a Google Cloud service account and download its JSON key. Invite the service account email in Play Console → Users and permissions.", "创建 Google Cloud 服务账号并下载 JSON 密钥。在 Play Console「用户和权限」邀请服务账号邮箱。")}</li>
        <li>{t("Grant access to view app information and download bulk reports. Copy the bucket name beginning with pubsite_prod_ from Download reports.", "授予「查看应用信息和下载批量报告」权限。在「下载报告」复制以 pubsite_prod_ 开头的存储桶名称。")}</li>
        <li>{t("In the Google Play connection, upload the JSON key and paste the bucket name. Verify access and bind the exact Android package name.", "创建 Google Play 连接，上传 JSON 密钥，粘贴桶名。验证后绑定准确的 Android 包名。")}</li>
      </ol>
      <h2>{t("Check the first sync", "核对首次同步")}</h2>
      <p>{t("Check installs, active devices and acquisition in the bulk reports. Inspect crashes, ANRs, ratings and reviews in their respective boards. If an API is disabled, enable the service named in the run log for the service account’s Cloud project.",
        "在批量报告中核对安装、活跃设备和获客，在对应看板查看崩溃、ANR、评分和评论。若提示 API 未启用，请在服务账号所属的 Cloud 项目中启用运行日志指明的服务。")}</p>
      <p>{t("A storage 403 can mean the bucket name is wrong or access is still propagating. Verify the name first. New permissions can take up to 24 hours.", "存储桶返回 403 时，先核对桶名，再确认是否刚刚授权。新权限同步最长可能需要 24 小时。")}</p>
    </>,
  },
  {
    id: "github", title: "GitHub",
    content: <>
      <p>{t("A public repository is a simple first connection. Paste its URL in the wizard or add an owner/repo target in Settings → Apps.", "可以从公开仓库开始。将仓库地址粘贴到接入向导，或在「管理 → 应用」添加 owner/repo 形式的目标。")}</p>
      <pre><code>https://github.com/TNT-Likely/AppDials</code></pre>
      <p>{t("Verify the repository, choose an app and start collection. Check stars, forks, open issues and release asset downloads. Add other repositories for the same app under its targets.", "验证仓库，选择应用并开始采集。核对 Star、Fork、未关闭的 Issue 和 Release 附件下载量。同一应用的其他仓库可以继续添加到目标列表。")}</p>
      <h2>{t("Request limits", "请求额度")}</h2>
      <p>{t("Public repositories support anonymous access. If the quota runs out, wait for the reset or add a token with repository read access to the connection. Run the failed collector again and check its timestamp in Run history.", "公开仓库可以匿名访问。额度耗尽后，可等待重置，或在连接中添加可读取仓库的 Token。重新运行失败的采集器，在「运行历史」核对时间。")}</p>
    </>,
  },
  {
    id: "overview", title: t("Overview & releases", "总览与版本复盘"),
    content: <>
      <p>{t("Overview compares the latest 7, 30 or 90 days with the preceding window of the same length. Each metric ends on its latest reported date. Select a metric card, then a bar to inspect the days behind it.",
        "「数据总览」将近 7、30 或 90 天与上一等长周期对比。每项指标截至各自最新的报表日期。选择指标卡，再点柱子查看逐日明细。")}</p>
      <h2>{t("Did the release make a difference?", "发版后有什么变化？")}</h2>
      <ol>
        <li>{t("In Releases, confirm the actual rollout date. Check for estimated dates and overlapping versions.", "在「版本复盘」确认实际放量日期，检查平台估算日期和版本重叠提示。")}</li>
        <li>{t("Choose 1, 3, 7 or 14 days. Mark promotions and listing changes on the timeline. Compare the daily reports at the same stage of rollout.", "选择 1、3、7 或 14 天，在时间轴标注推广和商店页改动，对照同一放量阶段的逐日报表。")}</li>
        <li>{t("Check missing days in Data health. Set checkpoint reminders under Rollout date and reminders to review the figures as more reports arrive.", "在「数据健康」核对缺失日期，在「放量日期与提醒」设置观察点提醒，报表陆续到齐后再复盘。")}</li>
      </ol>
      <Link to="/demo/overview">{t("Explore overview", "体验数据总览")} →</Link>
    </>,
  },
  {
    id: "revenue", title: t("Revenue & acquisition", "收入与获客"),
    content: <>
      <h2>{t("Trace a change in proceeds", "追查收益变动")}</h2>
      <p>{t("App Store → Revenue shows estimated sales and developer proceeds in USD from App Store Purchases. Choose 7, 30 or 90 days or set a custom range. A period comparison appears once both windows have complete coverage.",
        "「App Store → 收入分析」根据 Apple 购买报表展示销售额和开发者收益，均为美元估算值。选择 7、30、90 天或自定义区间。两个周期的报表齐全后会显示环比变化。")}</p>
      <p>{t("Expand a product and check its daily net purchases, full refunds, partial refunds and other negative adjustments. A money adjustment can occur on a day with no new purchases.",
        "展开商品，核对每天的净购买笔数、全额退款、部分退款和其他负调整。即使某天没有新购买，也可能发生金额调整。")}</p>
      <Link to="/demo/revenue">{t("Explore revenue", "体验收入分析")} →</Link>
      <h2>{t("Find the source of new users", "查找新用户来源")}</h2>
      <p>{t("In App Store → Acquisition, start with first-time downloads. Compare territories and sources, then check redownloads and updates separately. On Google Play, follow the acquisition funnel and compare installs with active devices.",
        "在「App Store → 获客」先按地区和来源对比首次下载，再分别查看重新下载和更新。对于 Google Play，查看获客漏斗，对照安装量与活跃设备数。")}</p>
    </>,
  },
  {
    id: "portfolio", title: t("All apps & daily brief", "全部应用与每日简报"),
    content: <>
      <p>{t("With multiple apps, All apps becomes your home page. Open an item in the digest to investigate collector failures, crash spikes, low ratings or late reports. A single app opens directly in Overview.",
        "接入多款应用后，首页会显示「全部应用」。点开摘要中的采集失败、崩溃增加、新差评或报表延迟，查看对应明细。只有一款应用时直接进入数据总览。")}</p>
      <p>{t("Each row starts with that app’s latest reported week. Sort by downloads or installs for a shared week with complete data on one platform. Check the exclusion notes. Ratings and stars use their latest values.",
        "每行默认展示该应用最新一周的报表。按下载或安装排序时，系统会选取同一平台数据齐全的共同周，并说明哪些应用被排除。评分和 Star 使用最新值。")}</p>
      <Link to="/demo/portfolio">{t("View all apps", "查看全部应用")} →</Link>
      <h2>{t("Schedule a brief", "订阅简报")}</h2>
      <p>{t("In Settings → Subscriptions, select Telegram, Bark, Feishu, DingTalk, WeCom or a webhook. Choose the daily delivery time and whether to skip quiet days. Persistent items show how long they’ve been open.",
        "在「管理 → 订阅」选择 Telegram、Bark、飞书、钉钉、企业微信或 Webhook。设置每天的投递时间和无事时是否静默。持续出现的事项会标明已持续多久。")}</p>
    </>,
  },
  {
    id: "inbox", title: t("Review inbox", "评论收件箱"),
    content: <>
      <p>{t("Open Inbox from navigation or a low-rating alert. Search reviews across both stores. Narrow the list by app, version, rating, language, reply status or tag.",
        "从导航或低分提醒进入「收件箱」，跨商店搜索评论。可以按应用、版本、评分、语言、回复状态或标签筛选。")}</p>
      <ol>
        <li>{t("Filter by the version you just released and read the low ratings first. Group similar feedback with a shared tag.", "筛选刚发布的版本，先读低分评论，用相同标签归类类似反馈。")}</li>
        <li>{t("Choose Tomorrow to revisit a review. When a fix ships, record its version in Tags & fix version and mark the review done.", "选择「明天处理」让评论稍后重新出现。修复上线后，在「标签与修复版本」记录版本，标记已处理。")}</li>
        <li>{t("Use reply status to check for a store response. AppDials saves triage actions locally and syncs replies from the store separately.", "通过回复状态检查商店回复。处理状态保存在本地，商店回复独立同步。")}</li>
      </ol>
      <Link to="/demo/inbox">{t("Explore the inbox", "体验评论收件箱")} →</Link>
    </>,
  },
  {
    id: "recap", title: t("Recaps & images", "成绩单与分享图片"),
    content: <>
      <h2>{t("From files on your device", "用本机报表制作")}</h2>
      <ol>
        <li><Link to="/demo/import">{t("Choose a report or sample", "选择报表或样例")}</Link>{t(" and select Create recap. The recap opens on the latest year in the selected report. You can also pick a month or a milestone.",
          "，点击「生成成绩单」。默认展示所选报表中最近一年的数据，也可以切换到月度回顾或里程碑。")}</li>
        <li>{t("Check the dates and days covered. Totals include only reported days. Local recaps show download and install metrics. To include iOS proceeds, use a dashboard connected to App Store Connect.",
          "核对日期范围与覆盖天数。合计仅包含有报表的日期。本地成绩单展示下载、安装等指标。如需展示 iOS 收益，请使用接入 App Store Connect 的看板。")}</li>
        <li>{t("Pick a language and image size. Change the display name for this card or hide the app name and icon. To keep counts private, turn off Exact figures. Check the preview, download the PNG and copy the caption.",
          "选择语言和图片尺寸。可以为本次成绩单修改显示名，或隐藏应用名和图标。若不想公开数量，取消勾选「具体数值」。核对预览后下载 PNG，复制分享文案。")}</li>
      </ol>
      <h2>{t("From a connected dashboard", "用已接入的看板制作")}</h2>
      <p>{t("In Growth recap, you can also highlight a release, open-source project or your entire portfolio. Check Data health for delayed reports before you export. If more reports arrive, generate a fresh image for the same period.",
        "在「增长成绩单」中还可以回顾一次发版、一个开源项目或全部应用。导出前在「数据健康」核对迟报情况，后续报表到齐后可重新生成同一周期的图片。")}</p>
      <Link to="/demo/recap">{t("Explore dashboard templates", "体验看板成绩单模板")} →</Link>
    </>,
  },
  {
    id: "profile", title: t("Public profile & badges", "公开主页与徽章"),
    content: <>
      <p>{t("A public profile gives visitors a place to follow your app. Choose the app and select the metrics you’re comfortable making public. Review the visitor view before publishing.",
        "公开主页方便访客了解应用进展。选择应用和愿意公开的指标，发布前检查访客视图。")}</p>
      <p>{t("In Settings → Subscriptions, set Public URL to your externally reachable address. Select at least one metric. Optionally add a description, a public HTTPS website and recent releases. Downloads, installs and proceeds use a rolling 30-day window. Check coverage dates when reading totals.",
        "在「管理 → 订阅」将公网地址设为外部可访问的地址。至少选择一项指标，可添加简介、公开的 HTTPS 网站和近期版本。下载、安装与收益使用滚动 30 天窗口，查看合计时请核对覆盖日期。")}</p>
      <h2>{t("Share a badge", "分享徽章")}</h2>
      <p>{t("Use the badge link for the selected metric in your README. Check the rendered image and the profile in a signed-out browser. Visitors and image proxies need a reachable address on your server.",
        "在 README 中引用所选指标的徽章链接。用未登录的浏览器检查徽章图片和主页。访客和图片代理都需要能访问你的服务器地址。")}</p>
      <p>{t("Revoke the profile to disable its public link and badges. Copies of an image can persist in external caches.", "撤销公开主页后，访问链接和徽章会一同失效。外部缓存可能仍保留旧图片。")}</p>
      <Link to="/demo/profile">{t("Preview a profile", "预览公开主页")} →</Link>
    </>,
  },
  {
    id: "reports", title: t("Share a report", "分享报表"),
    content: <>
      <p>{t("To send a snapshot to collaborators, go to Reports → Share report. Select a weekly or monthly report for one app. Choose English or Simplified Chinese and preview the sections. Revenue, ratings and referrals start hidden.",
        "向协作者同步进展时，打开「报表 → 分享报表」。选择一款应用的周报或月报，设置英文或简体中文，预览各区块。收入、评分和引荐来源默认隐藏。")}</p>
      <h2>{t("Control access", "控制访问范围")}</h2>
      <p>{t("Anyone with the link can read the snapshot. Choose a lifetime of 1, 7, 30 or 90 days. Scheduled weekly links last 7 days and monthly links last 30 days. Revoke a link early in Active links.",
        "持有链接的人都能阅读快照。新链接有效期可选 1、7、30 或 90 天。定时周报链接有效期为 7 天，月报为 30 天。可在「有效链接」提前撤销。")}</p>
      <p>{t("When moving from a version before 0.8.0, check older links in Active links. Their default transition period is 30 days with reduced detail. Adjust the window or disable older links together.",
        "从 0.8.0 之前的版本升级时，在「有效链接」检查旧链接。默认过渡期为 30 天，展示精简内容。可以调整过渡期或统一停用旧链接。")}</p>
    </>,
  },
  {
    id: "health", title: t("Repair & export data", "数据修复与导出"),
    content: <>
      <h2>{t("Recover Apple sales reports", "补齐 Apple 销售报表")}</h2>
      <p>{t("Open Data health → Repair history. Choose an account and month, then select up to 31 missing days. AppDials reads local originals first and requests eligible missing reports from Apple. The repair can update other apps on that account. Check Settings → Run history for results.",
        "打开「数据健康 → 历史补采」，选择账号和月份，一次最多选择 31 个缺报日期。优先读取本地原件，再向 Apple 请求仍可获取的缺失报表。补采可能更新同一账号下的其他应用。在「管理 → 运行历史」查看结果。")}</p>
      <h2>{t("Reprocess saved Analytics reports", "重算已保存的 Analytics 报表")}</h2>
      <p>{t("After an upgrade, replay downloaded originals in Data health to recover product and acquisition details. From the command line, substitute your app key below.", "升级后，可在「数据健康」重算已下载原件，补齐商品与获客明细。也可以在下方命令中替换应用标识后执行。")}</p>
      <pre><code>docker compose exec appdials python cli.py replay-apple --app your-app-key</code></pre>
      <h2>{t("Export rows", "导出明细")}</h2>
      <p>{t("In Data health → Export data, choose an app, date range and daily metrics or App Store product rows. Missing values are blank in CSV and null in JSON. For a move to another server, use a full backup.",
        "在「数据健康 → 导出数据」选择应用、日期范围和每日指标或 App Store 商品明细。缺失值在 CSV 中留空，在 JSON 中为 null。整机迁移请使用完整备份。")}</p>
    </>,
  },
  {
    id: "backup", title: t("Backups & upgrades", "备份与升级"),
    content: <>
      <p>{t("Compose maps ./data to /app/data. It holds SQLite, original reports and the generated master key used to protect saved credentials. In Settings → System, export a backup or schedule verified backups to a mounted directory or an rclone remote.",
        "Compose 将 ./data 挂载到 /app/data，其中包含 SQLite 数据库、原始报表和用于保护凭据的主密钥。在「管理 → 系统」导出备份，或定时将校验过的备份写入挂载目录或 rclone 远端。")}</p>
      <h2>{t("Create and verify a snapshot", "创建并校验快照")}</h2>
      <pre><code>{"docker compose exec appdials python cli.py export --out /app/data/backup.tar.gz\ndocker compose exec appdials python cli.py verify-archive /app/data/backup.tar.gz"}</code></pre>
      <p>{t("Copy the verified archive off the host. Store data/.master_key separately because standard exports exclude it. If you set APPDIALS_SECRET_KEY, preserve its original value instead. Save the running Compose file and image tag.",
        "把校验后的归档复制到主机之外。标准导出会排除 data/.master_key，请单独保管。若设置了 APPDIALS_SECRET_KEY，请保留原值。同时保存当前 Compose 文件和镜像标签。")}</p>
      <h2>{t("Upgrade", "升级")}</h2>
      <p>{t("After verifying the backup, update the image tag in compose.yml. Keep the same volume and key. Check the startup logs, then verify a recent report and the next collection.",
        "校验备份后，更新 compose.yml 中的镜像标签，沿用原数据卷和密钥。查看启动日志，再核对近期报表及下一次采集。")}</p>
      <pre><code>{"docker compose pull\ndocker compose up -d\ndocker compose logs appdials"}</code></pre>
      <h2>{t("Restore or roll back", "恢复与回滚")}</h2>
      <p>{t("Stop the running service. For a rollback use the previous Compose file and pre-upgrade backup. In a fresh installation directory, create an empty data folder. Place backup.tar.gz and the original .master_key inside it, or provide the original secret through .env. Run the import before the first startup.",
        "先停止运行中的服务。回滚时使用上一版 Compose 文件和升级前备份。在新部署目录中创建空的 data 目录，放入 backup.tar.gz 和原 .master_key，使用环境密钥时在 .env 中提供原值。首次启动前先执行恢复。")}</p>
      <pre><code>{"docker compose run --rm appdials python cli.py import-archive /app/data/backup.tar.gz\ndocker compose up -d"}</code></pre>
    </>,
  },
  {
    id: "troubleshooting", title: t("Troubleshooting", "故障排查"),
    content: <>
      <h2>{t("The dashboard won’t open", "看板无法打开")}</h2>
      <p>{t("Check container status and startup logs. Confirm the host address and port. The default 127.0.0.1 is reachable on the Docker host. Check that the mounted data directory is writable.",
        "检查容器状态和启动日志，确认宿主机地址和端口。默认 127.0.0.1 仅允许 Docker 主机本地访问。核对挂载的数据目录是否可写。")}</p>
      <pre><code>{"docker compose ps\ndocker compose logs --tail 100 appdials\ndocker compose exec appdials python cli.py doctor"}</code></pre>
      <h2>{t("I lost the admin password", "忘记管理员密码")}</h2>
      <p>{t("Run the reset command on the Docker host. Use the generated password to sign in, then change it in Settings → System.", "在 Docker 主机运行重置命令，用生成的密码登录，再到「管理 → 系统」修改。")}</p>
      <pre><code>docker compose exec appdials python cli.py reset-password</code></pre>
      <h2>{t("A metric is missing or late", "指标缺失或延迟")}</h2>
      <p>{t("Start in Data health, then open the matching run in Settings → Run history. Check the target ID, collector schedule and last successful date. A pending report may still be in preparation. Retry the affected collector after correcting an access error.",
        "先检查「数据健康」，再到「管理 → 运行历史」打开对应记录。核对目标标识、采集时间和最近成功日期。待生成的报表可能仍在准备中。修正权限错误后，重新运行对应采集器。")}</p>
      <p><Link to="?section=apple">{t("Apple request and vendor checks", "Apple 请求与供应商编号")}</Link> · <Link to="?section=play">{t("Play bucket permissions", "Play 存储桶权限")}</Link> · <Link to="?section=github">{t("GitHub quota", "GitHub 额度")}</Link></p>
      <h2>{t("Connections fail after a move", "迁移后连接失效")}</h2>
      <p>{t("Check that the original master key or APPDIALS_SECRET_KEY was restored alongside the right database. Restart with the original key and verify the connection. If the key is lost, enter the provider credentials again.",
        "检查原主密钥或 APPDIALS_SECRET_KEY 是否与恢复的数据库匹配。使用原密钥重启并验证连接。若密钥已丢失，需要重新填写平台凭据。")}</p>
    </>,
  },
];
