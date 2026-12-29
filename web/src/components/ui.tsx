import { t, displayText } from "../i18n";
/* 通用 UI 块：卡片、KPI 磁贴、可折叠数据表、告警条、数据源标识、页内标签、抽屉与口径提示。 */

import { useEffect, useId, useRef, useState, type ReactNode } from "react";
import { Link, NavLink } from "react-router-dom";
import { fmt, useMetrics } from "../data";
import { Sparkline } from "./charts";
import { Icon } from "./Icon";
import type { Kpi } from "../types";

export type SourceKey = "ios" | "play" | "github";

const SRC_LABEL: Record<SourceKey, string> = {
  ios: "App Store",
  play: "Google Play",
  github: "GitHub",
};

/** 轻量的口径提示按钮：收起长段解释文字，点击或悬停时再看。 */
export function InfoTip({ text, label }: { text: ReactNode; label?: string }) {
  const [open, setOpen] = useState(false);
  const [alignRight, setAlignRight] = useState(false);
  const id = useId();
  const wrap = useRef<HTMLSpanElement>(null);

  useEffect(() => {
    if (!open) return;
    const rect = wrap.current?.getBoundingClientRect();
    if (rect) {
      setAlignRight(rect.left + 320 > window.innerWidth - 16 && rect.right > 320);
    }
    const close = (e: Event) => {
      if (e.target instanceof Node && !wrap.current?.contains(e.target)) setOpen(false);
    };
    const onKey = (e: KeyboardEvent) => {
      if (e.key === "Escape") setOpen(false);
    };
    document.addEventListener("pointerdown", close);
    document.addEventListener("keydown", onKey);
    return () => {
      document.removeEventListener("pointerdown", close);
      document.removeEventListener("keydown", onKey);
    };
  }, [open]);

  return (
    <span className="info-tip" ref={wrap}>
      <button
        type="button"
        className="info-tip-btn"
        aria-label={label ?? t("Metric details", "查看口径说明")}
        aria-expanded={open}
        aria-describedby={open ? id : undefined}
        onClick={e => {
          e.stopPropagation();
          setOpen(v => !v);
        }}
      >
        <Icon name="info" size={14} />
      </button>
      {open && (
        <span className={`info-tip-pop ${alignRight ? "align-right" : ""}`} id={id} role="tooltip">
          {text}
        </span>
      )}
    </span>
  );
}

/** 统一的页内分段标签栏，用于把超长页面拆成清晰的视图。 */
export function PageTabs<T extends string>({
  items,
  value,
  onChange,
  ariaLabel,
  className = "",
}: {
  items: readonly { key: T; label: string; badge?: number | string }[];
  value: T;
  onChange: (value: T) => void;
  ariaLabel?: string;
  className?: string;
}) {
  return (
    <div className={`page-tabs ${className}`} role="tablist" aria-label={ariaLabel}>
      {items.map(item => {
        const active = item.key === value;
        return (
          <button
            key={item.key}
            type="button"
            role="tab"
            aria-selected={active}
            className={active ? "active" : ""}
            onClick={() => onChange(item.key)}
          >
            <span>{item.label}</span>
            {item.badge !== undefined && item.badge !== 0 && <em className="tab-badge">{item.badge}</em>}
          </button>
        );
      })}
    </div>
  );
}

/** 合并后的平台子视图切换条：保留所有既有路由直达，同时在页顶清晰切换同组页面。 */
export function PlatformSubNav({
  src,
  label,
  items,
  note,
}: {
  src: SourceKey;
  label: string;
  items: readonly { to: string; label: string }[];
  note?: ReactNode;
}) {
  return (
    <div className="platform-subnav">
      <div className="platform-subnav-left">
        <span className={`src-chip ${src}`}>{label}</span>
        {note && <InfoTip text={note} />}
      </div>
      <nav className="page-tabs" aria-label={label}>
        {items.map(item => (
          <NavLink key={item.to} to={item.to} className={({ isActive }) => (isActive ? "active" : "")}>
            {item.label}
          </NavLink>
        ))}
      </nav>
    </div>
  );
}

