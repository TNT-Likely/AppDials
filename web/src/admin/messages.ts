import { displayText, isEnglish } from "../i18n";

// These are server-generated status messages. Leave external errors, trace logs and
// user-entered names intact, including the variable parts of a diagnostic.
const messages: Record<string, string> = {
  "数据库": "Database",
  "SQLite 可读写": "SQLite is ready",
  "检查 data/ 卷是否挂载、磁盘是否可写": "Check that the data volume is mounted and writable.",
  "磁盘空间": "Disk space",
  "原始件只增不减，考虑扩容或迁移 data/ 卷": "Raw reports accumulate over time. Expand or move the data volume.",
  "凭据主密钥": "Master key",
  "已就位": "Available",
  "缺失": "Missing",
  "重启一次服务自动生成；若是恢复的备份，把原机的 data/.master_key 拷过来，否则已存凭据解不开":
    "Restart to generate a key for a new installation. For a restore, copy data/.master_key from the original machine to unlock saved credentials.",
  "调度器": "Scheduler",
  "未在运行": "Stopped",
  "CLI 场景正常（cron 驱动）；服务场景检查启动日志": "Expected for CLI jobs. If running the server, check its startup logs.",
  "连接": "Connections",
  "还没有配置任何平台连接": "No platform connections yet",
  "打开管理界面 → 连接 → 新建": "Add an account under Connections.",
  "测试通过": "Test passed",
  "在管理界面打开该连接查看完整错误与修复指引": "Open the connection for the full error and suggested fixes.",
  "尚未测试过": "Untested",
  "在管理界面点一次「测试连接」": "Select Test connection under Connections.",
  "尚未执行": "No runs yet",
  "去采集器页立即运行": "Select Run now under Collectors.",
  "失败": "Failed",
  "看板仍为上次快照": "The dashboard is showing the previous snapshot.",
  "查看服务日志，修复后运行 cli.py rebuild": "Check the server logs. After fixing the error, run python3 cli.py rebuild.",
  "数据延迟": "Data delay",
  "查看对应应用的数据健康和执行记录": "Check Data health and Run history for the affected app.",
  "备份": "Backup",
  "尚无备份记录": "No backups yet",
  "App 不存在": "App not found.",
  "连接不存在": "Connection not found.",
  "该连接下已有同名 target": "This connection already has a target with that ID.",
  "target 不存在": "Target not found.",
  "连接、应用或目标已停用": "The connection, app or target is disabled.",
  "该数据源不支持测试": "This provider does not support connection tests.",
  "采集器配置不存在": "Collector configuration not found.",
  "当前应用没有已启用的数据采集器。": "No data collectors are enabled for this app.",
  "cron 必须是 5 段（分 时 日 月 周）": "Use five cron fields (minute, hour, day of month, month, day of week).",
  "cadence 必须是 weekly 或 monthly": "Choose a weekly or monthly schedule.",
  "同渠道同 App 的这个周期已订阅": "This channel already receives that report for this app.",
  "渠道不存在": "Channel not found.",
  "渠道已停用": "Channel disabled.",
  "渠道或 App 不存在 / 已停用": "Channel or app is missing or disabled.",
  "通知失败，请检查推送渠道，下次检查会重试": "Delivery failed. Check the notification channel. AppDials will retry during the next check.",
  "订阅不存在": "Subscription not found.",
  "已发送，请到渠道里确认收到": "Test sent. Check the channel for the message.",
  "已开始发送，结果稍后刷新可见": "Sending report. Delivery status will update shortly.",
  "公网地址必须以 http:// 或 https:// 开头": "The public URL must start with http:// or https://.",
  "请选择已启用的通知渠道": "Choose an enabled notification channel.",
  "请先选择通知渠道": "Choose a notification channel first.",
  "请选择单独的备份目录": "Choose a dedicated backup directory.",
  "备份目录应放在数据卷外": "Choose a backup directory outside the data volume.",
  "请使用已配置的 rclone 目录或挂载卷的绝对路径": "Use an rclone remote or an absolute path on a mounted volume.",
  "备份目录不存在，请检查挂载": "Backup directory not found. Check the volume mount.",
  "备份副本校验失败": "Backup verification failed.",
  "远端副本回读校验失败": "The remote copy failed verification.",
  "轮转清单异常": "Invalid backup inventory.",
  "备份正在进行": "A backup is in progress.",
  "请先保存备份目录": "Save the backup destination first.",
  "数据库已存在。确认覆盖请勾选「覆盖当前数据」或在命令行加 --force":
    "A database already exists. Select Overwrite current data to replace it or pass --force on the command line.",
  "备份包含未知路径": "Unexpected archive path.",
  "备份包含重复或异常文件": "The archive contains duplicate or invalid files.",
  "导出归档失败": "Archive export failed",
  "上传及回读校验失败": "Upload and verification failed",
  "清理旧备份失败": "Could not remove old backups",
  "文件清单不完整": "Incomplete file manifest.",
  "主密钥格式异常": "Invalid master key format.",
  "数据库完整性检查失败": "Database integrity check failed.",
  "缺少 AppDials 数据表": "Required AppDials tables are missing.",
  "连接成功，批量报告桶可读": "Connected. The bulk report bucket is readable.",
  "连接成功，批量报告桶可读（桶暂时是空的）": "Connected. The bulk report bucket is empty.",
  "token 获取成功（未填桶名，批量报告不可用）": "Token received. Add a bucket name to access bulk reports.",
  "权限不足，检查 Play Console 里 service account 的账号权限": "Check service account permissions in Play Console.",
  "403 权限不足": "Access denied (403).",
  "JWT 无效：检查 Issuer ID / Key ID / .p8 是否来自同一把密钥": "Invalid JWT. Check that the issuer ID, key ID and .p8 file belong together.",
  "GitHub API 配额用尽——匿名 60 次/小时，配 token 提到 5000 次/小时": "GitHub rate limit reached. A token increases the usual limit from 60 to 5,000 requests per hour.",
  "仓库不存在或无权访问：检查 owner/repo 拼写；私有仓库需要 token": "Check the repository name (owner/repo) and access token. Private repositories require a token.",
};

