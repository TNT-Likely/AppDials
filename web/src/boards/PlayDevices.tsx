import { BarsH, regionLabel, StackedArea } from "../components/charts";
import { Card, DataTable, KpiRow, PlatformSubNav } from "../components/ui";
import { fmt, useMetrics } from "../data";
import { displayText, t } from "../i18n";

/** API level → 大版本名。Play 的 installs 报告给的是数字，crashes 报告给的是名字。 */
const ANDROID_NAMES: Record<string, string> = {
  "37": "Android 17", "36": "Android 16", "35": "Android 15", "34": "Android 14",
  "33": "Android 13", "32": "Android 12L", "31": "Android 12", "30": "Android 11",
  "29": "Android 10", "28": "Android 9", "27": "Android 8.1", "26": "Android 8",
  "25": "Android 7.1", "24": "Android 7", "23": "Android 6",
};
function osLabel(api: string) {
  if (!Number.isInteger(Number(api)) || Number(api) < 1) return t("Unknown", "未知");
  return ANDROID_NAMES[api] ? `${ANDROID_NAMES[api]} (API ${api})` : `API ${api}`;
}

export default function PlayDevices() {
  const d = useMetrics();
  const q = d.app.key ? `?app=${encodeURIComponent(d.app.key)}` : "";
  const dims = d.play_dimensions ?? {};
  const snapDate = d.play_dimension_date;
  const os = dims.os_version ?? [];
  const country = dims.country ?? [];
  const language = dims.language ?? [];
  const device = dims.device ?? [];
  const carrier = dims.carrier ?? [];
  const versions = d.play_version_adoption ?? [];
  const topVersions = d.play_version_top ?? [];

  const total = os.reduce((s, x) => s + x.value, 0);

  // Only devices reporting a valid API level count toward a proposed minimum.
  const known = os
    .map((x) => ({ api: Number(x.name), name: x.name, value: x.value }))
    .filter((x) => Number.isInteger(x.api) && x.api > 0 && x.value > 0)
    .sort((a, b) => a.api - b.api);
  const knownTotal = known.reduce((s, x) => s + x.value, 0);
  let run = 0;
  const cutoff = known.map((x) => {
    const below = run;
    run += x.value;
    return { ...x, below, belowPct: knownTotal ? (below / knownTotal) * 100 : 0 };
  });
  const unknown = total - knownTotal;

  const oldestActive = known[0]?.api ?? null;
  const modern = known.filter((x) => x.api >= 35).reduce((s, x) => s + x.value, 0);

  // 版本渗透：5 段（top4 + 其他），版本号从新到旧、新版贴基线。
  // 颜色方向刻意是「越新越深」：深色带从底部往上长 = 新版在铺开，不看图例也读得出方向。
  const bandOrder = [...topVersions].sort((a, b) => Number(b) - Number(a)).slice(0, 4);
  const other = t("Other", "其他");
  const stackOrder = [...bandOrder, other];
  // 4 个版本走色阶（越新越深），「其他」走中性灰——它是兜底聚合，不属于这条有序序列
  const stackColors = [
    ...["--seq-play-5", "--seq-play-4", "--seq-play-3", "--seq-play-2"]
      .slice(0, bandOrder.length)
      .map((v) => `var(${v})`),
    "var(--band-other)",
  ];

  const bandOf = (v: (typeof versions)[number]) => ({
    ...Object.fromEntries(bandOrder.map((k) => [k, v.series?.[k] ?? 0])),
    [other]: (v.other ?? 0) + topVersions.filter((k) => !bandOrder.includes(k))
      .reduce((s, k) => s + (v.series?.[k] ?? 0), 0),
  });

  // Start just before the first tracked release appears.
  const firstSeen = versions.findIndex((v) => bandOrder.some((k) => (v.series?.[k] ?? 0) > 0));
  const startAt = firstSeen < 0 ? Math.max(0, versions.length - 60) : Math.max(0, firstSeen - 10);
  const stackPoints = versions.slice(startAt).map((v) => ({ date: v.date, bands: bandOf(v) }));
  // app_version 维度是按活跃设备数降序的，取 at(-1) 拿到的是「设备最少的版本」
  // 而不是「版本号最小的」——尾巴长度必须自己算最小值
  const oldestVersion = (dims.app_version ?? [])
    .map((x) => Number(x.name))
    .filter((n) => Number.isInteger(n) && n > 0)
    .reduce((min, n) => Math.min(min, n), Infinity);
  const latestVersion = bandOrder[0];
  const latestRow = versions.at(-1);
  const latestTotal = latestRow
    ? Object.values(latestRow.series ?? {}).reduce((s, n) => s + n, 0) + (latestRow.other ?? 0)
    : 0;
  const latestShare =
    latestVersion && latestRow && latestTotal ? ((latestRow.series?.[latestVersion] ?? 0) / latestTotal) * 100 : null;

  return (
    <>
      <PlatformSubNav
        src="play"
        label={t("Google Play · Device data", "Google Play · 设备版本")}
        note={t(`Active device snapshot · ${snapDate ?? "—"}`, `活跃设备快照 · ${snapDate ?? "—"}`)}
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
            value: total || null,
            primary: true,
            note: snapDate ?? "—",
          },
          {
            label: "Android 15+",
            platform: "Android",
            value: total ? Number(((modern / total) * 100).toFixed(1)) : null,
            unit: "%",
            note: t(`${fmt(modern)} devices`, `${fmt(modern)} 台`),
          },
          {
            label: t("Oldest active OS", "最老活跃系统"),
            platform: "Android",
            value: oldestActive ? `API ${oldestActive}` : null,
            note: oldestActive ? osLabel(String(oldestActive)) : undefined,
          },
          {
            label: t(`Version ${latestVersion} share`, `版本 ${latestVersion} 渗透率`),
            platform: "Android",
            value: latestShare === null ? null : Number(latestShare.toFixed(1)),
            unit: "%",
            note: t("Share of active devices", "占活跃设备比例"),
          },
          {
            label: t("Active versions", "活跃版本数"),
            platform: "Android",
            value: (dims.app_version ?? []).length || null,
            note: Number.isFinite(oldestVersion)
              ? t(`Oldest version code · ${oldestVersion}`, `最早版本号 · ${oldestVersion}`)
              : undefined,
          },
        ]}
      />

      <div className="w-grid">
        <Card
          className="span-7"
          title={t("Version adoption", "版本渗透")}
          source="play"
          info={t(
            "Darker bands show newer versions. Other combines the remaining versions.",
            "颜色越深，版本越新。其余版本合并为其他。",
          )}
        >
          <StackedArea points={stackPoints} order={stackOrder} colors={stackColors} height={250} />
        </Card>

        <Card
          className="span-5"
          title={t("Minimum Android version coverage", "最低系统版本覆盖情况")}
          source="play"
          info={t(
            `Devices below each API level would be excluded by that minSdk. Devices with an unknown OS are excluded from this calculation (${fmt(unknown)}).`,
            `若将 minSdk 设为对应 API 级别，低于该版本的设备将无法安装。系统未知的 ${fmt(unknown)} 台设备不参与计算。`,
          )}
        >
          <DataTable
            open
            columns={[t("OS version", "系统版本"), t("Active devices", "活跃设备"), t("Share of known devices", "占已知"), t("Below", "低于此版"), t("Loss", "抬到此档损失")]}
            rows={cutoff.map((c) => [
              osLabel(c.name),
              fmt(c.value),
              `${knownTotal ? ((c.value / knownTotal) * 100).toFixed(1) : 0}%`,
              fmt(c.below),
              `${c.belowPct.toFixed(1)}%`,
            ])}
          />
        </Card>
      </div>

      <div className="grid2">
        <Card
          title={t("OS distribution", "系统版本分布")}
          source="play"
        >
          <BarsH
            items={os.map((x) => ({ name: osLabel(x.name), value: x.value }))}
            color="var(--src-play)"
            suffix={t(" devices", " 台")}
          />
        </Card>

        <Card
          title={t("Country / region", "国家 / 地区")}
          source="play"
          info={t("Based on the country or region of the Play account.", "按 Play 账号所在国家或地区统计。")}
        >
          <BarsH items={country.slice(0, 12).map((x) => ({ ...x, name: regionLabel(x.name) }))} color="var(--src-play)" suffix={t(" devices", " 台")} />
        </Card>
      </div>

      <div className="grid3">
        <Card
          title={t("Device language", "系统语言")}
          source="play"
        >
          <BarsH
            items={language.slice(0, 10).map((x) => ({ ...x, name: displayText(x.name) }))}
            color="var(--series-3)"
            suffix={t(" devices", " 台")}
          />
        </Card>

        <Card
          title={t("Carrier", "运营商")}
          source="play"
        >
          <BarsH items={carrier.slice(0, 8).map((x) => ({ ...x, name: displayText(x.name) }))} color="var(--series-3)" suffix={t(" devices", " 台")} />
        </Card>

        <Card
          title={t("Device models", "设备机型")}
          source="play"
          info={t(
            "Play reports device codenames. Devices without a model code are excluded.",
            "Play 按厂商机型代号统计，图表仅展示有代号的设备。",
          )}
        >
          <BarsH
            items={device.filter((x) => x.name.toLowerCase() !== "unknown" && x.name !== "未知").slice(0, 12)}
            color="var(--src-play)"
            suffix={t(" devices", " 台")}
          />
        </Card>
      </div>
    </>
  );
}
