/** Shapes returned by `GET /api/portfolio` (All apps) and `GET /api/notify/brief`. */
import type { Week } from "../types";

export type Category = "collection" | "backup" | "crash" | "review" | "delay" | "growth";
export type Level = "alert" | "notice";
export type Source = "ios" | "play" | "github";

export interface ReviewItem {
  id: string;
  date: string;
  rating: number;
  source: Source;
  title: string | null;
  text: string | null;
  version: string | null;
  code: string | null;
  device: string | null;
}

/** One line worth reading. Sentences are rendered by the server in both languages. */
export interface Signal {
  key: string;
  category: Category;
  /** alert: act on it. notice: worth knowing. */
  level: Level;
  /** Keys of the apps it belongs to; empty for instance-wide problems. */
  apps: string[];
  order: number;
  source: Source | null;
  /** Evidence page inside the dashboard: a hash route without the leading "#". */
  href: string;
  text_zh: string;
  text_en: string;
  size: number;
  /** Several feeds or collectors that share one cause. */
  children?: Signal[];
  // Category-specific details. Absent where they do not apply.
  collector?: string;
  connection?: number;
  connection_name?: string;
  kind?: "failed" | "rebuild";
  lag_days?: number;
  expected?: number;
  metric_name?: string;
  latest?: string;
  app_name?: string;
  app_id?: number;
  metric?: "downloads" | "installs" | "crashes";
  current?: number;
  previous?: number;
  delta?: number | null;
  end?: string;
  count?: number;
  items?: ReviewItem[];
  release?: { version: string; date: string; matched: number } | null;
}

export interface DigestGroup {
  category: Category;
  label_zh: string;
  label_en: string;
  items: Signal[];
}

export interface Digest {
  total: number;
  hidden: number;
  alert_count: number;
  notice_count: number;
  groups: DigestGroup[];
}

export interface Feed {
  key: string;
  platform: "iOS" | "Android" | "GitHub";
  /** Chinese label as stored by the server; pass through displayText. */
  metric: string;
  latest: string | null;
  lag_days: number | null;
  expected: number;
  late: boolean;
  /** Fetched at any hour, so it does not set a store's "data through" date. */
  realtime: boolean;
}

export type RankMetric = "attention" | "downloads" | "installs" | "ios_rating" | "play_rating" | "stars";

export interface RankRow {
  key: string;
  value: number;
  previous?: number | null;
  delta?: number | null;
  latest?: string;
}

export type Exclusion =
  | { key: string; reason: "empty" }
  | { key: string; reason: "stale"; latest: string; behind: number }
  | { key: string; reason: "gaps"; days: string[] };

export interface Ranking {
  /** The one complete week every ranked app reported. Null for snapshots and for attention. */
  window: { start: string; end: string; days: number } | null;
  rows: RankRow[];
  excluded: Exclusion[];
}

export interface PortfolioCommercial {
  ios_proceeds_30d_usd: number | null;
  play_proceeds_30d_usd: number | null;
  play_currencies_30d: Record<string, number>;
  ios_active_subs: number | null;
  ios_free_trials: number | null;
  play_active_subs: number | null;
  ios_wau: number | null;
  ios_mau: number | null;
  github_views_14d: number | null;
  github_clones_14d: number | null;
}

export interface PortfolioTotals {
  ios_proceeds_30d_usd: number | null;
  play_proceeds_30d_usd: number | null;
  combined_proceeds_30d_usd: number | null;
  active_subs: number | null;
  free_trials: number | null;
  github_views_14d: number | null;
}

export interface PortfolioApp {
  key: string;
  name: string;
  icon: string | null;
  platforms: Record<Source, boolean>;
  /** Each on its own latest reported week. */
  weeks: { downloads: Week | null; installs: Week | null; active: Week | null; play_active: Week | null; crashes: Week | null };
  ratings: { ios: number | null; play: number | null };
  stars: number | null;
  /** Store reviews rated 3 stars or less that have no reply yet. */
  pending: number;
  feeds: Feed[];
  /** Latest store report per platform, ignoring real-time feeds. */
  through: Partial<Record<Source, string>>;
  signals: string[];
  attention: { alerts: number; notices: number };
  /** Low ratings of the last seven days per store. */
  low: { ios: number; play: number };
  commercial?: PortfolioCommercial;
}

export interface Portfolio {
  generated_at: string;
  today: string;
  apps: PortfolioApp[];
  digest: Digest;
  ranking: Record<RankMetric, Ranking>;
  totals?: PortfolioTotals;
  brief: {
    enabled: boolean;
    next_run: string | null;
    last: { date: string; time: string; status: string; count: number } | null;
  };
}

// ── /api/notify/brief ──

export interface BriefSettings {
  enabled: boolean;
  /** Server time, HH:MM. */
  time: string;
  channel_id: number | null;
  /** On: stay silent on days without signals. */
  only_when_needed: boolean;
}

export interface BriefRecord {
  date: string;
  time: string;
  trigger: "schedule" | "manual";
  status: "sending" | "sent" | "failed" | "skipped";
  count: number;
  alert_count: number;
  error: string | null;
  hidden: number;
  items: { key: string; category: Category; apps: string[]; level: Level; text_zh: string; text_en: string; href: string; count?: number; days?: number; children?: string[] }[];
}

export interface BriefDay {
  date: string;
  status: BriefRecord["status"];
  attempts: number;
  time: string;
  error: string | null;
}

export interface BriefView {
  settings: BriefSettings;
  /** Empty until the first scheduled delivery of the day. */
  status: BriefDay | Record<string, never>;
  history: BriefRecord[];
  next_run: string | null;
}
