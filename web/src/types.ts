/** data.json 的结构。由 build_dashboard.py 生成，两边改动要同步。 */

export interface Kpi {
  label: string;
  value: number | string | null;
  unit?: string;
  delta?: number | null;
  note?: string;
  source?: "api" | "pending";
  /** 数据来自哪个平台，看板上会标出来——大多数指标其实只有 iOS */
  platform?: string;
  /** 主指标：更大字号，并渲染 sparkline */
  primary?: boolean;
  /** 迷你趋势线的数据点 */
  spark?: number[];
}

/**
 * 数据源四态。回答的是「这条我要不要动手」：
 *   ok      本通道有数据
 *   covered 本通道是空的，但它要提供的指标另有来源、已经拿到了——不是缺口
 *   waiting 已连通，等对方产出
 *   off     还没配好，需要人工补配置
 */
export interface SourceState {
  state: "ok" | "covered" | "waiting" | "off";
  detail: string;
  /** 徽章上跟在名字后的短提示，如「近 7 天无新评论」 */
  hint?: string;
}

export interface DailyPoint {
  date: string;
  value: number;
  updates: number;
  redownloads?: number | null;
  unknown_units?: number | null;
  unknown_by_type?: Record<string, number> | null;
}

export interface PurchaseAmounts {
  purchases: number;
  sales_usd: number | null;
  proceeds_usd: number | null;
  refunds: number | null;
  adjustment_sales_usd: number | null;
  adjustment_proceeds_usd: number | null;
  partial_refund_usd: number | null;
}

export interface ProductDay extends PurchaseAmounts {
  date: string;
  product_id: string;
  name: string;
}

export type DownloadKind = "first" | "redownloads" | "updates" | "other";

export type AcquisitionDay = { date: string } & Partial<Record<DownloadKind, {
  regions: Record<string, number>;
  sources?: Record<string, number>;
}>>;

export interface MonthlyPoint {
  month: string;
  value: number | null;
  /** true 表示这个点是从后台图表目视估读的，不是报告里的精确值 */
  estimated: boolean;
  source: string;
}

export interface NamedValue {
  name: string;
  value: number;
}

export interface FunnelStage {
  stage: string;
  value: number;
}

export interface RetentionPoint {
  day: number;
  value: number;
  cohorts?: number;
  devices?: number;
}

export interface PendingReview {
  id?: string;
  rating: number | null;
  title: string | null;
  body: string | null;
  created: string | null;
  territory: string | null;
}

export interface DirectInstallPoint {
  tag: string;
  date: string;
  downloads: number | null;
  /** 这一版在线多久（到下一版发布），下载量必须按此校正才可比 */
  days_live: number;
  /** 在线 ≥7 天且已被下一版取代 —— 只有这些点彼此可比 */
  mature: boolean;
}

export interface AndroidReach {
  github_direct_series: DirectInstallPoint[];
  github_apk_median: number | null;
  github_feature_releases: { tag: string; date: string; downloads: number }[];
  play_installs_bucket: string | null;
  /** 批量报告到位后是全量真值，不需要推算 */
  play_active_devices: number | null;
}

export interface Bucket {
  key: string;
  value: number;
  days: number;
  span: number;
  complete: boolean;
  delta_pct: number | null;
}

export interface SessionPoint {
  date: string;
  sessions: number;
  duration: number;
  /** 各维度分组里的最大去重设备数——去重指标不可跨维度相加，这是下界 */
  max_unique: number;
}

export interface InstallDeletePoint {
  date: string;
  install: number;
  delete: number;
  reinstall: number;
}

export interface DiscoveryPoint {
  date: string;
  impressions: number;
  page_views: number;
}

/** 每天按下载类型拆分。除 date 外的键由苹果给出（First-time download / Auto-update / …） */
export interface DownloadTypeDay {
  date: string;
  [downloadType: string]: string | number | undefined;
}

export interface CohortDay {
  date: string;
  /** 同一设备经不同来源打开会出现在多行，求和是上界 */
  devices_sum: number;
  /** 分组最大值，是下界 */
  devices_max: number;
  sessions: number;
}

