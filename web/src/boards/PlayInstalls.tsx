import { AreaChart, GranularityChart } from "../components/charts";
import { Card, DataTable, KpiRow, PlatformSubNav } from "../components/ui";
import { fmt, useMetrics } from "../data";
import { t } from "../i18n";

export default function PlayInstalls() {
  const d = useMetrics();
  const q = d.app.key ? `?app=${encodeURIComponent(d.app.key)}` : "";
  const rows = d.play_installs_daily ?? [];
  const last30 = rows.slice(-30);
  const prev30 = rows.slice(-60, -30);

  const sum = (arr: typeof rows, k: "installs" | "uninstalls" | "upgrades") =>
    arr.reduce((s, x) => s + (x[k] ?? 0), 0);

  const inst30 = sum(last30, "installs");
  const uninst30 = sum(last30, "uninstalls");
  const prevInst = sum(prev30, "installs");
  const active = rows.at(-1)?.active_devices ?? null;
  // A zero-only series cannot distinguish missing uninstall data from zero events.
  const uninstallUsable = rows.some((x) => (x.uninstalls ?? 0) > 0);
  const activePrev = rows.at(-31)?.active_devices ?? null;

  return (
    <>
      <PlatformSubNav
        src="play"
        label={t("Google Play · Bulk reports", "Google Play · 安装活跃")}
        note={t("Daily installs, uninstalls and active devices from Google Play bulk reports.", "来自 Google Play 批量报告的每日安装、卸载和活跃设备数。")}
        items={[
          { to: `/play-installs${q}`, label: t("Installs & activity", "安装活跃") },
          { to: `/play-devices${q}`, label: t("Devices", "设备版本") },
        ]}
      />

      <KpiRow
        tiles={[
          {
            label: t("Active devices", "活跃设备"),
            platform: "Android",
            value: active,
            primary: true,
            spark: rows.slice(-30).map((x) => x.active_devices),
            delta:
              active !== null && activePrev
                ? Number((((active - activePrev) / activePrev) * 100).toFixed(1))
                : null,
            note: t("Compared with 30 days ago", "对比 30 天前"),
          },
          {
            label: t("Installs · 30 days", "近 30 天安装"),
            platform: "Android",
            value: last30.length ? inst30 : null,
            primary: true,
            spark: last30.map((x) => x.installs),
            delta: prevInst ? Number((((inst30 - prevInst) / prevInst) * 100).toFixed(1)) : null,
            note: t("Google Play only, excluding sideloads", "Play 商店渠道，不含直装"),
          },
          {
            label: t("Uninstalls · 30 days", "近 30 天卸载"),
            platform: "Android",
            value: uninstallUsable ? uninst30 : t("No data", "无数据"),
            note: uninstallUsable
              ? t("Devices that removed the app", "主动卸载的设备数")
              : t("No uninstalls reported", "暂无卸载记录"),
            source: uninstallUsable ? "api" : "pending",
          },
          { label: t("Local history", "本地历史"), platform: "Android", value: rows.length, note: t("days", "天") },
        ]}
      />

      <div className="grid2">
        <Card
          title={t("Install trends", "每日安装趋势")}
          source="play"
          info={t("Group installs by day, week or month.", "按日、周或月查看安装量。")}
        >
          <GranularityChart
            daily={rows.map((x) => ({ date: x.date, value: x.installs }))}
            weekly={d.play_installs_weekly ?? []}
            monthly={d.play_installs_monthly ?? []}
            color="var(--src-play)"
            height={220}
            unit={t(" (installs)", "（安装）")}
          />
        </Card>

        <Card
          title={t("Active devices over time", "活跃设备走势")}
          source="play"
          info={t("Active devices reported by Google Play for each day.", "Google Play 每日报告的活跃设备数。")}
        >
          <AreaChart
            points={rows.map((x) => ({ x: x.date.slice(5), y: x.active_devices, label: x.date }))}
            color="var(--src-play)"
            height={220}
            zeroBased={false}
          />
          <DataTable
            columns={[t("Date", "日期"), t("Active devices", "活跃设备"), t("Installs", "安装"), t("Uninstalls", "卸载"), t("Upgrades", "升级")]}
            rows={rows
              .slice()
              .reverse()
              .slice(0, 120)
              .map((x) => [
                x.date,
                fmt(x.active_devices),
                fmt(x.installs),
                fmt(x.uninstalls),
                fmt(x.upgrades),
              ])}
          />
        </Card>
      </div>

      <Card
        title={uninstallUsable ? t("Installs and uninstalls", "安装与卸载") : t("Daily installs", "每日安装")}
        source="play"
        info={
          uninstallUsable
            ? t("Compare install and uninstall trends around release dates.", "对比发版前后的安装与卸载走势。")
            : t("Uninstalls are zero or missing throughout this period. Retention cannot be inferred from these figures.", "所选时段的卸载数均为零或缺失，无法据此推算留存率。")
        }
      >
        {uninstallUsable && (
          <div className="legend">
            <span className="item">
              <span className="swatch" style={{ background: "var(--src-play)" }} />
              {t("Installs", "安装")}
            </span>
            <span className="item">
              <span className="swatch" style={{ background: "var(--series-2)" }} />
              {t("Uninstalls", "卸载")}
            </span>
          </div>
        )}
        <AreaChart
          points={rows.slice(-120).map((x) => ({ x: x.date.slice(5), y: x.installs, label: x.date }))}
          color="var(--src-play)"
          height={200}
          overlay={
            uninstallUsable
              ? {
                  label: t("Uninstalls", "卸载"),
                  points: rows
                    .slice(-120)
                    .map((x) => ({ x: x.date.slice(5), y: x.uninstalls, label: x.date })),
                }
              : undefined
          }
        />
      </Card>
    </>
  );
}