/** 右侧滑出抽屉：用于配置、表单编辑与事件录入，不挤占主分析画布。 */
export function Drawer({
  open,
  title,
  onClose,
  children,
}: {
  open: boolean;
  title: string;
  onClose: () => void;
  children: ReactNode;
}) {
  const titleId = useId();
  useEffect(() => {
    if (!open) return;
    const onKey = (e: KeyboardEvent) => {
      if (e.key === "Escape") onClose();
    };
    const prevOverflow = document.body.style.overflow;
    document.body.style.overflow = "hidden";
    document.addEventListener("keydown", onKey);
    return () => {
      document.body.style.overflow = prevOverflow;
      document.removeEventListener("keydown", onKey);
    };
  }, [open, onClose]);

  if (!open) return null;
  return (
    <div className="ui-drawer-backdrop" onPointerDown={e => { if (e.target === e.currentTarget) onClose(); }}>
      <aside className="ui-drawer" role="dialog" aria-modal="true" aria-labelledby={titleId}>
        <header className="ui-drawer-head">
          <h2 id={titleId}>{title}</h2>
          <button type="button" className="icon-btn" aria-label={t("Close", "关闭")} onClick={onClose}>
            <Icon name="close" size={16} />
          </button>
        </header>
        <div className="ui-drawer-body">{children}</div>
      </aside>
    </div>
  );
}

export function Card({
  title,
  hint,
  info,
  action,
  children,
  source,
  className = "",
}: {
  title: string;
  hint?: ReactNode;
  /** 口径补充说明：收进标题旁的 ? 按钮，不占用卡片主阅读区。 */
  info?: ReactNode;
  /** 卡片标题右侧操作区。 */
  action?: ReactNode;
  children: ReactNode;
  /** 数据源徽章。单一来源的卡片都应该标，让"这是谁的数据"一眼可判 */
  source?: SourceKey;
  className?: string;
}) {
  return (
    <section className={`card ${className}`.trim()}>
      <div className="card-head">
        <h2>
          {title}
          {source && <span className={`src-chip ${source}`}>{SRC_LABEL[source]}</span>}
          {info && <InfoTip text={info} />}
        </h2>
        {action && <div className="card-action">{action}</div>}
      </div>
      {hint && <p className="hint">{hint}</p>}
      {children}
    </section>
  );
}

/** 页面级数据源横幅——非总览看板顶部一条，说明本页数据从哪来。 */
export function SourceBanner({
  src,
  label,
  note,
}: {
  src: SourceKey;
  label: string;
  note?: string;
}) {
  return (
    <p className="src-banner">
      <span className={`src-chip ${src}`}>{label}</span>
      <span>{note ?? t("All data on this page comes from this source.", "本页全部数据来自该来源")}</span>
    </p>
  );
}

/** 总览里的来源分区标题。 */
export function SectionHeading({
  src,
  title,
  note,
}: {
  src: SourceKey;
  title: string;
  note?: string;
}) {
  return (
    <div className="section-h">
      <span className={`g-dot ${src}`} />
      <h3>{title}</h3>
      {note && <span className="s-note">{note}</span>}
    </div>
  );
}

// 平台 → 数据源色。iOS / Android(Play) / GitHub 全站各用一个固定色，扫一眼就知道数据从哪来
const PLAT_CLASS: Record<string, string> = { iOS: "ios", Android: "android", GitHub: "github" };
const PLAT_COLOR: Record<string, string> = {
  iOS: "var(--src-ios)", Android: "var(--src-play)", GitHub: "var(--src-github)",
};

function KpiTile({ k }: { k: Kpi }) {
  return (
    <div className="kpi">
      {k.platform && (
        <span className={`plat ${PLAT_CLASS[k.platform] ?? ""}`}>{k.platform}</span>
      )}
      <div className="label">{displayText(k.label)}</div>
      <div className="value">
        {typeof k.value === "number" ? fmt(k.value) : k.value}
        {k.unit && <span className="unit">{k.unit}</span>}
      </div>
      <div className="sub">
        {k.delta !== null && k.delta !== undefined && (
          <span className={`delta ${k.delta >= 0 ? "up" : "down"}`}>
            {k.delta >= 0 ? "↑" : "↓"} {Math.abs(k.delta)}%
          </span>
        )}
        {k.note && <span className={k.source === "pending" ? "pending-tag" : undefined}>{displayText(k.note)}</span>}
      </div>
      {k.spark && k.spark.length > 1 && (
        <Sparkline values={k.spark} color={PLAT_COLOR[k.platform ?? ""] ?? "var(--series-1)"} />
      )}
    </div>
  );
}

/** KPI 分两档：带趋势线的主指标在上，其余压成一行小磁贴，形成层次。
 * dense 模式全部走小磁贴——给指标少的分区用，不然两个指标撑满整行显得空。 */