export interface PlayInstallPoint {
  date: string;
  installs: number;
  uninstalls: number;
  upgrades: number;
  /** Play 给的全量活跃设备数，非抽样 */
  active_devices: number;
}

interface PlayFunnel {
  visitors: number;
  acquisitions: number;
  /** 转化率 = 转化 / 访问；访问为 0 时为 null，不写成 0 免得被当成「转化率 0%」 */
  conversion_pct: number | null;
}

export interface PlayTrafficPoint extends PlayFunnel {
  date: string;
}

export interface PlayTrafficSource extends PlayFunnel {
  name: string;
}

export interface Cohort {
  /** "unknown" = 下载日期超出苹果 35 天回溯窗口的老用户 */
  download_date: string;
  days: CohortDay[];
}

export interface AgingDay {
  date: string;
  [bucket: string]: string | number | undefined;
}

export interface RatingsGlobal {
  total_count: number | null;
  weighted_avg: number | null;
  stores_rated: number;
  stores_checked: number;
  top: { code: string; avg: number; count: number }[];
}


export interface SessionPeriodPoint {
  period_start: string;
  unique_devices: number;
  sessions: number;
}

export interface SessionsPeriod {
  weekly: SessionPeriodPoint[];
  monthly: SessionPeriodPoint[];
  updated_at: string | null;
}

export interface Engagement {
  dau_optin: number | null;
  /** api = Analytics 实测（安装账龄日合计） */
  dau_source?: "api" | null;
  wau_optin?: number | null;
  wau_period?: string | null;
  wau_series?: SessionPeriodPoint[];
  mau_optin: number | null;
  mau_period?: string | null;
  /** 官方分享数据同意率（App Opt In 报告近 90 天实算），% */
  optin_rate_pct?: number | null;
  stickiness_pct: number | null;
  stickiness_month?: string | null;
  mau_series: SessionPeriodPoint[];
  by_territory: NamedValue[];
  retention_d1?: number | null;
  retention_d7?: number | null;
  retention_d14?: number | null;
  retention_cohorts?: number;
  sessions_daily?: SessionPoint[];
  real_mau_estimate?: null;
  source: string | null;
  note: string;
}

export interface PhasedReleaseInfo {
  id: string;
  state: "INACTIVE" | "ACTIVE" | "PAUSED" | "COMPLETE" | string;
  start_date: string | null;
  current_day: number | null;
  pause_duration: number | null;
}

export interface CrashDay {
  date: string;
  crashes: number;
}

export interface InstallPerfPoint {
  date: string;
  success: number;
  failure: number;
}

export interface WebPreviewDay {
  date: string;
  page_views: number;
  taps: number;
}

export interface WebPreviewDims {
  device: NamedValue[];
  browser: NamedValue[];
}

export interface AppleSubscriptions {
  permission_denied: boolean;
  daily: {
    date: string;
    active_paid: number;
    free_trial: number;
    grace_period: number;
    billing_retry: number;
  }[];
  events: {
    date: string;
    subscribe: number;
    trial_start: number;
    trial_convert: number;
    renew: number;
    cancel: number;
    refund: number;
  }[];
  products: { name: string; active_paid: number; free_trial: number }[];
  updated_at: string | null;
}

export interface AppleFinance {
  permission_denied: boolean;
  months: { month: string; currency: string; units: number; proceeds: number;
    period_start?: string | null; period_end?: string | null }[];
  updated_at: string | null;
}

export interface AppleDiagnosticMetric {
  category: string;
  platform?: string;
  metric: string;
  version?: string;
  value: number | null;
  unit?: string;
  percentile?: string;
  device?: string;
}

export interface AppleDiagnosticSignature {
  id?: string;
  version?: string;
  type?: string;
  signature: string;
  weight: number | null;
  insight?: unknown;
}

export interface AppleDiagnostics {
  permission_denied: boolean;
  metrics: AppleDiagnosticMetric[];
  signatures: AppleDiagnosticSignature[];
  updated_at: string | null;
}

