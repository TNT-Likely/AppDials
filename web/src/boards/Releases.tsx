import { t } from "../i18n";
import { useSearchParams } from "react-router-dom";
import { Card } from "../components/ui";
import { Select } from "../components/controls";
import { useMetrics } from "../data";
import { ReleaseObservation } from "../components/ReleaseObservation";
import ReleasePipeline from "../components/ReleasePipeline";

export { FeedbackList } from "../components/FeedbackList";

const PLAY_TRACK_PRIORITY = ["production", "beta", "alpha", "internal"] as const;

interface PlayRolloutBadgeInfo {
  status: "inProgress" | "halted";
  user_fraction: number | null;
}

function appEventStateStyle(state: string): { color: string; bg: string; border: string } {
  const upper = state.toUpperCase();
  if (upper === "PUBLISHED" || upper === "LIVE" || upper === "APPROVED" || upper === "ACTIVE") {
    return {
      color: "var(--good-text)",
      bg: "color-mix(in oklab, var(--good) 14%, transparent)",
      border: "color-mix(in oklab, var(--good) 35%, transparent)",
    };
  }
  if (upper.includes("REVIEW") || upper === "WAITING_FOR_REVIEW" || upper === "PREPARE_FOR_SUBMISSION") {
    return {
      color: "var(--accent)",
      bg: "color-mix(in oklab, var(--accent) 12%, transparent)",
      border: "color-mix(in oklab, var(--accent) 34%, transparent)",
    };
  }
  return {
    color: "var(--ink-3)",
    bg: "var(--surface-sunk)",
    border: "var(--rule)",
  };
}

function formatEventToken(raw: string) {
  return raw
    .replace(/_/g, " ")
    .toLowerCase()
    .replace(/\b\w/g, ch => ch.toUpperCase());
}

