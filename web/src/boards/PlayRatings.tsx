import { AreaChart, BarsH, regionLabel } from "../components/charts";
import { Card, DataTable, KpiRow, PlatformSubNav } from "../components/ui";
import { fmt, useMetrics } from "../data";
import { displayText, isEnglish, t } from "../i18n";

export default function PlayRatings() {
  const d = useMetrics();
  const q = d.app.key ? `?app=${encodeURIComponent(d.app.key)}` : "";
  const rows = (d.play_ratings_daily ?? []).filter((x) => x.total_avg || x.daily_avg);
  const zh = d.ratings?.play?.["zh-CN"];
  const en = d.ratings?.play?.["en-US"];
  const latest = rows.at(-1);
  const rated = rows.filter((x) => x.daily_avg);

  const primary = isEnglish ? en : zh;
  const fallback = isEnglish ? zh : en;
  const dist = primary?.star_distribution ?? fallback?.star_distribution;
  const bars = dist
    ? [5, 4, 3, 2, 1].map((s) => ({ name: t(`${s} ★`, `${s} 星`), value: dist[String(s)] ?? 0 }))
    : [];

  const hasReviews = (d.play_reviews?.total ?? 0) > 0;
  const hasSegments = Object.keys(d.play_rating_dims ?? {}).length > 0;

  return (
    <>
      <PlatformSubNav
        src="play"
        label={t("Google Play · Ratings", "Google Play · 评分")}
        note={t("Daily averages come from bulk reports and star counts from the public store listing.", "累计均分来自批量报告的日序列；星级分布来自商店公开页。")}
        items={[
          { to: `/play-stability${q}`, label: t("Stability", "稳定性") },
          { to: `/play-ratings${q}`, label: t("Ratings", "评分") },
        ]}
      />

      <KpiRow
        tiles={[
          {
            label: t("Cumulative rating", "累计均分"),
            platform: "Android",
            value: latest?.total_avg ? Number(latest.total_avg.toFixed(2)) : (primary?.rating ?? fallback?.rating ?? null),
            unit: "★",
            primary: true,
            spark: rows.slice(-60).map((x) => x.total_avg ?? 0).filter(Boolean),
            note: latest?.total_avg ? t(`As of ${latest.date}`, `截至 ${latest.date}`) : t("Store listing", "商店页"),
          },
          ...[
            { label: t("English listing", "商店页评分（英文）"), listing: en },
            { label: t("Chinese listing", "商店页评分（中文）"), listing: zh },
          ].map(({ label, listing }) => ({
            label,
            platform: "Android",
            value: listing?.rating ?? null,
            unit: "★",
            note: listing?.ratings_total != null
              ? t(`${fmt(listing.ratings_total)} ratings`, `${fmt(listing.ratings_total)} 个评分`)
              : undefined,
          })),
          { label: t("Days with ratings", "有评分的天数"), platform: "Android", value: rated.length || null,
            note: t(`${rows.length} days on record`, `共 ${rows.length} 天记录`) },
        ]}
      />

      <div className="w-grid">
        <Card
          className="span-7"
          title={t("Cumulative rating over time", "累计均分走势")}
          source="play"
          info={t("The cumulative average includes all ratings received through each date.", "累计均分包括截至当日收到的全部评分。")}
        >
          <AreaChart
            points={rows
              .filter((x) => x.total_avg)
              .map((x) => ({ x: x.date.slice(5), y: x.total_avg as number, label: x.date }))}
            color="var(--src-play)"
            height={200}
            zeroBased={false}
            yFmt={(v) => v.toFixed(2)}
          />
          <DataTable
            columns={[t("Date", "日期"), t("Daily average", "当日均分"), t("Cumulative rating", "累计均分")]}
            rows={rows
              .slice()
              .reverse()
              .slice(0, 120)
              .map((x) => [
                x.date,
                x.daily_avg ? x.daily_avg.toFixed(2) : t("No ratings", "（当日无评分）"),
                x.total_avg ? x.total_avg.toFixed(3) : "—",
              ])}
          />
        </Card>

        <Card
          className="span-5"
          title={t("Star distribution", "星级分布")}
          source="play"
          info={t("Daily snapshots from the public Play Store listing.", "商店页公开数据，每天留一份历史快照。")}
        >
          <BarsH items={bars} color="var(--src-play)" suffix={t("", " 条")} />
        </Card>
      </div>

      {(hasReviews || hasSegments) && (
        <div className={hasReviews && hasSegments ? "w-grid" : undefined}>
          {hasReviews && (
            <Card
              className={hasSegments ? "span-7" : undefined}
              title={t("Reviews", "评论原文")}
              source="play"
              info={t("Reviews from the monthly Google Cloud Storage export.", "来自 Google Cloud Storage 月度导出的评论。")}
            >
              <p className="hint">
                {t("Total", "合计")} <b>{fmt(d.play_reviews.total)}</b> · {t("Replied", "已回复")} <b>{fmt(d.play_reviews.responded)}</b> ·{" "}
                {t("≤2 stars", "≤2 星")} <b>{fmt(d.play_reviews.low)}</b>
              </p>
              <DataTable
                columns={[t("Submitted", "提交日"), t("Rating", "星级"), t("Version", "版本"), t("Language", "语言"), t("Review", "内容"), t("Reply", "回复")]}
                open
                rows={(d.play_reviews.items ?? []).slice(0, 30).map((r) => [
                  r.submitted,
                  "★".repeat(r.rating ?? 0) || "—",
                  r.app_version || "—",
                  r.reviewer_language || "—",
                  r.text || t("Rating only", "（只打分，无文字）"),
                  r.responded ? t("Replied", "已回复") : "",
                ])}
              />
            </Card>
          )}

          {hasSegments && (
            <Card
              className={hasReviews ? "span-5" : undefined}
              title={t("Ratings by segment", "分组评分")}
              source="play"
              info={t(
                "Google reports averages for each segment. Days reported counts days with data, regardless of rating volume.",
                "Google 仅提供各分组的均分。“出现天数”统计该分组有数据的天数，无法据此推算评分条数。",
              )}
            >
              {Object.entries(d.play_rating_dims ?? {}).map(([dim, dimRows]) => (
                <div key={dim}>
                  <h4 className="sub">{DIM_LABEL[dim] ?? dim}</h4>
                  <DataTable
                    columns={[DIM_LABEL[dim] ?? dim, t("Cumulative rating", "累计均分"), t("Days reported", "出现天数")]}
                    rows={dimRows.map((r) => [
                      dim === "country" ? regionLabel(r.name) : displayText(r.name),
                      r.avg.toFixed(2),
                      fmt(r.days),
                    ])}
                  />
                </div>
              ))}
            </Card>
          )}
        </div>
      )}
    </>
  );
}

const DIM_LABEL: Record<string, string> = {
  app_version: t("Version code", "版本号"), device: t("Device", "机型"), language: t("Language", "语言"),
  country: t("Country / region", "国家 / 地区"), os_version: t("OS version", "系统版本"),
};