export interface PlayVitalsDay {
  date: string;
  crash_rate_pct: number | null;
  anr_rate_pct: number | null;
  slow_start_pct: number | null;
  slow_rendering_pct: number | null;
  excessive_wakeup_pct?: number | null;
  stuck_wakelock_pct?: number | null;
  lmk_rate_pct?: number | null;
  distinct_users: number | null;
  user_perceived_crash_rate_pct?: number | null;
  user_perceived_anr_rate_pct?: number | null;
  slow_start_cold_pct?: number | null;
  slow_start_warm_pct?: number | null;
  slow_start_hot_pct?: number | null;
  slow_rendering_20fps_pct?: number | null;
  slow_rendering_30fps_pct?: number | null;
}

export interface PlayVitalsAnomaly {
  name: string;
  metric_set: string;
  metric: string;
  start_date: string | null;
  end_date: string | null;
  dimensions: Record<string, string>;
}

export interface PlayTrackRelease {
  name: string;
  version_codes: string[];
  status: string;
  user_fraction: number | null;
}

export interface PlayTracks {
  permission_denied: boolean;
  tracks: { track: string; releases: PlayTrackRelease[] }[];
  updated_at: string | null;
}

export interface PlayRolloutInfo {
  track: string;
  name: string;
  version_codes: string[];
  status: string;
  user_fraction: number | null;
}

export interface PlayTrafficCountry {
  code?: string;
  name: string;
  visitors: number;
  acquisitions: number;
  conversion_pct: number | null;
}

export interface AppleSubscriberCohortRow {
  cohort_month: string;
  subscribers: number;
  paid_subscribers: number;
  trial_starts: number;
  trial_converted: number;
  conversion_pct: number | null;
  retention: number[];
}

export interface AppleOfferCodeRow {
  code: string;
  offer_name: string;
  subscription: string;
  redemptions: number;
  top_country: string | null;
}

export interface AppleSubscriberCohorts {
  permission_denied: boolean;
  cohorts: AppleSubscriberCohortRow[];
  offer_codes: AppleOfferCodeRow[];
  total_subscribers: number;
  paid_subscribers: number;
  updated_at: string | null;
}

export interface RevenueReconciliationRow {
  month: string;
  currency: string;
  est_sales: number | null;
  est_proceeds: number | null;
  est_refunds?: number | null;
  settled_units?: number | null;
  settled_proceeds: number | null;
  gross_to_proceeds_gap_pct: number | null;
  variance: number | null;
  complete_days?: number;
  expected_days?: number | null;
  period_start?: string | null;
  period_end?: string | null;
  period_kind?: "fiscal" | "calendar";
  comparison_status?: "matched" | "different_currency" | "awaiting_settlement" |
    "missing_fiscal_period" | "incomplete_estimates";
}

export interface DiscoveryCampaign {
  name: string;
  page_type: string;
  impressions: number;
  page_views: number;
  taps: number;
}

export interface PreOrderDay {
  date: string;
  ordered: number;
  canceled: number;
  fulfilled: number;
}

export interface StorefrontExperiments {
  permission_denied: boolean;
  custom_pages: { id: string; name: string; url: string | null; visible: boolean }[];
  experiments: {
    id: string;
    name: string;
    state: string;
    traffic_proportion: number | null;
    start_date: string | null;
    end_date: string | null;
  }[];
  app_events: {
    id: string;
    reference_name: string;
    badge: string | null;
    state: string;
    start_date: string | null;
    end_date: string | null;
  }[];
  updated_at: string | null;
}

export interface AsoRanks {
  countries: string[];
  keywords_config: string[];
  keywords: Record<string, Record<string, { date: string; rank: number | null }[]>>;
  charts: Record<string, { date: string; free_rank: number | null; paid_rank: number | null }[]>;
  updated_at: string | null;
}

export interface DiagnosticLogEntry {
  version: string;
  build: string;
  os_version: string;
  device: string;
  termination_reason: string;
  frames: string[];
}

