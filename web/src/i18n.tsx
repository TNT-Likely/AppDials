export const isEnglish = localStorage.getItem("appdials-language") !== "zh";
export const locale = isEnglish ? "en-US" : "zh-CN";
document.documentElement.lang = locale;

export function t(en: string, zh: string) {
  return isEnglish ? en : zh;
}

export function LanguageSwitch() {
  const label = t("切换为简体中文", "Switch to English");
  return (
    <button className="language-switch" title={label} aria-label={label} lang={isEnglish ? "zh-CN" : "en"}
      onClick={() => {
        localStorage.setItem("appdials-language", isEnglish ? "zh" : "en");
        window.location.reload();
      }}>
      {t("中文", "EN")}
    </button>
  );
}

export function SourceLink() {
  return (
    <a className="source-link" href="https://github.com/TNT-Likely/AppDials" rel="noreferrer" target="_blank">
      {t("Source code", "源代码")}
    </a>
  );
}

// Stable labels in stored snapshots are also used as lookup keys. Translate only for display.
const terms: Record<string, string> = {
  "每日下载（销售报告）": "Daily downloads",
  "苹果销售报告": "Apple sales reports",
  "会话 / DAU": "Sessions / DAU",
  "安装与删除": "Installs and deletions",
  "展示与产品页浏览": "Impressions and page views",
  "分享数据同意率": "Analytics opt-in rate",
  "Analytics 报告": "App Analytics",
  "装机 / 活跃设备": "Installs / active devices",
  "GCS 批量报告": "GCS bulk reports",
  "获客漏斗": "Acquisition funnel",
  "评论同步": "Reviews",
  "崩溃": "Crashes",
  "仓库快照": "Repository snapshot",
  "苹果 Analytics": "App Analytics",
  "苹果评论": "App Store reviews",
  "Play 商店页": "Play listing",
  "Play 评论": "Play reviews",
  "Play 崩溃（vitals API）": "Play crashes (Vitals API)",
  "Play 批量报告": "Play bulk reports",
  "公开页面已抓取": "Public listing retrieved",
  "另有来源": "Covered elsewhere",
  "暂无评论": "No reviews yet",
  "需配置": "Setup required",
  "待生成": "Pending",
  "App Store 搜索": "Search",
  "App Store 浏览": "Browse",
  "App 引荐来源": "App referral",
  "网页引荐来源": "Web referral",
  "其他": "Other",
  "未知": "Unknown",
  "缺数据": "Missing",
  "无数据": "No data",
  "不适用": "N/A",
  "展示次数": "Impressions",
  "产品页浏览": "Product page views",
  "首次下载": "First downloads",
  "转化率": "Conversion",
  "第 1 天留存": "Day 1 retention",
  "第 7 天留存": "Day 7 retention",
  "崩溃率": "Crash rate",
  "近 30 天下载": "Downloads · 30d",
  "累计首次下载": "All-time first downloads",
  "销售报告口径": "Sales reports",
  "待 API 打通": "Waiting for API access",
  "近 30 天更新次数": "Updates · 30d",
  "存量用户换版速度": "Updates by existing users",
  "近 90 天展示次数": "Impressions · 90d",
  "近 90 天产品页浏览": "Page views · 90d",
  "近 7 天会话": "Sessions · 7d",
  "近 7 天卸载": "Deletions · 7d",
  "App Store 曝光 · Analytics 实测": "App Store impressions · Analytics",
  "App Store 曝光 · 人工基线": "App Store impressions · manual baseline",
  "首次下载÷展示 · 近 90 天实测": "First downloads / impressions · 90d",
  "苹果日均口径 · 人工基线": "Apple daily average · manual baseline",
  "评分": "Rating",
  "安装量": "Installs",
  "活跃设备": "Active devices",
  "近 30 天安装": "Installs · 30d",
  "月活跃用户": "Monthly active users",
  "当前安装用户": "Installed audience",
  "Release 下载": "Release downloads",
  "近 90 天收入": "Proceeds · 90d",
  "Play 商店页只公开档位": "Public install range",
  "Play 批量报告 · 全量实测": "Play bulk reports · all devices",
  "Play 商店渠道，不含直装": "Play Store installs only",
  "APK / 直装渠道累计": "Total direct downloads",
  "累计下载 / 安装": "Lifetime downloads / installs",
  "近 30 天下载 / 安装": "Downloads / installs · 30d",
  "活跃设备（全量）": "Active devices (all)",
  "仅 opt-in 抽样，无全量值": "Opt-in only",
  "曝光 / 转化漏斗": "Acquisition funnel",
  "站外直装": "Direct installs",
  "展示 → 页面浏览 → 下载（3 段）": "Impressions → views → downloads",
  "Play 只公开安装量档位；精确值需要 GCS 批量报告": "Play publishes ranges. Use GCS bulk reports for exact counts.",
  "两边都是各自商店口径；安卓不含 GitHub 直装": "Store data only. Android excludes GitHub downloads.",
  "Play 直接给全量活跃设备数，这项反而比 iOS 准": "Play counts all active devices.",
  "两边都是全地区口径": "All territories",
  "iOS 只有 opt-in 抽样需推算；Play 是全量口径，且含 GitHub 直装的设备": "iOS reports an opt-in sample. Play also counts sideloaded apps.",
  "安卓用户可绕过商店直接装 APK，这部分不计入 Play 数据": "APK downloads are separate from store installs.",
  "密码不正确": "Incorrect password.",
  "尝试过于频繁，5 分钟后再试": "Too many attempts. Try again in five minutes.",
  "当前密码不正确": "Current password is incorrect.",
  "未登录或会话已过期": "Your session expired. Sign in again.",
  "需要 App Store Connect API 密钥": "Add an App Store Connect API key.",
  "需要「管理员」角色密钥 + 正确的 Vendor Number": "Add an Admin key and the correct vendor number.",
  "报告请求已创建，苹果生成需 1~2 天，之后自动下载": "Apple is preparing the report. Downloads usually start in one or two days.",
  "运行一次 Analytics 采集器以创建报告请求": "Run the Analytics collector to request reports.",
  "抓取失败，检查网络": "Fetch failed. Check the network connection.",
  "评论归档已检查，暂未收到评论": "Review archive checked. No reviews yet.",
  "配置 Play 的 GCS 报告桶并运行评论采集器": "Set the Play reports bucket and run the review collector.",
  "需要配置 GitHub 连接或本机 gh CLI": "Configure GitHub access.",
};

