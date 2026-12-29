import { t } from "../i18n";
import { useState } from "react";
import { Link } from "react-router-dom";
import { get } from "../api";
import type { PendingReview } from "../types";
import { BarsH } from "../components/charts";
import { StaleOverlay } from "../components/Loading";
import { Card, DataTable, KpiRow, PlatformSubNav } from "../components/ui";
import { fmt, round, useMetrics } from "../data";

const PAGE_SIZE = 20;

export default function Reputation() {
  const d = useMetrics();
  const q = d.app.key ? `?app=${encodeURIComponent(d.app.key)}` : "";
  const byCountry = d.ratings?.by_country?.[d.app?.key ?? ""] ?? {};
  const pending = d.reviews?.pending ?? [];
  const [page, setPage] = useState({
    offset: 0, items: pending, total: d.reviews?.pending_count ?? pending.length,
  });
  const [loading, setLoading] = useState(false);
  const [pageError, setPageError] = useState("");

  async function showPage(offset: number) {
    if (loading) return;
    const query = new URLSearchParams({ app: d.app.key ?? "", offset: String(offset), limit: String(PAGE_SIZE) });
    setLoading(true);
    setPageError("");
    try {
      const path = "/api/boards/reputation/pending";
      let result = await get<{ items: PendingReview[]; total: number }>(`${path}?${query}`);
      if (offset && !result.items.length) {
        offset = 0;
        query.set("offset", "0");
        result = await get(`${path}?${query}`);
      }
      setPage({ offset, ...result });
    } catch (error) {
      setPageError(error instanceof Error ? error.message : String(error));
    } finally {
      setLoading(false);
    }
  }
  const byRating = d.reviews?.by_rating ?? {};
  const g = d.ratings_global;
  const hasStorefronts = Boolean(g && g.top.length > 0);

  const iosDist = Object.keys(byRating).length
    ? [5, 4, 3, 2, 1].map((s) => ({ name: t(`${s} ★`, `${s} 星`), value: byRating[String(s)] ?? 0 }))
    : [];

  const countryRows = Object.entries(byCountry)
    .filter(([, v]) => v.count)
    .sort((a, b) => (b[1].count ?? 0) - (a[1].count ?? 0));
  const primaryCode = countryRows[0]?.[0].toUpperCase();
  const primary = countryRows[0]?.[1];
  const ratingCount = (count: number | null | undefined) => t(`${fmt(count)} ratings`, `${fmt(count)} 个评分`);

  return (
    <>
      <PlatformSubNav
        src="ios"
        label="App Store Connect · iOS"
        note={t("Ratings by storefront and written reviews awaiting a reply.", "各地区商店评分与待回复评论。")}
        items={[
          { to: `/reputation${q}`, label: t("Ratings & reviews", "评分评论") },
          { to: `/devices${q}`, label: t("Devices", "设备版本") },
        ]}
      />

      <KpiRow
        tiles={[
          {
            label: t("Global rating", "全球评分"),
            platform: "iOS",
            value: g?.weighted_avg ?? null,
            unit: "★",
            primary: true,
            note: t(
              `${fmt(g?.total_count)} ratings · ${g?.stores_rated ?? 0} storefronts`,
              `${fmt(g?.total_count)} 个评分 · ${g?.stores_rated ?? 0} 个商店加权`,
            ),
          },
          {
            label: primaryCode ? t(`Rating · ${primaryCode}`, `评分 · ${primaryCode}`) : t("Baseline rating", "基线评分"),
            platform: "iOS",
            value: primary ? round(primary.avg) : d.ratings?.baseline?.avg ?? null,
            unit: "★",
            note: ratingCount(primary?.count ?? d.ratings?.baseline?.count),
          },
          {
            label: t(`Current version · ${primaryCode}`, `当前版本评分 · ${primaryCode}`),
            platform: "iOS",
            value: round(primary?.avg_current_version),
            unit: "★",
            note: [ratingCount(primary?.count_current_version), primary?.version].filter(Boolean).join(" · "),
          },
          { label: t("Reviews", "评论总数"), platform: "iOS", value: d.reviews?.total ?? null, note: t("All territories", "全部地区") },
          {
            label: t("Awaiting reply", "待回复"),
            platform: "iOS",
            value: page.total,
            note: d.reviews?.ignored
              ? t(`${d.reviews.ignored} ignored`, `另有 ${d.reviews.ignored} 条已忽略`)
              : t("3 stars or fewer", "3 星及以下"),
          },
        ]}
      />

      <div className={hasStorefronts ? "w-grid" : undefined}>
        <Card
          className={hasStorefronts ? "span-7" : undefined}
          title={t("Reviews awaiting a reply", "待回复评论")}
          source="ios"
          info={t("Reviews with 3 stars or fewer that have yet to receive a reply.", "尚未收到开发者回复的 3 星及以下评论。")}
          action={
            <Link className="review-link" to={`/inbox${q}`}>
              {t("Reply in inbox →", "去收件箱回复 →")}
            </Link>
          }
        >
          <StaleOverlay loading={loading}>
            {page.items.length === 0 ? (
              <p className="empty">
                {d.reviews?.source === "api"
                  ? t("No reviews awaiting a reply.", "暂无待回复的低星评论。")
                  : t("Connect the App Store Connect API to sync reviews.", "配置 App Store Connect API 后自动同步评论。")}
              </p>
            ) : (
              page.items.map((r, i) => (
                <div className="review" key={r.id ?? i}>
                  <div className="r-head">
                    <span className="stars">
                      {"★".repeat(r.rating ?? 0)}
                      {"☆".repeat(5 - (r.rating ?? 0))}
                    </span>
                    <span className="r-title">{r.title || t("Untitled", "(无标题)")}</span>
                    <span className="r-meta">
                      {(r.created ?? "").slice(0, 10)} · {r.territory ?? ""}
                    </span>
                  </div>
                  <div className="r-body">{r.body}</div>
                </div>
              ))
            )}
            {pageError && <p className="alert critical" role="alert">{pageError}</p>}
            {page.total > PAGE_SIZE && <div className="release-toolbar">
              <button className="btn" disabled={loading || page.offset === 0}
                onClick={() => void showPage(Math.max(0, page.offset - PAGE_SIZE))}>{t("Previous", "上一页")}</button>
              <span aria-live="polite">{page.offset + 1}–{page.offset + page.items.length} / {page.total}</span>
              <button className="btn" disabled={loading || page.offset + PAGE_SIZE >= page.total}
                onClick={() => void showPage(page.offset + PAGE_SIZE)}>{t("Next", "下一页")}</button>
            </div>}
          </StaleOverlay>
        </Card>

        {hasStorefronts && g && (
          <Card
            className="span-5"
            title={t("Ratings by storefront", "各商店评分构成")}
            source="ios"
            info={t(
              `The global average is weighted by rating count. ${g.stores_rated} of ${g.stores_checked} storefronts have ratings.`,
              `全球平均分按评分数加权。已查 ${g.stores_checked} 个商店，其中 ${g.stores_rated} 个有评分。`,
            )}
          >
            <div className="hbars">
              <div className="hbar plat-row plat-head">
                <span>{t("Storefront", "商店")}</span>
                <span>{t("Average", "平均分")}</span>
                <span>{t("Ratings", "评分数")}</span>
                <span>{t("Global share", "占全球")}</span>
              </div>
              {g.top.map((s) => (
                <div className="hbar plat-row" key={s.code}>
                  <span className="hb-name">{s.code}</span>
                  <span className="plat-cell">{s.avg} ★</span>
                  <span className="plat-cell">{fmt(s.count)}</span>
                  <span className="plat-note">
                    {g.total_count ? ((s.count / g.total_count) * 100).toFixed(1) : "—"}%
                  </span>
                </div>
              ))}
            </div>
          </Card>
        )}
      </div>

      <div className="grid2">
        <Card title={t("Review ratings", "评论星级分布")} source="ios" info={t("Only written reviews are included.", "仅统计有正文的评论。")}>
          <BarsH items={iosDist} suffix={t("", " 条")} />
        </Card>

        <Card title={t("Ratings by territory", "各地区评分数")} source="ios" info={t("Daily snapshots from the public iTunes Lookup API.", "来自 iTunes Lookup 公开接口的每日快照。")}>
          <BarsH
            items={countryRows.map(([code, v]) => ({ name: code.toUpperCase(), value: v.count ?? 0 }))}
            suffix={t("", " 个")}
          />
          <DataTable
            columns={[t("Storefront", "商店"), t("Average", "平均分"), t("Ratings", "评分数"), t("Current version", "当前版本分")]}
            rows={countryRows.map(([code, v]) => [
              code.toUpperCase(),
              v.avg ? v.avg.toFixed(2) : "—",
              fmt(v.count),
              v.avg_current_version ? v.avg_current_version.toFixed(2) : "—",
            ])}
          />
        </Card>
      </div>
    </>
  );
}