export interface PlayErrorIssue {
  id: string;
  type: string;
  cause: string;
  location: string;
  distinct_users: number;
  error_reports: number;
  first_version: string | null;
  last_version: string | null;
}

export interface PlayCommerceDay {
  date: string;
  orders: number;
  refunds: number;
  sales_by_currency: Record<string, number>;
  proceeds_by_currency: Record<string, number>;
  sales_usd: number | null;
  proceeds_usd: number | null;
}

export interface PlayCommerceProduct {
  product_id: string;
  name: string;
  orders: number;
  refunds: number;
  proceeds_by_currency: Record<string, number>;
  proceeds_usd: number | null;
}

export interface PlayCommerce {
  permission_denied: boolean;
  daily: PlayCommerceDay[];
  products: PlayCommerceProduct[];
  earnings_monthly: { month: string; currency: string; amount: number }[];
  subscriptions_daily: { date: string; active: number; new: number; cancelled: number }[];
  buyers_daily?: { date: string; buyers: number; first_time: number; repeat: number }[];
  subscriptions_by_country?: { country: string; active: number; new: number; cancelled: number }[];
  updated_at: string | null;
}

export interface GitHubTraffic {
  repo: string | null;
  status: "ok" | "denied" | "anonymous" | "error" | null;
  daily: { date: string; views: number; views_uniques: number; clones: number; clones_uniques: number }[];
  referrers: { referrer: string; count: number; uniques: number }[];
  paths: { path: string; title: string; count: number; uniques: number }[];
  views_14d: number | null;
  views_14d_uniques: number | null;
  clones_14d: number | null;
  clones_14d_uniques: number | null;
  updated_at: string | null;
}

export interface CountryRating {
  avg: number | null;
  count: number | null;
  avg_current_version: number | null;
  count_current_version: number | null;
  version: string | null;
  released: string | null;
}

export interface PlayListing {
  rating: number | null;
  reviews_text: string | null;
  installs_text: string | null;
  star_distribution: Record<string, number> | null;
  ratings_total: number | null;
  url: string;
}

export interface RepoStats {
  collected_at?: string | null;
  stale?: boolean;
  releases_stale?: boolean;
  stars: number | null;
  forks: number | null;
  watchers: number | null;
  open_issues: number | null;
  pushed_at: string | null;
  license: string | null;
  release_downloads_total?: number;
  release_downloads_by_tag?: Record<string, number>;
  release_downloads_by_platform?: Record<string, number>;
  release_platform_by_tag?: Record<string, Record<string, number>>;
  release_count?: number;
  community_pulse?: {
    open_bugs: number;
    open_features: number;
    closed_30d: number;
    opened_30d: number;
    median_close_hours: number | null;
  };
  views_14d?: number;
  views_14d_uniques?: number;
  clones_14d?: number;
  clones_14d_uniques?: number;
}

export interface Coverage {
  checked_at?: string;
  daily_days_recorded?: number;
  daily_days_with_data?: number;
  daily_earliest?: string | null;
  daily_latest?: string | null;
  daily_missing_still_recoverable?: string[];
  daily_missing_past_apple_window?: string[];
  monthly_recorded?: number;
  weekly_recorded?: number;
}

export interface WeeklyPoint {
  week_start: string;
  value: number;
  updates: number;
  wow_pct: number | null;
}

export interface PeriodCompare {
  period: string;
  current: number;
  previous: number;
  delta_pct: number | null;
  daily_avg: number;
}

export interface ReleaseImpact {
  version: string;
  date: string;
  before: number;
  after: number;
  delta_pct: number | null;
  /** 前后窗口里还有别的版本发布，归因不可靠 */
  overlapped: boolean;
}

export interface Release {
  date: string;
  version: string;
  state: string | null;
  observed_timestamp?: string | null;
  phased_release?: PhasedReleaseInfo | null;
}

export interface PlatformRow {
  metric: string;
  ios: string;
  android: string;
  note: string;
}


