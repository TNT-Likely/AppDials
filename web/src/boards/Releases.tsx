import { t } from "../i18n";
import { useSearchParams } from "react-router-dom";
import { Card, DataTable } from "../components/ui";
import { changePercent, ComparisonBars, ComparisonChart, Delta } from "../components/ComparisonChart";
import { fmt, useMetrics } from "../data";
import type { Feedback, ReleaseWindow } from "../types";

export function FeedbackList({ items }: { items: Feedback[] }) {
  return <div className="feedback-list">
    {items.map(r => (
      <details key={`${r.source}-${r.id}`}>
        <summary>
          <span className={`src-chip ${r.source}`}>{r.source === "ios" ? "iOS" : "Play"}</span>
          <span>{r.date} · {r.rating} {t("★", "星")} {r.version && `· ${r.version}`}</span>
          <b>{r.title || r.text?.slice(0, 80) || t("Rating only", "仅评分")}</b>
        </summary>
        <p>{r.text || t("No written review", "无文字评论")}</p>
        {r.device && <span className="hint">{r.device}</span>}
      </details>
    ))}
  </div>;
}

function display(value: number | null | undefined, unit = "") {
  return value == null ? "—" : fmt(value) + unit;
}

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
  const previous = versions[versions.indexOf(selected) + 1];
  const ios = source === "ios";
  const choose = (platform: string, version?: string) => {
    const q = new URLSearchParams(params);
    q.set("source", platform);
    if (version) q.set("version", version);
    else q.delete("version");
    setParams(q);
  };
  const measures: [keyof ReleaseWindow, string, string][] = [
    ["count", ios ? t("First downloads", "首次下载") : t("Device installs", "设备安装"), ""],
    ["conversion", ios ? t("Impressions to downloads", "展示 → 下载") : t("Visitors to acquisitions", "访客 → 获客"), "%"],
    ["updates", t("Updates", "更新次数"), ""],
  ];
  if (!ios) measures.push(["share", t("Version share at period end", "期末版本占比"), "%"], ["crashes", t("App-wide crashes", "同期全应用崩溃"), ""]);
  const change = (now: number | null, before: number | null, unit: string) => {
    if (now === null || before === null) return "—";
    const delta = Number((now - before).toFixed(2));
    return `${delta > 0 ? "+" : ""}${fmt(delta)}${unit ? " pp" : ""}`;
  };
  const { days, before, after } = selected;
  return <>
    <div className="release-toolbar">
      {sources.length > 1 && <div className="period-picker" role="group" aria-label={t("Platform", "版本平台")}>
        {sources.map(s => <button key={s} aria-pressed={s === source} onClick={() => choose(s)}>
          {s === "ios" ? "App Store" : "Google Play"}
        </button>)}
      </div>}
      <div className="period-picker recent-versions" role="group" aria-label={t("Recent releases", "最近版本")}>
        {versions.slice(0, 3).map(row => <button key={row.date + row.version}
          aria-pressed={row === selected} onClick={() => choose(source, row.version)}>{row.version}</button>)}
      </div>
      <select aria-label={t("Select release", "选择版本")} value={selected.version} onChange={e => choose(source, e.target.value)}>
        {versions.map(r => <option key={r.date + r.version} value={r.version}>
          {ios ? "iOS " : t("Play build ", "Play 代码 ")}{r.version} · {r.date}
        </option>)}
      </select>
    </div>
    <div className="stat-row">
      {measures.slice(0, 3).map(([key, label, unit]) => {
        const now = after[key], prior = before[key];
        const diff = unit && now !== null && prior !== null ? now - prior : changePercent(now, prior);
        return <section className="card" key={key}>
          <span>{label}</span>
          <div><strong>{display(now, unit)}</strong><Delta value={diff} points={unit === "%"} /></div>
        </section>;
      })}
    </div>
    <ComparisonChart key={source + selected.version} release
      title={`${ios ? "iOS" : "Play"} ${selected.version} · ${measures[0][1]}`}
      previous={days.slice(0, 7).map(day => ({ date: day.date, value: day.count }))}
      current={days.slice(7).map(day => ({ date: day.date, value: day.count }))}
      note={<>
        {ios ? t("Created", "版本创建") : t("First seen", "首次观测")} {selected.date} · {
          t(`Coverage ${before.coverage}/7 days before and ${after.coverage}/7 after`,
            `前 7 天覆盖 ${before.coverage}/7 · 后 7 天覆盖 ${after.coverage}/7`)}
      </>} />
    <section className="card">
      <h2>{t("Period comparison", "两期对比")}</h2>
      <p className="hint">
        {ios ? t("iOS uses the version creation date. Rollout can start later. ", "以 App Store 版本创建日为起点，实际放量可能更晚。") : t("Play starts on the first day we see active devices for a version. Its share uses all active devices on the same day. ", "以 Play 首次观测到该版本活跃设备的日期为起点，可能晚于上架日。版本占比按同日活跃设备计算。")}
        {selected.state && t(` Status · ${selected.state}. `, ` 状态 ${selected.state}。`)}
        {t("Updates and conversion cover the entire app. Incomplete metrics are left blank.", "更新次数和转化按全应用计算。数据未齐的指标留空。")}
      </p>
      {selected.overlaps.length > 0 && <div className="alert">
        {t(`Overlaps with ${selected.overlaps.join(", ")}. Nearby releases may affect these figures.`,
          `窗口与 ${selected.overlaps.join("、")} 重叠，变化可能受相邻版本影响。`)}
      </div>}
      <p className="hint">{t("7 days before", "前 7 天")} {days[0].date} {t("to", "至")} {days[6].date} {t("· Coverage", "· 覆盖")} {before.coverage}{t("/7 days", "/7 天")}
        <br />{t("7 days after", "后 7 天")} {days[7].date} {t("to", "至")} {days[13].date} {t("· Coverage", "· 覆盖")} {after.coverage}{t("/7 days", "/7 天")}</p>
      <div className="scroll-x">
        <table className="data">
          <thead><tr><th>{t("Metric", "指标")}</th><th>{t("7 days before", "前 7 天")}</th><th>{t("7 days after", "后 7 天")}</th><th className="bar-cell">{t("Period comparison", "两期对比")}</th><th>{t("Change", "变化")}</th>
            {previous && <th><button className="review-link" onClick={() => choose(source, previous.version)}>{t("Previous", "上一版")} {previous.version} {t("7 days after", "后 7 天")}</button></th>}
          </tr></thead>
          <tbody>{measures.map(([key, label, unit]) => (
            <tr key={key}>
              <td>{label}</td><td>{display(before[key], unit)}</td><td>{display(after[key], unit)}</td>
              <td className="bar-cell"><ComparisonBars current={after[key]} previous={before[key]} /></td>
              <td>{change(after[key], before[key], unit)}</td>
              {previous && <td>{display(previous.after[key], unit)}</td>}
            </tr>
          ))}</tbody>
        </table>
      </div>
    </section>
    <Card title={t("Daily breakdown", "逐日变化")} hint={t("The highlighted row marks the start of the release window. Conversion uses values from the same day.", "高亮行为观察起点。转化的分子和分母按当天同一窗口读取。")}>
      <div className="scroll-x">
        <table className="data">
          <thead><tr><th>{t("Date", "日期")}</th><th>{ios ? t("Downloads", "下载") : t("Installs", "安装")}</th><th>{t("Updates", "更新")}</th><th>{t("Conversion", "转化率")}</th>
            {!ios && <><th>{t("Version share", "版本占比")}</th><th>{t("Crashes", "崩溃")}</th></>}</tr></thead>
          <tbody>{days.map(day => (
            <tr key={day.date} className={day.date === selected.date ? "release-start" : ""}>
              <td>{day.date}</td><td>{fmt(day.count)}</td><td>{fmt(day.updates)}</td>
              <td>{day.denominator && day.numerator !== null
                ? display(Number((day.numerator / day.denominator * 100).toFixed(2)), "%") : "—"}</td>
              {!ios && <><td>{display(day.share, "%")}</td><td>{fmt(day.crashes)}</td></>}
            </tr>
          ))}</tbody>
        </table>
      </div>
    </Card>
    {!ios && (
      <Card title={t("Crash breakdown · 7 days after", "后 7 天崩溃分布")} hint={t("Each breakdown covers the whole app. Device, OS and build totals are independent.", "各维度按全应用分别统计。机型、系统与版本代码各自独立，无法交叉归因。")}>
        {Object.entries({ app_version: t("Build", "版本代码"), device: t("Device", "机型"), os_version: t("System", "系统") }).map(([key, label]) =>
          <DataTable key={key} open columns={[label, t("Crashes", "崩溃次数")]} rows={selected.breakdown[key] ?? []} />)}
        {!Object.values(selected.breakdown).some(items => items.length) && <p className="empty">{t("No crash details for this period.", "暂无该窗口的崩溃明细。")}</p>}
      </Card>
    )}
    <Card title={t(`Low ratings · ${selected.reviews.length}`, `同期低分评论 · ${selected.reviews.length}`)} hint={t("One- and two-star reviews within seven days on either side. Reviews without a build number are grouped by submission date.", "覆盖前后各 7 天。缺少版本代码的评论按提交日期列出，点开可读原文。")}>
      {selected.reviews.length ? <FeedbackList items={selected.reviews} /> : <p className="empty">{t("No one- or two-star reviews in this period.", "该窗口暂无一至二星评论。")}</p>}
    </Card>
  </>;
}
