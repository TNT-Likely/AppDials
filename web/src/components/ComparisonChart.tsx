import { t } from "../i18n";
import { useId, useLayoutEffect, useRef, useState, type ReactNode } from "react";
import { fmt, round } from "../data";
import { niceTop, useWidth } from "./charts";
import { Icon } from "./Icon";

export type Sample = { date: string; value: number | null };

export function changePercent(value: number | null, previous: number | null) {
  return value !== null && previous ? (value / previous - 1) * 100 : null;
}

export function Delta({ value, points = false }: { value: number | null; points?: boolean }) {
  if (value === null) return <span className="unknown">—</span>;
  const magnitude = points ? `${fmt(round(Math.abs(value)))} pp` : `${Math.abs(value).toFixed(1)}%`;
  const arrow = value > 0 ? "↑" : value < 0 ? "↓" : "";
  return <span className={`change ${value < 0 ? "loss" : ""}`}>{arrow}{magnitude}</span>;
}

export function ComparisonBars({ current, previous }: { current: number | null; previous: number | null }) {
  if (current == null || previous == null || Math.min(current, previous) < 0) return null;
  const max = Math.max(1, current, previous);
  return (
    <span className="comparison-bars" aria-hidden="true">
      <i style={{ width: `${previous / max * 100}%` }} />
      <i style={{ width: `${current / max * 100}%` }} />
    </span>
  );
}

export function aggregate(rows: Sample[], average = false) {
  if (!rows.length) return null;
  let total = 0;
  for (const row of rows) {
    if (row.value == null) return null;
    total += row.value;
  }
  return average ? total / rows.length : total;
}

export function shortDate(date: string) {
  return date.slice(5).replace("-", ".");
}

function dateRange(rows: Sample[]) {
  if (!rows.length) return "—";
  if (rows.length === 1) return shortDate(rows[0].date);
  return `${shortDate(rows[0].date)} – ${shortDate(rows[rows.length - 1].date)}`;
}

function bins(current: Sample[], previous: Sample[], size: number, average: boolean) {
  const groups = [];
  for (let start = 0; start < Math.max(current.length, previous.length); start += size) {
    const now = current.slice(start, start + size);
    const prior = previous.slice(start, start + size);
    groups.push({
      start, now: dateRange(now), prior: dateRange(prior),
      value: aggregate(now, average), prev: aggregate(prior, average),
      date: now[0]?.date,
    });
  }
  return groups;
}

interface ComparisonProps {
  title: string;
  current: Sample[];
  previous: Sample[];
  note: ReactNode;
  unit?: string;
  average?: boolean;
  groupSize?: number;
  release?: boolean;
}