/**
 * 完整载荷的形状。按板分片后每个页面只拿到自己声明的键 + META
 * （generated_at/app/reviews/coverage），所以运行时其实是 Partial——
 * 各板只读自己分片里的字段，类型上保持完整形状省得 300 处判空。
 */
export interface Week {
  change_day: string | null;
  start: string;
  end: string;
  current: number | null;
  previous: number | null;
  coverage: number;
  yesterday: number | null;
  delta: number | null;
}

export interface Feedback {
  id: string;
  date: string;
  rating: number;
  source: "ios" | "play";
  title: string | null;
  text: string | null;
  version: string | null;
  code: string | null;
  device: string | null;
}

export interface Summary {
  downloads: Week | null;
  active: Week | null;
  installs: Week | null;
  play_active: Week | null;
  crashes: Week | null;
  ios_rating_week: Week | null;
  play_rating_week: Week | null;
  ios_rating: number | null;
  play_rating: number | null;
  stars: number | null;
  late: string[];
  low: Feedback[];
}

export interface ReleaseWindow {
  count: number | null;
  updates: number | null;
  conversion: number | null;
  crashes: number | null;
  share: number | null;
  coverage: number;
}

export interface Retrospective {
  source: "ios" | "play";
  version: string;
  date: string;
  state: string | null;
  overlaps: string[];
  days: {
    date: string;
    count: number | null;
    updates: number | null;
    numerator: number | null;
    denominator: number | null;
    share: number | null;
    crashes: number | null;
  }[];
  before: ReleaseWindow;
  after: ReleaseWindow;
  breakdown: Record<string, [string, number][]>;
  reviews: Feedback[];
}

export interface BoardApp {
  key: string;
  name: string;
  built_at: string | null;
  app: Metrics["app"] | null;
  pending: number;
  summary: Summary | null;
}