export default function Releases() {
  const d = useMetrics();
  const [params, setParams] = useSearchParams();
  const pipeline = d.app.key && <ReleasePipeline app={d.app.key} key={d.app.key}
    providers={[
      ...(d.app.apple_id ? ["apple"] as const : []),
      ...(d.app.play_package ? ["play"] as const : []),
      ...(d.app.main_repo ? ["github"] as const : []),
    ]} />;
  const all = d.retrospective ?? [];
  const sources = [...new Set(all.map(entry => entry.source))];
  const source = sources.find(s => s === params.get("source")) ?? sources[0];
  const versions = all.filter(r => r.source === source);
  const selected = versions.find(r => r.version === params.get("version")) ?? versions[0];
  if (!selected) {
    return <>{pipeline}<Card title={t("Releases", "版本复盘")}><p className="empty">{t("Collect App Store versions or Play active devices by version to compare releases.", "采集 App Store 版本记录或 Play 各版本活跃设备后，即可比较发版前后的变化。")}</p></Card></>;
  }
  const ios = source === "ios";
  const phasedByVersion = new Map<string, string>();
  if (ios) {
    for (const rel of d.releases ?? []) {
      const prState = rel.phased_release?.state;
      if (prState === "ACTIVE" || prState === "PAUSED") {
        phasedByVersion.set(rel.version, prState);
      }
    }
  }
  const playRolloutByVersion = new Map<string, PlayRolloutBadgeInfo>();
  if (!ios) {
    const rawTracks = d.play_tracks?.tracks ?? [];
    const orderedTracks = [...rawTracks].sort((a, b) => {
      const ai = PLAY_TRACK_PRIORITY.indexOf(a.track.toLowerCase() as (typeof PLAY_TRACK_PRIORITY)[number]);
      const bi = PLAY_TRACK_PRIORITY.indexOf(b.track.toLowerCase() as (typeof PLAY_TRACK_PRIORITY)[number]);
      return (ai === -1 ? 99 : ai) - (bi === -1 ? 99 : bi);
    });
    for (const trackEntry of orderedTracks) {
      for (const rel of trackEntry.releases ?? []) {
        if (rel.status !== "inProgress" && rel.status !== "halted") continue;
        const info: PlayRolloutBadgeInfo = {
          status: rel.status,
          user_fraction: rel.user_fraction ?? null,
        };
        for (const vc of rel.version_codes ?? []) {
          const key = String(vc).trim();
          if (key && !playRolloutByVersion.has(key)) {
            playRolloutByVersion.set(key, info);
          }
        }
        const relName = (rel.name || "").trim();
        if (relName && !playRolloutByVersion.has(relName)) {
          playRolloutByVersion.set(relName, info);
        }
      }
    }
  }

  const appEvents = [...(d.storefront_experiments?.app_events ?? [])].sort((a, b) => {
    const activeRank = (st: string) => {
      const u = st.toUpperCase();
      return u === "PUBLISHED" || u === "LIVE" || u === "APPROVED" || u === "ACTIVE" ? 0 : 1;
    };
    const rankDiff = activeRank(a.state) - activeRank(b.state);
    if (rankDiff !== 0) return rankDiff;
    return (b.start_date ?? "").localeCompare(a.start_date ?? "");
  });

  const choose = (platform: string, version?: string) => {
    const q = new URLSearchParams(params);
    q.set("source", platform);
    if (version) q.set("version", version);
    else q.delete("version");
    q.delete("evidence");
    q.delete("day");
    setParams(q);
  };
  const toolbarPrefix = (
    <>
      {sources.length > 1 && <div className="period-picker" role="group" aria-label={t("Platform", "版本平台")}>
        {sources.map(s => <button key={s} aria-pressed={s === source} onClick={() => choose(s)}>
          {s === "ios" ? "App Store" : "Google Play"}
        </button>)}
      </div>}
      <div className="period-picker recent-versions" role="group" aria-label={t("Recent releases", "最近版本")}>
        {versions.slice(0, 3).map(row => {
          const prState = ios ? phasedByVersion.get(row.version) : undefined;
          const playRollout = !ios ? playRolloutByVersion.get(row.version) : undefined;
          const active = row === selected;
          const playPct = playRollout?.user_fraction != null
            ? Math.round(playRollout.user_fraction * 100)
            : null;
          return (
            <button
              key={row.date + row.version}
              aria-pressed={active}
              onClick={() => choose(source, row.version)}
            >
              {row.version}
              {prState && (
                <span
                  style={{
                    marginLeft: 5,
                    fontSize: 10,
                    fontWeight: 650,
                    padding: "0 5px",
                    borderRadius: 99,
                    lineHeight: "15px",
                    display: "inline-block",
                    verticalAlign: "middle",
                    background: active
                      ? "color-mix(in srgb, currentColor 18%, transparent)"
                      : prState === "PAUSED"
                        ? "color-mix(in oklab, var(--warning) 16%, transparent)"
                        : "color-mix(in oklab, var(--accent) 14%, transparent)",
                    color: active
                      ? "inherit"
                      : prState === "PAUSED"
                        ? "var(--warning)"
                        : "var(--accent)",
                  }}
                >
                  {prState === "PAUSED" ? t("Paused", "已暂停") : t("Phased", "灰度")}
                </span>
              )}
              {playRollout && (
                <span
                  style={{
                    marginLeft: 5,
                    fontSize: 10,
                    fontWeight: 650,
                    padding: "0 5px",
                    borderRadius: 99,
                    lineHeight: "15px",
                    display: "inline-block",
                    verticalAlign: "middle",
                    background: active
                      ? "color-mix(in srgb, currentColor 18%, transparent)"
                      : playRollout.status === "halted"
                        ? "color-mix(in oklab, var(--warning) 16%, transparent)"
                        : "color-mix(in oklab, var(--src-play) 14%, transparent)",
                    color: active
                      ? "inherit"
                      : playRollout.status === "halted"
                        ? "var(--warning)"
                        : "var(--src-play)",
                  }}
                >
                  {playRollout.status === "halted"
                    ? t("Halted", "已暂停")
                    : playPct != null
                      ? t(`Rollout ${playPct}%`, `灰度 ${playPct}%`)
                      : t("Rollout", "灰度")}
                </span>
              )}
            </button>
          );
        })}
      </div>
      <Select aria-label={t("Select release", "选择版本")} value={selected.version}
        onChange={version => choose(source, version)} options={versions.map(r => {
          const prState = ios ? phasedByVersion.get(r.version) : undefined;
          const playRollout = !ios ? playRolloutByVersion.get(r.version) : undefined;
          const phasedTag = prState === "PAUSED"
            ? ` · ${t("Phased (Paused)", "灰度中（已暂停）")}`
            : prState === "ACTIVE"
              ? ` · ${t("Phased", "灰度中")}`
              : "";
          const playPct = playRollout?.user_fraction != null
            ? Math.round(playRollout.user_fraction * 100)
            : null;
          const playTag = playRollout
            ? playRollout.status === "halted"
              ? ` · ${t("Halted", "已暂停")}`
              : playPct != null
                ? ` · ${t(`Rollout ${playPct}%`, `灰度 ${playPct}%`)}`
                : ` · ${t("Rollout", "灰度")}`
            : "";
          return {
            value: r.version,
            label: `${ios ? "iOS " : t("Play build ", "Play 代码 ")}${r.version} · ${r.date}${phasedTag}${playTag}`,
          };
        })} />
    </>
  );

  const appEventsStrip = appEvents.length > 0 ? (
    <section
      className="card"
      aria-label={t("Apple In-App Events", "Apple App 内活动")}
      style={{ padding: "10px 16px", display: "flex", alignItems: "center", flexWrap: "wrap", gap: "8px 12px" }}
    >
      <div style={{ display: "inline-flex", alignItems: "center", gap: 7, fontSize: 12.5 }}>
        <strong style={{ fontWeight: 630 }}>{t("Apple In-App Events", "Apple App 内活动")}</strong>
        <span className="src-chip ios">App Store</span>
      </div>
      <div style={{ display: "flex", alignItems: "center", flexWrap: "wrap", gap: 6, flex: "1 1 300px" }}>
        {appEvents.slice(0, 4).map(ev => {
          const st = appEventStateStyle(ev.state);
          const dateRange = ev.start_date
            ? `${ev.start_date.slice(0, 10)}${ev.end_date ? ` – ${ev.end_date.slice(0, 10)}` : ""}`
            : null;
          return (
            <span
              key={ev.id}
              style={{
                display: "inline-flex",
                alignItems: "center",
                gap: 6,
                padding: "3px 9px",
                borderRadius: 99,
                fontSize: 12,
                background: "var(--surface-sunk)",
                border: "1px solid var(--rule)",
              }}
            >
              <strong style={{ fontWeight: 600, color: "var(--ink)" }}>{ev.reference_name}</strong>
              {ev.badge && (
                <span style={{ color: "var(--ink-3)", fontSize: 11.5 }}>
                  {formatEventToken(ev.badge)}
                </span>
              )}
              <span
                style={{
                  padding: "0 6px",
                  borderRadius: 99,
                  fontSize: 10.5,
                  fontWeight: 620,
                  color: st.color,
                  background: st.bg,
                  border: `1px solid ${st.border}`,
                }}
              >
                {formatEventToken(ev.state)}
              </span>
              {dateRange && (
                <span style={{ color: "var(--ink-3)", fontSize: 11, fontVariantNumeric: "tabular-nums" }}>
                  {dateRange}
                </span>
              )}
            </span>
          );
        })}
        {appEvents.length > 4 && (
          <span style={{ fontSize: 12, color: "var(--ink-3)" }}>
            +{appEvents.length - 4} {t("more", "项")}
          </span>
        )}
      </div>
    </section>
  ) : null;

  return d.app.key ? (
    <>
      {pipeline}
      {appEventsStrip}
      <ReleaseObservation
        app={d.app.key}
        selected={selected}
        nextVersion={version => choose(source, version)}
        toolbarPrefix={toolbarPrefix}
      />
    </>
  ) : null;
}
