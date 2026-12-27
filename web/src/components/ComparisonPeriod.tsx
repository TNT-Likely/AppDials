import { useState } from "react";
import { t } from "../i18n";
import { DateField } from "./controls";
import "./commerce.css";

const DAY = 86_400_000;
const offset = (day: string, days: number) =>
  new Date(Date.parse(day) + days * DAY).toISOString().slice(0, 10);

export function useComparisonPeriod(rows: { date: string }[]) {
  const today = new Date().toISOString().slice(0, 10);
  const latest = rows.at(-1)?.date ?? today;
  const earliest = rows[0]?.date ?? latest;
  const min = earliest < offset(latest, -89) ? earliest : offset(latest, -89);
  const max = latest > today ? latest : today;
  const [{ start, end }, setRange] = useState(() => ({ start: offset(latest, -29), end: latest }));
  const length = (Date.parse(end) - Date.parse(start)) / DAY + 1;
  const current = Array.from({ length }, (_, i) => offset(start, i));
  const previous = Array.from({ length }, (_, i) => offset(start, i - length));
  const controls = (
    <div className="commerce-period">
      <div className="period-picker" role="group" aria-label={t("Date range", "日期范围")}>
        {[7, 30, 90].map(size => (
          <button key={size} type="button" aria-pressed={end === latest && length === size}
            onClick={() => setRange({ start: offset(latest, 1 - size), end: latest })}>
            {size}{t("D", " 天")}
          </button>
        ))}
      </div>
      <div className="commerce-dates">
        <DateField aria-label={t("Start date", "开始日期")} min={min} max={end} value={start}
          onChange={date => { if (date >= min && date <= end) setRange({ start: date, end }); }} />
        <span aria-hidden="true">–</span>
        <DateField aria-label={t("End date", "结束日期")} min={start} max={max} value={end}
          onChange={date => { if (date >= start && date <= max) setRange({ start, end: date }); }} />
      </div>
    </div>
  );
  return { start, end, current, previous, controls };
}

export function Coverage({ previous, covered, prior, final = false }: {
  previous: string[]; covered: number; prior: number; final?: boolean;
}) {
  const days = previous.length;
  const complete = covered === days && prior === days;
  return (
    <p className="commerce-coverage">
      <span>{final ? t("Final reports", "已确认报表") : t("Reports", "已收报表")} {covered}/{days}</span>
      <span>{t("Previous", "上期")} {previous[0]} – {previous.at(-1)} · {prior}/{days}</span>
      {!complete && <span className="incomplete">
        {t("Showing available totals. Changes need two complete periods.", "显示已有数据，两期齐全后显示变化。")}
      </span>}
    </p>
  );
}