export interface Metrics {
  summary: Summary;
  retrospective: Retrospective[];
  recent_releases: Pick<Retrospective, "source" | "date" | "version" | "before" | "after">[];
  generated_at: string;
  app: {
    name?: string;
    apple_id?: string;
    play_package?: string;
    current_version?: string;
    data_through?: string;
    github_through?: string | null;
    /** 各数据线里最旧的一条——安卓批量报告能落后半个月，只显示最新会误导 */
    data_through_oldest?: string | null;
    /** ASC_APPS 里的短名，是 ratings.by_country 等映射的键 */
    key?: string;
    /** GitHub 主仓 owner/repo */
    main_repo?: string;
  };
  source_status: Record<string, SourceState>;
  kpi: Kpi[];
  daily_downloads: DailyPoint[];
  monthly_downloads: MonthlyPoint[];
  funnel: FunnelStage[];
  territories: NamedValue[];
  /** 仅统计通过其他 App 的链接进入商店的下载（App referrer）。 */
  referrers: { name: string; bundle: string; value: number }[];
  acquisition: {
    report: "downloads" | "sales";
    days: AcquisitionDay[];
  };
  purchases: {
    daily: (PurchaseAmounts & { date: string; complete: boolean })[];
    products: ProductDay[];
    has_product_detail: boolean;
    lifetime_purchases: number;
    lifetime_proceeds_usd: number | null;
    first_date: string | null;
    last_date: string | null;
    items: { name: string; purchases: number; proceeds_usd: number | null }[];
    methods: { name: string; purchases: number }[];
  };
  /** Play 评分归因：各维度取值的累计均分。Google 不给评分数量 */
  play_rating_dims: Record<string, { name: string; avg: number; days: number }[]>;
  /** 主仓 star 事件累计曲线（stargazer 时间戳回填，周粒度）。
   *  事件累计 ≥ 当前净值：GitHub 不记录取消 star，差值即历史流失 */
  star_history: {
    repo: string;
    events_total: number | null;
    net_stars_now: number | null;
    refreshed_at: string | null;
    series: { date: string; stars: number }[];
  };
  /** GCS 月度 CSV 中的历史评论和开发者回复。 */
  play_reviews: {
    total: number;
    responded: number;
    low: number;
    items: {
      submitted: string; updated: string; rating: number | null;
      app_version: string; device: string; reviewer_language: string;
      title: string; text: string; responded: boolean; reply_text: string;
    }[];
  };
  retention: RetentionPoint[];
  engagement: Engagement;
  sessions_period?: SessionsPeriod;
  crashes_daily?: CrashDay[];
  install_perf_daily?: InstallPerfPoint[];
  web_preview_daily?: WebPreviewDay[];
  web_preview_dims?: WebPreviewDims;
  install_channels?: NamedValue[];
  apple_subscriptions?: AppleSubscriptions;
  apple_subscriber_cohorts?: AppleSubscriberCohorts;
  apple_finance?: AppleFinance;
  apple_reconciliation?: RevenueReconciliationRow[];
  apple_diagnostics?: AppleDiagnostics;
  discovery_campaigns?: DiscoveryCampaign[];
  preorder_daily?: PreOrderDay[];
  storefront_experiments?: StorefrontExperiments;
  aso_ranks?: AsoRanks;
  play_vitals_daily?: PlayVitalsDay[];
  play_vitals_anomalies?: PlayVitalsAnomaly[];
  play_error_issues?: PlayErrorIssue[];
  play_tracks?: PlayTracks;
  play_commerce?: PlayCommerce;
  play_reconciliation?: RevenueReconciliationRow[];
  play_traffic_by_country?: PlayTrafficCountry[];
  github_traffic?: GitHubTraffic;
  ratings: {
    by_country?: Record<string, Record<string, CountryRating>>;
    play?: Record<string, PlayListing>;
  };
  reviews: {
    total: number;
    by_rating: Record<string, number>;
    pending: PendingReview[];
    pending_count?: number;
    ignored: number;
    source: string;
  };
  github: {
    latest: Record<string, RepoStats>;
    stars_history: { date: string; value: number }[];
  };
  coverage: Coverage;
  crashes_by_version: Record<string, number>;
  releases: Release[];
  platform_compare: PlatformRow[];
  weekly_downloads: WeeklyPoint[];
  moving_average_7d: { date: string; value: number | null }[];
  period_compare: PeriodCompare[];
  release_impact: ReleaseImpact[];
  sessions_daily: SessionPoint[];
  sessions_weekly: Bucket[];
  sessions_monthly: Bucket[];
  play_installs_daily: PlayInstallPoint[];
  play_installs_weekly: Bucket[];
  play_installs_monthly: Bucket[];
  play_ratings_daily: { date: string; daily_avg: number | null; total_avg: number | null }[];
  /** 崩溃率的分母是当日活跃设备，不是 Google 官方的「有会话用户」，只能看趋势 */
  play_crashes_daily: { date: string; crashes: number; anrs: number; rate_pct: number | null }[];
  play_crash_dimensions: Record<string, { name: string; value: number }[]>;
  play_traffic_daily: PlayTrafficPoint[];
  play_traffic_weekly: Bucket[];
  play_traffic_monthly: Bucket[];
  play_traffic_by_source: PlayTrafficSource[];
  /** 活跃设备的最新快照，各维度当日合计应彼此相等 */
  play_dimensions: Record<string, { name: string; value: number; new: number }[]>;
  play_dimension_date: string | null;
  play_version_adoption: { date: string; series: Record<string, number>; other: number }[];
  play_version_top: string[];
  freshness: {
    platform: string;
    metric: string;
    latest: string | null;
    lag_days: number | null;
    expected: number;
    late: boolean;
    source: string;
    /** 实时拉取的源（GitHub），不参与「数据截至」的计算 */
    realtime: boolean;
  }[];
  cohorts: Cohort[];
  active_aging: AgingDay[];
  install_delete_daily: InstallDeletePoint[];
  discovery_daily: DiscoveryPoint[];
  /** 下载量按 设备/系统版本/下载类型/来源/地区 的维度拆解（263 天累计） */
  download_dimensions: Record<string, NamedValue[]>;
  download_type_daily: DownloadTypeDay[];
  android_reach: AndroidReach;
  ratings_global: RatingsGlobal;
}