const patterns: [RegExp, string][] = [
  [/^销售报告 · 覆盖 (\d+)\/30 天$/, "Sales reports · $1/30 days"],
  [/^(.+) 天实测 · 场均 (.+) 秒$/, "$1 days · $2s per session"],
  [/^同期安装 (.+) · 净增 (.+)$/, "$1 installs · $2 net"],
  [/^人工基线 · (.*)$/, "Manual baseline · $1"],
  [/^自 (.+) 起 · 已覆盖 (.+) 天$/, "Since $1 · $2 days"],
  [/^(.+) 个评分$/, "$1 ratings"],
  [/^(.+) 天已入库$/, "$1 days stored"],
  [/^(.+) 条已入库$/, "$1 reviews stored"],
  [/^(.+) 种报告已下载$/, "$1 report types downloaded"],
  [/^(.+) 个仓库$/, "$1 repositories"],
  [/^(.+) 个文件 · (.+) 个报告维度$/, "$1 files · $2 dimensions"],
  [/^崩溃数已由批量报告覆盖（(.+) 次）$/, "$1 crashes covered by bulk reports"],
  [/^需在 GCP 启用 Play Developer Reporting API.+$/, "Enable the Play Developer Reporting API in Google Cloud."],
  [/^桶名已配.+$/, "Waiting for Google Cloud Storage access. Permission changes can take up to 24 hours."],
  [/^需在连接里填 GCS 桶名.+$/, "Add the Cloud Storage bucket name to the connection."],
  [/^API 已接通但返回空。.+$/, "The API returned no rows. Check bulk reports under Stability."],
  [/^APK \/ 直装累计 · 约为 iOS 下载的 (.+) 倍$/, "Direct downloads · $1× iOS downloads"],
  [/^(.+) 次 GitHub Release 下载$/, "$1 GitHub release downloads"],
  [/^(.+) ★（(.+) 个）$/, "$1 ★ ($2 ratings)"],
  [/^(.+)（全量）$/, "$1 (all devices)"],
  [/^页面访问 (.+) → 转化 (.+)（(.+)）$/, "$1 visits → $2 acquisitions ($3)"],
  [/^近 30 天。iOS 多一段.+$/, "iOS starts at impressions. Play starts at listing visits. The conversion denominators differ."],
  [/^两侧来源完全不同.+$/, "iOS uses a manual baseline. Play uses bulk reports and active devices for the peak rate."],
  [/^近 90 天 (.+) 次 · 峰值率 (.+)$/, "$1 in 90d · $2 peak rate"],
  [/^(.+)（(.+) 手抄）$/, "$1 (manual, $2)"],
  [/^Play Console 全量口径 · 人工基线 (.*)$/, "Play Console · manual baseline $1"],
  [/^仅经 Play 安装且仍在 · 人工基线 (.*)$/, "Current Play installs · manual baseline $1"],
  [/^打赏 (.+) 笔 · 累计 (.+) 笔 (.+)（Purchases 报告实测）$/, "$1 purchases · $2 lifetime ($3)"],
  [/^(\d+) 笔购买 · 已完成 (\d+)\/90 天 · (\d{4}-\d{2}-\d{2})$/, "$1 purchases · $2/90 days finalized · $3"],
  [/^内购 (.+) 笔 · 人工基线$/, "$1 purchases · manual baseline"],
];

export function displayText(value: string): string {
  if (!isEnglish || !value || !/[\u3400-\u9fff]/.test(value)) return value;
  if (Object.hasOwn(terms, value)) return terms[value];
  for (const [pattern, replacement] of patterns) {
    if (pattern.test(value)) return value.replace(pattern, replacement);
  }
  return value;
}
