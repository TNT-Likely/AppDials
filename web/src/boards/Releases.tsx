import { t } from "../i18n";
import { useSearchParams } from "react-router-dom";
import { Card } from "../components/ui";
import { Select } from "../components/controls";
import { useMetrics } from "../data";
import { ReleaseObservation } from "../components/ReleaseObservation";

export { FeedbackList } from "../components/FeedbackList";

export default function Releases() {
  const d = useMetrics();
  const [params, setParams] = useSearchParams();
  const all = d.retrospective ?? [];
  const sources = [...new Set(all.map(entry => entry.source))];
  const source = sources.find(s => s === params.get("source")) ?? sources[0];
  const versions = all.filter(r => r.source === source);
  const selected = versions.find(r => r.version === params.get("version")) ?? versions[0];
  if (!selected) {
    return <Card title={t("Releases", "版本复盘")}><p className="empty">{t("Collect App Store versions or Play active devices by version to compare releases.", "采集 App Store 版本记录或 Play 各版本活跃设备后，即可比较发版前后的变化。")}</p></Card>;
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
          const active = row === selected;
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
            </button>
          );
        })}
      </div>
      <Select aria-label={t("Select release", "选择版本")} value={selected.version}
        onChange={version => choose(source, version)} options={versions.map(r => {
          const prState = ios ? phasedByVersion.get(r.version) : undefined;
          const phasedTag = prState === "PAUSED"
            ? ` · ${t("Phased (Paused)", "灰度中（已暂停）")}`
            : prState === "ACTIVE"
              ? ` · ${t("Phased", "灰度中")}`
              : "";
          return {
            value: r.version,
            label: `${ios ? "iOS " : t("Play build ", "Play 代码 ")}${r.version} · ${r.date}${phasedTag}`,
          };
        })} />
    </>
  );
  return d.app.key ? (
    <ReleaseObservation
      app={d.app.key}
      selected={selected}
      nextVersion={version => choose(source, version)}
      toolbarPrefix={toolbarPrefix}
    />
  ) : null;
}