export function ComparisonChart({
  title, current, previous, note, unit = t("", "次"), average = false, groupSize = 1, release = false,
}: ComparisonProps) {
  const [compare, setCompare] = useState(true);
  const [daily, setDaily] = useState(false);
  const [hover, setHover] = useState<number | null>(null);
  const [selected, setSelected] = useState<number | null>(null);
  const [expanded, setExpanded] = useState(false);
  const [plot, width] = useWidth<HTMLDivElement>();
  const id = useId();
  const size = daily ? 1 : groupSize;
  const groups = bins(current, previous, size, average);
  const peak = groups.reduce((best, row, i) => (row.value ?? -1) > (groups[best].value ?? -1) ? i : best, 0);
  const focus = Math.min(hover ?? selected ?? peak, groups.length - 1);
  const point = groups[focus];
  const table = useRef<HTMLDivElement>(null);
  const tip = useRef<HTMLDivElement>(null);
  const before = release ? t(`${previous.length} days before`, `前 ${previous.length} 天`) : t("Previous", "上期");
  const after = release ? t(`${current.length} days after`, `后 ${current.length} 天`) : t("Current", "本期");
  const detailed = hover !== null || selected !== null;
  const max = Math.max(0, ...groups.map(g => Math.max(g.value ?? 0, compare ? g.prev ?? 0 : 0)));
  const high = Math.max(4, niceTop(max));
  const height = width > 1200 ? 306 : width > 900 ? 272 : width > 640 ? 236 : 200;
  const bottom = height - 26;
  const left = Math.max(27, fmt(high).length * 7 + 13);
  const step = (width - left - 4) / Math.max(1, groups.length);
  const barWidth = Math.max(1, Math.min(62, step * (groups.length < 16 ? .57 : .68)));
  const gap = Math.max(1, Math.ceil(46 / step));
  const x = (index: number) => left + (index + 0.5) * step;
  const y = (value: number) => bottom - (bottom - 47) * value / high;
  const stripe = Math.min(105, step * .95);
  const toggleDetails = () => {
    setSelected(null);
    setExpanded(!expanded);
  };
  const select = (index: number) => {
    setSelected(index);
    setExpanded(true);
  };

  useLayoutEffect(() => {
    const scroll = table.current;
    if (!scroll) return;
    const row = scroll.querySelector<HTMLElement>(".picked");
    scroll.scrollTop = row ? row.offsetTop - 70 : 0;
  }, [expanded, selected]);

  // 先量实际提示框宽度，再避开它覆盖范围内所有的柱子和对照点。
  useLayoutEffect(() => {
    const box = tip.current;
    if (!box) return;
    const start = Math.max(0, Math.min(width - box.offsetWidth, x(focus) - box.offsetWidth / 2));
    let ceiling = bottom;
    groups.forEach((row, index) => {
      if (x(index) < start - barWidth / 2 || x(index) > start + box.offsetWidth + barWidth / 2) return;
      ceiling = Math.min(ceiling, y(Math.max(row.value ?? 0, compare ? row.prev ?? 0 : 0)));
    });
    box.style.left = `${start}px`;
    box.style.top = `${Math.max(-7, ceiling - box.offsetHeight - 10)}px`;
  });

  if (!point) return null;
  const locate = (clientX: number) => {
    const px = clientX - (plot.current?.getBoundingClientRect().left ?? 0);
    return Math.max(0, Math.min(groups.length - 1, Math.floor((px - left) / step)));
  };
  const formatValue = (value: number | null) => value == null ? "—" : fmt(round(value)) + unit;
  const line = groups.map((row, i) => {
    if (row.prev == null) return "";
    const command = groups[i - 1]?.prev == null ? "M" : "L";
    return `${command}${x(i)} ${y(row.prev)}`;
  }).join(" ");
  const first = (release ? previous : current)[0]?.date;
  const last = current.at(-1)?.date;
  const heading = release || first?.slice(0, 4) !== last?.slice(0, 4)
    ? `${first} – ${last}` : `${first?.slice(0, 4)}.${dateRange(current)}`;
  const label = expanded ? t("Hide daily details", "收起每日明细") : t("Show daily details", "查看每日明细");
  return (
    <section className="card comparison-chart">
      <div className="panel-heading">
        <div className="chart-heading"><h2>{title}</h2><span>{heading}</span></div>
        <div className="chart-tools">
          {groupSize > 1 && (
            <button className="grain" aria-pressed={daily} title={t("Switch between daily and grouped data", "切换每日或分段数据")} onClick={() => {
              setDaily(!daily);
              setHover(null);
              setSelected(null);
              setExpanded(false);
            }}>
              {daily ? t("Daily", "每日") : size + t("-day ", " 天") + (average ? t("avg.", "日均") : t("totals", "汇总"))} <span>⇄</span>
            </button>
          )}
          <button className="icon-btn" aria-label={label} title={label} aria-expanded={expanded}
            onClick={toggleDetails}><Icon name={expanded ? "close" : "table"} size={15} /></button>
        </div>
      </div>
      <div className="comparison-plot" ref={plot} style={{ height }}>
        <svg width="100%" height={height} tabIndex={0} role="img"
          aria-label={t(`${title}, ${heading}. Use left and right arrows to explore, Enter for daily details.`, `${title}，${heading}。左右方向键查看，回车打开每日明细`)}
          onPointerMove={event => {
            if (event.pointerType !== "touch") setHover(locate(event.clientX));
          }}
          onPointerLeave={() => setHover(null)}
          onBlur={() => setHover(null)}
          onClick={event => select(locate(event.clientX))}
          onKeyDown={event => {
            if (event.key === "Escape") {
              setHover(null);
              setSelected(null);
              setExpanded(false);
            } else if (event.key === "ArrowLeft" || event.key === "ArrowRight") {
              event.preventDefault();
              const next = focus + (event.key === "ArrowLeft" ? -1 : 1);
              setHover(Math.max(0, Math.min(groups.length - 1, next)));
            } else if (event.key === "Enter" || event.key === " ") {
              event.preventDefault();
              select(focus);
            }
          }}>
          <defs>
            <linearGradient id={id + "solid"} x1="0" x2="0" y1="0" y2="1">
              <stop stopColor="var(--series-1)" />
              <stop offset="1" stopColor="var(--series-1)" stopOpacity=".08" />
            </linearGradient>
            <pattern id={id + "hatch"} width="4" height="4" patternUnits="userSpaceOnUse" patternTransform="rotate(45)">
              <rect width="1" height="4" fill="var(--surface)" opacity=".78" />
            </pattern>
          </defs>
          {Array.from({ length: 5 }, (_, i) => {
            const value = high * i / 4;
            return <g key={i}>
              <line x1={left} x2={width - 4} y1={y(value)} y2={y(value)} stroke="var(--grid)" />
              <text x={left - 9} y={y(value) + 4} textAnchor="end">{fmt(round(value))}</text>
            </g>;
          })}
          <rect x={x(focus) - stripe / 2} y={0} width={stripe} height={bottom} rx={stripe * .08}
            fill="var(--series-1)" opacity=".05" />
          {groups.map((row, i) => {
            const active = focus === i;
            const top = y(row.value ?? 0);
            const h = bottom - top;
            const radius = Math.min(5, barWidth * .17, h * .4);
            const shape = `M0 ${h} V${radius} Q0 0 ${radius} 0 H${barWidth - radius} Q${barWidth} 0 ${barWidth} ${radius} V${h} Z`;
            return <g key={row.start}>
              {h > 0 && (
                <g transform={`translate(${x(i) - barWidth / 2} ${top})`}>
                  <path d={shape} fill={`url(#${id}solid)`} opacity={active ? 1 : .46} />
                  {!active && <path d={shape} fill={`url(#${id}hatch)`} />}
                  {barWidth > 14 && <path d={`M${barWidth / 2 - 6} -4h12`} stroke="var(--series-1)"
                    strokeWidth="2.5" strokeLinecap="round" opacity={active ? 1 : .35} />}
                </g>
              )}
              {row.date && i % gap === 0 && (
                <text x={Math.min(width - 16, x(i))} y={height - 6} textAnchor="middle"
                  className={active ? "active" : ""}>{release ? `D+${i}` : shortDate(row.date)}</text>
              )}
            </g>;
          })}
          {compare && <>
            <path d={line} stroke="var(--ink)" fill="none" strokeWidth={groups.length > 32 ? 1.3 : 1.7} strokeLinejoin="round" />
            {groups.map((row, i) => row.prev !== null && (groups.length <= 16 || i === focus ||
              (groups[i - 1]?.prev == null && groups[i + 1]?.prev == null)) &&
              <circle key={i} cx={x(i)} cy={y(row.prev)} r={i === focus ? 4 : 2.5}
                fill="var(--ink)" stroke="var(--surface)" strokeWidth={1.2} />)}
          </>}
        </svg>
        <div className="comparison-tip" ref={tip} role="status">
          <div>
            <b>{point.now}</b><strong>{formatValue(point.value)}</strong>
            {compare && !!point.prev && point.value !== null && <Delta value={changePercent(point.value, point.prev)} />}
          </div>
          {compare && detailed && <small>{before} {point.prior}　{formatValue(point.prev)}</small>}
        </div>
      </div>
      <div className="chart-footer">
        <span>{note}</span>
        <div className="chart-keys">
          <span>{after}</span>
          <button aria-pressed={compare} onClick={() => setCompare(!compare)} title={t("Toggle the comparison line", "显示或隐藏对比曲线")}>{before}</button>
        </div>
      </div>
      {expanded && (
        <div className="daily-detail">
          <div className="panel-heading">
            <h3>{t("Daily details", "每日明细")}</h3>
            <button onClick={toggleDetails}>{t("Close", "收起")} <Icon name="close" size={13} /></button>
          </div>
          <div className="scroll-x" ref={table}>
            <table className="data">
              <thead><tr><th>{t("Date", "日期")}</th><th>{after}</th><th>{t("Prior date", "对比日")}</th><th>{before}</th><th>{t("Change", "变化")}</th></tr></thead>
              <tbody>
                {Array.from({ length: Math.max(current.length, previous.length) }, (_, i) => {
                  const now = current[i], prior = previous[i];
                  return <tr key={i} className={selected === Math.floor(i / size) ? "picked" : ""}>
                    <td>{now ? shortDate(now.date) : "—"}</td><td>{fmt(now?.value)}</td>
                    <td>{prior ? shortDate(prior.date) : "—"}</td><td>{fmt(prior?.value)}</td>
                    <td><Delta value={changePercent(now?.value ?? null, prior?.value ?? null)} /></td>
                  </tr>;
                })}
              </tbody>
            </table>
          </div>
        </div>
      )}
    </section>
  );
}
