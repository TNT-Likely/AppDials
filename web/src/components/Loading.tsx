import type { CSSProperties, ReactNode } from "react";
import "./loading.css";

export function TopProgressBar({ active }: { active: boolean }) {
  if (!active) return null;
  return <div className="ad-topbar" role="progressbar" aria-label="Loading" />;
}

export function Skeleton({
  width = "100%",
  height = 16,
  radius = 8,
  className = "",
  style,
}: {
  width?: number | string;
  height?: number | string;
  radius?: number | string;
  className?: string;
  style?: CSSProperties;
}) {
  return (
    <span
      className={`ad-skel ${className}`}
      aria-hidden="true"
      style={{ width, height, borderRadius: radius, ...style }}
    />
  );
}

export function StaleOverlay({
  loading,
  children,
  className = "",
}: {
  loading: boolean;
  children: ReactNode;
  className?: string;
}) {
  return (
    <div className={`ad-stale ${loading ? "is-loading" : ""} ${className}`} aria-busy={loading || undefined}>
      <TopProgressBar active={loading} />
      {children}
    </div>
  );
}

export function DashboardSkeleton() {
  return (
    <div className="ad-skel-stack" aria-busy="true" aria-label="Loading dashboard">
      <div className="metric-strip">
        {[0, 1, 2, 3].map(i => (
          <div className="card ad-skel-metric" key={i}>
            <Skeleton width="52%" height={13} />
            <Skeleton width="44%" height={30} radius={8} />
            <Skeleton width="68%" height={12} />
          </div>
        ))}
      </div>
      <div className="w-grid">
        <div className="card span-8 ad-skel-card">
          <div className="ad-skel-row">
            <Skeleton width={160} height={20} />
            <Skeleton width={96} height={26} radius={99} />
          </div>
          <Skeleton width="100%" height={260} radius={12} />
        </div>
        <div className="card span-4 ad-skel-card">
          <Skeleton width={130} height={20} />
          <Skeleton width="100%" height={48} radius={10} />
          <Skeleton width="100%" height={48} radius={10} />
          <Skeleton width="88%" height={48} radius={10} />
          <Skeleton width="76%" height={48} radius={10} />
        </div>
      </div>
    </div>
  );
}

export function DetailSkeleton() {
  return (
    <div className="ad-skel-stack" aria-busy="true" aria-label="Loading details">
      <div className="stat-row">
        {[0, 1, 2].map(i => (
          <div className="card ad-skel-metric" key={i}>
            <Skeleton width="45%" height={13} />
            <Skeleton width="55%" height={28} />
            <Skeleton width="65%" height={12} />
          </div>
        ))}
      </div>
      <div className="card ad-skel-card">
        <div className="ad-skel-row">
          <Skeleton width={180} height={20} />
          <Skeleton width={110} height={24} radius={99} />
        </div>
        <Skeleton width="100%" height={240} radius={12} />
      </div>
      <div className="grid2">
        {[0, 1].map(i => (
          <div className="card ad-skel-card" key={i}>
            <Skeleton width={140} height={18} />
            <Skeleton width="100%" height={18} />
            <Skeleton width="92%" height={18} />
            <Skeleton width="84%" height={18} />
            <Skeleton width="78%" height={18} />
          </div>
        ))}
      </div>
    </div>
  );
}

export function TableSkeleton({ rows = 6, cols = 5 }: { rows?: number; cols?: number }) {
  return (
    <div className="card ad-skel-card" aria-busy="true" aria-label="Loading table">
      <div className="ad-skel-row">
        <Skeleton width={150} height={20} />
        <Skeleton width={120} height={30} radius={10} />
      </div>
      <div className="ad-skel-table">
        {Array.from({ length: rows }, (_, r) => (
          <div className="ad-skel-tr" key={r} style={{ gridTemplateColumns: `1.6fr repeat(${Math.max(1, cols - 1)}, 1fr)` }}>
            {Array.from({ length: cols }, (_, c) => (
              <Skeleton key={c} width={c === 0 ? "75%" : "60%"} height={15} />
            ))}
          </div>
        ))}
      </div>
    </div>
  );
}

export function InboxSkeleton({ rows = 4 }: { rows?: number }) {
  return (
    <div className="ad-skel-inbox" aria-busy="true" aria-label="Loading reviews">
      {Array.from({ length: rows }, (_, i) => (
        <div className="ad-skel-review" key={i}>
          <div className="ad-skel-col">
            <Skeleton width={100} height={15} />
            <Skeleton width={70} height={18} radius={6} />
            <Skeleton width={120} height={12} />
          </div>
          <div className="ad-skel-col">
            <Skeleton width="42%" height={16} />
            <Skeleton width="96%" height={14} />
            <Skeleton width="78%" height={14} />
          </div>
          <div className="ad-skel-row" style={{ gap: 8 }}>
            <Skeleton width={82} height={32} radius={10} />
            <Skeleton width={82} height={32} radius={10} />
          </div>
        </div>
      ))}
    </div>
  );
}

export function AdminSkeleton({ rows = 4 }: { rows?: number }) {
  return (
    <div className="ad-skel-stack" aria-busy="true" aria-label="Loading settings">
      <div className="card ad-skel-card">
        <div className="ad-skel-row">
          <Skeleton width={160} height={20} />
          <Skeleton width={110} height={32} radius={10} />
        </div>
        {Array.from({ length: rows }, (_, i) => (
          <div className="ad-skel-admin-row" key={i}>
            <div className="ad-skel-col" style={{ flex: 1 }}>
              <Skeleton width="32%" height={15} />
              <Skeleton width="58%" height={12} />
            </div>
            <Skeleton width={76} height={30} radius={10} />
            <Skeleton width={64} height={30} radius={10} />
          </div>
        ))}
      </div>
    </div>
  );
}

export function ShellSkeleton() {
  return (
    <div className="dashboard side ad-shell-skel" aria-busy="true" aria-label="Loading AppDials">
      <aside className="dashboard-nav">
        <div style={{ padding: "8px 12px 24px" }}>
          <Skeleton width={128} height={26} radius={8} />
        </div>
        <div className="ad-skel-col" style={{ padding: "0 8px", gap: 10 }}>
          {[0, 1, 2, 3, 4].map(i => (
            <Skeleton key={i} width="100%" height={38} radius={99} />
          ))}
        </div>
        <div className="ad-skel-col" style={{ padding: "24px 8px 0", gap: 8 }}>
          {[0, 1, 2, 3].map(i => (
            <Skeleton key={i} width="82%" height={30} radius={99} />
          ))}
        </div>
      </aside>
      <div className="workspace-tools">
        <Skeleton width={180} height={32} radius={99} />
        <span style={{ flex: 1 }} />
        <Skeleton width={140} height={34} radius={99} />
      </div>
      <main className="workspace">
        <DashboardSkeleton />
      </main>
    </div>
  );
}