export function KpiRow({ tiles, dense }: { tiles: Kpi[]; dense?: boolean }) {
  const shown = tiles.filter((t) => t.value !== null && t.value !== undefined);
  if (!shown.length) return null;
  if (dense) {
    return (
      <div className="kpis secondary">
        {shown.map((k) => (
          <KpiTile k={k} key={displayText(k.label)} />
        ))}
      </div>
    );
  }
  const primary = shown.filter((t) => t.primary);
  const secondary = shown.filter((t) => !t.primary);

  return (
    <>
      {primary.length > 0 && (
        <div className="kpis primary">
          {primary.map((k) => (
            <KpiTile k={k} key={displayText(k.label)} />
          ))}
        </div>
      )}
      {secondary.length > 0 && (
        <div className={`kpis ${primary.length ? "secondary" : "primary"}`}>
          {secondary.map((k) => (
            <KpiTile k={k} key={displayText(k.label)} />
          ))}
        </div>
      )}
    </>
  );
}

/**
 * 可折叠数据表——既是无障碍要求，也方便直接抄数字。
 *
 * `open` 给「表本身就是这张卡的内容」的场景用（如流量来源）：默认折叠会让整张卡看着是空的。
 * 图表的补充表则保持默认折叠，不然一屏塞不下几张图。
 */
export function DataTable({
  columns, rows, open: initialOpen = false,
}: { columns: string[]; rows: (string | number)[][]; open?: boolean }) {
  const [open, setOpen] = useState(initialOpen);
  if (!rows.length) return null;
  return (
    <>
      <button className="tbl-toggle" onClick={() => setOpen((v) => !v)}>
        {open ? t("Hide data table", "隐藏数据表") : t("Show data table", "显示数据表")}
      </button>
      {open && (
        <div className="scroll-x">
          <table className="data">
            <thead>
              <tr>
                {columns.map((c) => (
                  <th key={c}>{c}</th>
                ))}
              </tr>
            </thead>
            <tbody>
              {rows.map((r, i) => (
                <tr key={i}>
                  {r.map((cell, j) => (
                    <td key={j}>{cell}</td>
                  ))}
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
    </>
  );
}

/**
 * 数据源状态徽章。四态而不是通/不通——徽章要回答的是「这条我要不要动手」：
 *   ok / covered → 不用管（covered 是「这条通道空着，但指标另有来源、已经拿到」）
 *   waiting      → 不用管，会自己变好
 *   off          → 需要人工补配置
 * 把 covered 归进 waiting 会显示成黄色「等数据」，读起来像数据缺失，其实什么都不缺。
 */
export function SourceBadges() {
  const d = useMetrics();
  const entries = Object.entries(d.source_status ?? {});
  if (!entries.length) return null;
  return (
    <div className="badges">
      {entries.map(([label, s]) => (
        <span className={`badge ${s.state}`} key={label} title={displayText(s.detail)}>
          <span className="dot" />
          {displayText(label)}
          {s.hint && <span className="why">· {displayText(s.hint)}</span>}
          {!s.hint && s.state === "off" && <span className="why">{t("· Setup required", "· 未配置")}</span>}
        </span>
      ))}
    </div>
  );
}

/** 全局告警：合规期限、待回复评论、永久丢失的数据缺口。 */
export function Alerts() {
  const d = useMetrics();
  const pending = d.reviews?.pending_count ?? d.reviews?.pending?.length ?? 0;
  const lost = d.coverage?.daily_missing_past_apple_window?.length ?? 0;
  const items: ReactNode[] = [];

  if (pending) {
    items.push(
      <div className="alert" key="reviews">
        <span className="ico">💬</span>
        <span className="txt">
          <b>{pending} {t("unanswered reviews rated 3 stars or less", "条 3 星及以下评论未回复")}</b> {t("· See ", "· 清单在")} <Link to={`/reputation?app=${encodeURIComponent(d.app.key ?? "")}`}>{t("Ratings & reviews", "评分评论")}</Link> {t("", "页")}
        </span>
      </div>,
    );
  }

  if (lost) {
    items.push(
      <div className="alert critical" key="lost">
        <span className="ico">🗄️</span>
        <span className="txt">
          <b>{lost} {t("daily reports outside the recovery window", "天的每日数据已超出苹果 365 天窗口")}</b> {t("· See ", "· 详见")}{" "}
          <Link to={`/health?app=${encodeURIComponent(d.app.key ?? "")}`}>{t("Data health", "数据健康")}</Link> {t("", "页")}
        </span>
      </div>,
    );
  }

  if (!items.length) return null;
  return <div className="alerts">{items}</div>;
}
