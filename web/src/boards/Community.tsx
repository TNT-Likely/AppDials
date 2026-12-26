import { AreaChart, BarsH } from "../components/charts";
import { Card, DataTable, KpiRow, SourceBanner } from "../components/ui";
import { fmt, useMetrics } from "../data";
import { t } from "../i18n";

export default function Community() {
  const d = useMetrics();
  const MAIN = d.app?.main_repo ?? "";
  const repos = Object.entries(d.github?.latest ?? {});
  const main = d.github?.latest?.[MAIN];
  const history = d.github?.stars_history ?? [];
  const starHist = d.star_history?.series ?? [];
  const lifetimeRaw = (d.kpi ?? []).find((k) => k.label === "累计首次下载")?.value ?? null;
  const lifetimeIos = typeof lifetimeRaw === "number" ? lifetimeRaw : null; // 安装量档位是字符串，除法前过滤掉

  const byTag = Object.entries(main?.release_downloads_by_tag ?? {})
    .map(([name, value]) => ({ name, value }))
    .sort((a, b) => b.value - a.value)
    .slice(0, 12);

  return (
    <>
      <SourceBanner src="github" label="GitHub" note={t("Repository activity and release asset downloads.", "仓库动态和版本附件下载量。")} />

      <KpiRow
        tiles={[
          { label: t("Stars", "Star"), value: main?.stars ?? null, note: MAIN },
          { label: t("Forks", "Fork"), value: main?.forks ?? null },
          { label: t("Open issues", "未关闭 issue"), value: main?.open_issues ?? null },
          {
            label: t("Release downloads", "Release 累计下载"),
            value: main?.release_downloads_total ?? null,
            note:
              main?.release_downloads_total && lifetimeIos
                ? t(`${(main.release_downloads_total / lifetimeIos).toFixed(1)}× first-time iOS downloads`,
                    `约为 iOS 首次下载的 ${(main.release_downloads_total / lifetimeIos).toFixed(1)} 倍`)
                : t("All release assets", "全部版本附件"),
          },
          { label: t("Releases", "发布版本数"), value: main?.release_count ?? null },
        ]}
      />

      {starHist.length >= 2 ? (
        <Card
          title={t("Stars over time", "Star 走势（建仓至今）")}
          source="github"
          hint={t(
            `Weekly estimates from stargazer timestamps. Recorded events: ${fmt(d.star_history.events_total)}. Current stars: ${fmt(d.star_history.net_stars_now)}. Removed stars and changes during collection can affect the total.`,
            `根据加星时间按周统计，累计 ${fmt(d.star_history.events_total)} 次。取消加星和采集期间的变动可能产生差异，当前为 ${fmt(d.star_history.net_stars_now)} 个 star。`,
          )}
        >
          <AreaChart
            points={starHist.map((h) => ({ x: h.date.slice(2, 7), y: h.stars, label: h.date }))}
          />
        </Card>
      ) : (
        <Card
          title={t("Stars over time", "Star 走势")}
          hint={
            history.length >= 2
              ? t("Based on daily snapshots.", "根据每日快照统计。")
              : t("Collect snapshots on two different days to see the trend.", "采集至少两个不同日期的快照后即可显示趋势。")
          }
        >
          <AreaChart
            points={history.map((h) => ({ x: h.date.slice(5), y: h.value, label: h.date }))}
            emptyText={t("Waiting for two daily snapshots.", "Star 走势需要至少两天的快照")}
          />
          <DataTable
            columns={[t("Date", "日期"), t("Total stars", "Star 合计")]}
            rows={history.slice().reverse().map((h) => [h.date, fmt(h.value)])}
          />
        </Card>
      )}

      <Card title={t("Repositories", "各仓库")} hint={t("Repositories linked to this app.", "当前应用绑定的仓库。")}>
        <div className="repo-list">
          {repos.map(([name, r]) => (
            <div className="repo" key={name}>
              <span className="n">{name}</span>
              <span className="s">
                <span>★ {fmt(r.stars)}</span>
                <span>{t("Forks", "Fork")} {fmt(r.forks)}</span>
                <span>{t("Open issues", "未关闭 issue")} {fmt(r.open_issues)}</span>
                <span>{t("Release downloads", "版本下载")} {fmt(r.release_downloads_total)}</span>
              </span>
            </div>
          ))}
        </div>
      </Card>

      {(d.purchases?.lifetime_purchases ?? 0) > 0 && (
        <Card
          title={t("In-app purchases · iOS", "iOS 应用内购买")}
          source="ios"
          hint={t("Lifetime purchases and proceeds after Apple's commission.", "累计内购及扣除苹果分成后的收入。")}
        >
          <p className="hint">
            {d.purchases.first_date && <>{t("Since ", "起始日期 ")}{d.purchases.first_date} · </>}
            {t("Purchases", "购买笔数")} <b>{fmt(d.purchases.lifetime_purchases)}</b> ·{" "}
            {t("Proceeds", "收入")} <b>${d.purchases.lifetime_proceeds_usd.toFixed(2)}</b> ·{" "}
            {t("Paying users", "付费用户")} <b>{fmt(d.purchases.lifetime_paying_users)}</b>
          </p>
          <DataTable
            columns={[t("Product", "商品"), t("Purchases", "笔数"), t("Proceeds (USD)", "到手 USD")]}
            rows={(d.purchases.items ?? []).map((i) => [
              i.name, fmt(i.purchases), `$${i.proceeds_usd.toFixed(2)}`,
            ])}
          />
          {(d.purchases.methods ?? []).length > 0 && (
            <DataTable
              columns={[t("Payment method", "支付方式"), t("Purchases", "笔数")]}
              rows={(d.purchases.methods ?? []).map((m) => [m.name, fmt(m.purchases)])}
            />
          )}
        </Card>
      )}

      {byTag.length > 0 && (
        <Card title={t("Release downloads by tag", "各版本 Release 下载量")}
          hint={t("Top 12 tags by download count.", "按下载量排序的前 12 个标签。")}>
          <BarsH items={byTag} color="var(--series-3)" suffix={t("", " 次")} />
          <DataTable
            columns={[t("Version", "版本"), t("Downloads", "下载次数")]}
            rows={byTag.map((t) => [t.name, fmt(t.value)])}
          />
        </Card>
      )}
    </>
  );
}