const metrics: Record<string, string> = {
  "iOS 下载": "iOS downloads",
  "Play 安装": "Play installs",
  "Play 崩溃": "Play crashes",
};

const patterns: [RegExp, string][] = [
  [/^data\/ 所在盘剩余 (.+ GB)$/, "$1 free on the data volume"],
  [/^(\d+) 个定时任务在排$/, "Scheduled jobs · $1"],
  [/^连接 · (.+)$/, "Connection · $1"],
  [/^采集 · (.+)$/, "Collection · $1"],
  [/^重建 · (.+)$/, "Rebuild · $1"],
  [/^测试通过（(.+)）$/, "Test passed · $1"],
  [/^(.+) · 抓取 (\d+)$/, "$1 · Fetched $2"],
  [/^查看执行记录 #(\d+) 的日志$/, "See the logs for run #$1."],
  [/^(.+) 已回读校验$/, "$1 verified"],
  [/^(.+) 连续失败$/, "$1 failed repeatedly"],
  [/^(.+) 看板重建失败$/, "$1 dashboard rebuild failed"],
  [/^(.+) · (ios|play) 新增 (\d+) 星评论 · (.+)$/, "$1 · $2 · New $3-star review · $4"],
  [/^App key「(.+)」已存在$/, "App key “$1” already exists."],
  [/^(.+) 已存在$/, "$1 already exists."],
  [/^未知数据源 (.+)$/, "Unknown provider $1"],
  [/^未知渠道类型 (.+)$/, "Unknown channel type $1"],
  [/^未知采集器 (.+)$/, "Unknown collector $1"],
  [/^缺少配置字段 (.+)$/, "Missing configuration field $1"],
  [/^上一轮（run #(\d+)）还在执行，本次跳过$/, "Skipped because run #$1 is still in progress."],
  [/^连接成功，账号下 (\d+) 个 App$/, "Connected. Apps found · $1"],
  [/^连接成功 · 已认证 · 剩余配额 (.+)$/, "Connected · Authenticated · $1 requests left"],
  [/^连接成功 · 匿名（.+） · 剩余配额 (.+)$/, "Connected · Public data only · $1 requests left"],
  [/^文件校验失败：(.+)$/, "File verification failed for $1"],
  [/^rclone 退出码 (-?\d+)，检查远端和挂载的配置$/, "rclone exited with code $1. Check the remote and mount settings."],
  [/^service account 换取 token 失败：(.+)$/, "Could not get a service account token. $1"],
  [/^缺少凭据 ([A-Z_]+).*$/, "Add $1 under Connections."],
  [/^GCP 项目还没启用.+$/, "Enable this API in your Google Cloud project."],
  [/^GCS 桶权限还没生效.+$/, "Check the bucket name and grant access to bulk reports in Play Console. Allow up to 24 hours for permissions to sync."],
  [/^密钥角色不够——.+$/, "Create a new team key with the Admin role for Sales and Trends and Analytics. Download the .p8 file and update this connection."],
  [/^Vendor Number 大概率填错了.+$/, "Check the vendor number under Sales and Trends. The account menu shows the team ID."],
  [/^本机 SSL 信任库不完整.+$/, "Check your local CA certificates, including /etc/ssl/cert.pem or the Homebrew CA bundle."],
  [/^渠道返回错误：(.+)$/, "Channel error · $1"],
  [/^Telegram 返回错误：(.+)$/, "Telegram error · $1"],
];

export function adminMessage(message: string): string {
  if (!isEnglish || !message || !/[\u3400-\u9fff]/.test(message)) return message;
  if (Object.hasOwn(messages, message)) return messages[message];
  if (message.startsWith("备份校验失败：")) {
    return `Backup verification failed. ${adminMessage(message.slice("备份校验失败：".length))}`;
  }
  const backup = message.match(/^(导出归档失败|上传及回读校验失败|清理旧备份失败) · (.+)$/);
  if (backup) return `${messages[backup[1]]} · ${adminMessage(backup[2])}`;
  const late = message.match(/^(.+) · (.+) 滞后 (\d+) 天（预期 (\d+) 天）$/);
  if (late) return `${late[1]} · ${displayText(late[2])} · Delay ${late[3]} days (expected ${late[4]})`;
  const change = message.match(/^(.+) · (iOS 下载|Play 安装|Play 崩溃) (.+)（7 天对比，截至 (.+)）$/);
  if (change) return `${change[1]} · ${metrics[change[2]]} ${change[3]} (7 days ending ${change[4]})`;
  for (const [pattern, replacement] of patterns) {
    if (pattern.test(message)) return message.replace(pattern, replacement);
  }
  return displayText(message);
}
