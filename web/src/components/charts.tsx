/* 图表基元。全部手写 SVG/HTML，零图表库依赖。
 *
 * 配色走 styles.css 里的 CSS 变量，浅深两套独立步进。
 * 改配色前先跑色板校验，不要凭眼睛调。
 */

import { useLayoutEffect, useRef, useState } from "react";
import { fmt } from "../data";
import { isEnglish, t } from "../i18n";

const regionNames: Record<string, string> = {
  未知: "Unknown", 其他: "Other", 中国: "China",
  中国大陆: "Mainland China", 美国: "United States", 香港: "Hong Kong", 台湾: "Taiwan", 澳门: "Macao",
  日本: "Japan", 韩国: "South Korea", 新加坡: "Singapore", 马来西亚: "Malaysia", 泰国: "Thailand",
  越南: "Vietnam", 菲律宾: "Philippines", 印尼: "Indonesia", 印度: "India", 巴基斯坦: "Pakistan",
  澳大利亚: "Australia", 新西兰: "New Zealand", 英国: "United Kingdom", 爱尔兰: "Ireland", 德国: "Germany",
  法国: "France", 意大利: "Italy", 西班牙: "Spain", 葡萄牙: "Portugal", 荷兰: "Netherlands",
  比利时: "Belgium", 瑞士: "Switzerland", 奥地利: "Austria", 瑞典: "Sweden", 挪威: "Norway",
  丹麦: "Denmark", 芬兰: "Finland", 波兰: "Poland", 捷克: "Czechia", 匈牙利: "Hungary",
  罗马尼亚: "Romania", 保加利亚: "Bulgaria", 希腊: "Greece", 土耳其: "Türkiye", 俄罗斯: "Russia",
  乌克兰: "Ukraine", 白俄罗斯: "Belarus", 哈萨克斯坦: "Kazakhstan", 乌兹别克斯坦: "Uzbekistan",
  加拿大: "Canada", 墨西哥: "Mexico", 巴西: "Brazil", 阿根廷: "Argentina", 智利: "Chile",
  哥伦比亚: "Colombia", 秘鲁: "Peru", 阿联酋: "United Arab Emirates", 沙特: "Saudi Arabia", 以色列: "Israel",
  埃及: "Egypt", 南非: "South Africa", 尼日利亚: "Nigeria", 肯尼亚: "Kenya", 摩洛哥: "Morocco",
};

// Some reports and older snapshots store localized labels instead of ISO codes.
export function regionLabel(name: string) {
  if (!isEnglish) return name;
  return regionNames[name] ?? name.replace(/^其他 (\d+) 个地区$/, "Other regions ($1)");
}

/** 量出容器实际像素宽，让 SVG 的 1 单位 = 1 像素。
 *
 * 页面不限最大宽度，如果还用固定 viewBox 靠等比缩放，超宽屏上 11px 的轴标签会被
 * 放大到 20px 以上，整张图变形。按实际宽度绘制则字号恒定，拉宽只是展开更多细节。
 */
export function useWidth<T extends HTMLElement>(fallback = 820) {
  const ref = useRef<T>(null);
  const [width, setWidth] = useState(fallback);
  useLayoutEffect(() => {
    const el = ref.current;
    if (!el) return;
    if (el.clientWidth > 0) setWidth(el.clientWidth);
    const ro = new ResizeObserver(([entry]) => {
      const w = Math.round(entry.contentRect.width);
      if (w > 0) setWidth(w);
    });
    ro.observe(el);
    return () => ro.disconnect();
  }, []);
  return [ref, width] as const;
}

/** 找一个"整"的 y 轴顶值，让 4 条网格线落在好看的数字上而不是 1,382 这种。 */
export function niceTop(max: number): number {
  if (!(max > 0)) return 1;
  const target = (max * 1.05) / 4;
  const base = Math.pow(10, Math.floor(Math.log10(target)));
  const steps = [1, 1.5, 2, 2.5, 3, 4, 5, 6, 8, 10].map((m) => m * base);
  return (steps.find((s) => s * 4 >= max * 1.02) ?? steps[steps.length - 1]) * 4;
}

/** KPI 磁贴里的迷你趋势线。看板每天看一次，"往哪走"比"是多少"更要紧。 */
export function Sparkline({ values, color = "var(--series-1)" }: { values: (number | null)[]; color?: string }) {
  if (values.length < 2) return null;
  const W = 200;
  const H = 30;
  const known = values.filter(v => v !== null);
  if (!known.length) return null;
  const max = Math.max(...known);
  const min = Math.min(...known);
  const span = max - min || 1;
  const sx = (i: number) => (i / (values.length - 1)) * W;
  const sy = (v: number) => H - 2 - ((v - min) / span) * (H - 6);
  const line = values.map((v, i) => {
    if (v === null) return "";
    return `${values[i - 1] == null ? "M" : "L"}${sx(i)},${sy(v)}`;
  }).join("");

  return (
    // 拉伸填满磁贴宽度；线宽用 non-scaling-stroke 保持恒定，不会被横向拉粗
    <svg className="spark" viewBox={`0 0 ${W} ${H}`} preserveAspectRatio="none" aria-hidden="true">
      {known.length === values.length
        ? <path d={`${line}L${W},${H}L0,${H}Z`} fill={color} opacity={0.1} />
        : values.map((v, i) => v !== null && <circle key={i} cx={sx(i)} cy={sy(v)} r={2} fill={color} />)}
      <path
        d={line}
        fill="none"
        stroke={color}
        strokeWidth={1.5}
        strokeLinejoin="round"
        vectorEffect="non-scaling-stroke"
      />
    </svg>
  );
}

export interface Point {
  x: string;
  y: number | null;
  label?: string;
  /** 估读值：图上画空心点，tooltip 里注明，不与实测值混为一谈 */
  estimated?: boolean;
}

export interface Marker {
  /** Match the point label, usually an ISO date. */
  at: string;
  text: string;
}

interface AreaChartProps {
  points: Point[];
  label?: string;
  height?: number;
  color?: string;
  yFmt?: (n: number) => string;
  emptyText?: string;
  /** 竖线标注，用来把发版之类的事件叠在曲线上 */
  markers?: Marker[];
  /** 叠加第二条线（如 7 日移动平均），点数可以和主序列不同长 */
  overlay?: { points: Point[]; label: string; color?: string };
  /**
   * y 轴是否从 0 起。流量类（下载、展示）必须从 0 起，否则会夸大波动；
   * 存量类（活跃设备）从 0 起则会把真实波动压成一条平线，要关掉。
   */
  zeroBased?: boolean;
}

export function AreaChart({
  points,
  label,
  height = 210,
  color = "var(--series-1)",
  yFmt = fmt,
  emptyText = t("Waiting for the first data points.", "等待首次采集数据。"),
  markers = [],
  zeroBased = true,
  overlay,
}: AreaChartProps) {
  const [wrapRef, W] = useWidth<HTMLDivElement>();
  const svgRef = useRef<SVGSVGElement>(null);
  const [hover, setHover] = useState<{ i: number; left: number; top: number } | null>(null);

  // Align the two series by date, including gaps and different start dates.
  const overlayByDate = new Map(overlay?.points.map(point => [point.label ?? point.x, point.y]));
  const values = points.map(point => point.y);
  const secondary = overlay ? points.map(point => overlayByDate.get(point.label ?? point.x) ?? null) : [];
  const allY = [...values, ...secondary].filter(value => value != null);
  if (!allY.length)
    return (
      <div className="chart" ref={wrapRef}>
        <p className="empty">{emptyText}</p>
      </div>
    );

  const H = Math.max(height, Math.min(310, Math.round(W * 0.23)));
  const dataMax = Math.max(...allY);
  const dataMin = Math.min(...allY);
  // 非零基时留出 15% 的余量，让曲线不贴边
  const pad15 = Math.max((dataMax - dataMin) * 0.15, 1);
  // 非零基时也不能跌破 0——活跃设备、安装量这类计数指标出现负刻度是明显的错
  const padded = Math.floor(dataMin - pad15);
  const min = zeroBased
    ? Math.min(0, dataMin)
    : dataMin >= 0
      ? Math.max(0, padded)
      : padded;
  const top = zeroBased ? niceTop(dataMax) : Math.ceil(dataMax + pad15);
  const ticks = [0, 1, 2, 3, 4].map(i => min + ((top - min) * i) / 4);
  const tickLabels = ticks.map(v => v === 0 ? "0" : yFmt(Math.round(v * 100) / 100));
  const pad = { t: 12, r: 14, b: 26, l: Math.max(46, ...tickLabels.map(text => 8 + text.length * 7)) };
  const sx = (i: number) =>
    pad.l +
    (points.length === 1
      ? (W - pad.l - pad.r) / 2
      : (i * (W - pad.l - pad.r)) / (points.length - 1));
  const sy = (v: number) =>
    H - pad.b - ((v - min) / (top - min)) * (H - pad.t - pad.b);
  const baseline = sy(zeroBased ? 0 : min);

  function series(data: (number | null)[], stroke: string, shaded: boolean) {
    const segments: { from: number; to: number; path: string }[] = [];
    data.forEach((value, i) => {
      if (value == null) return;
      const coordinates = `${sx(i)},${sy(value)}`;
      const current = segments.at(-1);
      if (current?.to === i - 1) {
        current.path += `L${coordinates}`;
        current.to = i;
      } else {
        segments.push({ from: i, to: i, path: `M${coordinates}` });
      }
    });
    return segments.map(({ from, to, path }) => from === to ? (
      <circle key={from} cx={sx(from)} cy={sy(data[from]!)} r={3} fill={stroke} />
    ) : (
      <g key={from}>
        {shaded && <path d={`${path}L${sx(to)},${baseline}L${sx(from)},${baseline}Z`} fill={stroke} opacity={0.12} />}
        <path d={path} fill="none" stroke={stroke} strokeWidth={2} strokeLinejoin="round" strokeLinecap="round" />
      </g>
    ));
  }
  // Space labels evenly, including both endpoints. A forced final tick can
  // otherwise sit on top of the preceding date for custom-length periods.
  const tickCount = Math.min(points.length, points.length <= 12 ? 12 : 7,
    Math.max(2, 1 + Math.floor((W - pad.l - pad.r) / 58)));
  const tickIndexes = Array.from({ length: tickCount }, (_, index) =>
    Math.round(index * (points.length - 1) / Math.max(1, tickCount - 1)));

  const onMove = (ev: React.PointerEvent<SVGSVGElement>) => {
    const svg = svgRef.current;
    if (!svg) return;
    const box = svg.getBoundingClientRect();
    const px = ev.clientX - box.left;
    let best = 0;
    let bestD = Infinity;
    points.forEach((_, i) => {
      const d = Math.abs(sx(i) - px);
      if (d < bestD) {
        bestD = d;
        best = i;
      }
    });
    const value = points[best].y;
    setHover({
      i: best,
      left: Math.min(Math.max(sx(best) - 40, 0), Math.max(W - (overlay && label ? 230 : 150), 0)),
      top: value == null ? pad.t : Math.max(0, sy(value) - (overlay && label ? 86 : 42)),
    });
  };

  const active = hover ? points[hover.i] : null;

  return (
    <div className="chart" ref={wrapRef}>
      <svg
        ref={svgRef}
        viewBox={`0 0 ${W} ${H}`}
        height={H}
        role="img"
        onPointerMove={onMove}
        onPointerLeave={() => setHover(null)}
      >
        {ticks.map((v, i) => (
          <g key={i}>
            <line x1={pad.l} x2={W - pad.r} y1={sy(v)} y2={sy(v)} stroke="var(--grid)" strokeWidth={1} />
            <text
              x={pad.l - 8}
              y={sy(v) + 4}
              textAnchor="end"
              fill="var(--ink-3)"
              fontSize={11}
              fontFamily="inherit"
            >
              {tickLabels[i]}
            </text>
          </g>
        ))}
        {zeroBased && min < 0 && (
          <line x1={pad.l} x2={W - pad.r} y1={baseline} y2={baseline} stroke="var(--axis)" />
        )}

        {/* 发版标注画在曲线下层，避免盖住数据 */}
        {markers.map((m) => {
          const i = points.findIndex((p) => (p.label ?? p.x) === m.at);
          if (i < 0) return null;
          return (
            <g key={`${m.at}-${m.text}`}>
              <line
                x1={sx(i)}
                x2={sx(i)}
                y1={pad.t}
                y2={H - pad.b}
                stroke="var(--accent)"
                strokeWidth={1}
                strokeDasharray="3 3"
                opacity={0.75}
              />
              <text
                x={sx(i) + 3}
                y={pad.t + 9}
                fill="var(--accent)"
                fontSize={10}
                fontFamily="inherit"
              >
                {m.text}
              </text>
            </g>
          );
        })}

        {series(values, color, true)}
        {overlay && series(secondary, overlay.color ?? "var(--series-2)", false)}

        {tickIndexes.map(i => (
          <text
            key={`t${i}`}
            x={sx(i)}
            y={H - pad.b + 16}
            textAnchor="middle"
            fill="var(--ink-3)"
            fontSize={11}
            fontFamily="inherit"
          >
            {points[i].x}
          </text>
        ))}

        {points.map((p, i) =>
          p.estimated && p.y != null ? (
            <circle key={`e${i}`} cx={sx(i)} cy={sy(p.y)} r={4} fill="var(--surface)" stroke={color} strokeWidth={2} />
          ) : null,
        )}

        {hover && active && (
          <>
            <line x1={sx(hover.i)} x2={sx(hover.i)} y1={pad.t} y2={H - pad.b} stroke="var(--axis)" strokeWidth={1} />
            {active.y != null && <circle cx={sx(hover.i)} cy={sy(active.y)} r={4.5} fill={color} stroke="var(--surface)" strokeWidth={2} />}
          </>
        )}
      </svg>

      {active && hover && (overlay && label ? (
        <div className="tip stack" style={{ opacity: 1, left: hover.left, top: hover.top }}>
          <span className="k">{active.label ?? active.x}</span>
          <span className="row">
            <span className="swatch" style={{ background: color }} />
            {label} <span className="v">{active.y != null ? yFmt(active.y) : "—"}</span>
          </span>
          <span className="row">
            <span className="swatch" style={{ background: overlay.color ?? "var(--series-2)" }} />
            {overlay.label} <span className="v">{secondary[hover.i] != null ? yFmt(secondary[hover.i]!) : "—"}</span>
          </span>
        </div>
      ) : (
        <div className="tip" style={{ opacity: 1, left: hover.left, top: hover.top }}>
          <span className="k">{active.label || active.x}</span>{" "}
          <span className="v">{active.y == null ? t("No data", "无数据") : yFmt(active.y)}</span>
          {active.estimated && <span className="k">{t(" (estimate)", "（估读）")}</span>}
        </div>
      ))}
    </div>
  );
}

interface BarsHProps {
  items: { name: string; value: number }[];
  color?: string;
  suffix?: string;
  valueFmt?: (n: number) => string;
}

/** 横向条形图。用 HTML 而不是 SVG——SVG 在窄的两列布局里会把文字一起缩小到看不清。 */
export function BarsH({ items, color = "var(--seq-450)", suffix = "", valueFmt = fmt }: BarsHProps) {
  const [hover, setHover] = useState<{ i: number; top: number } | null>(null);
  const wrapRef = useRef<HTMLDivElement>(null);

  if (!items.length) return <p className="empty">{t("No data yet", "暂无数据")}</p>;

  const max = Math.max(...items.map((d) => d.value)) || 1;
  const total = items.reduce((s, x) => s + x.value, 0) || 1;

  return (
    <div className="chart" ref={wrapRef}>
      <div className="hbars">
        {items.map((d, i) => (
          <div
            className="hbar"
            key={d.name}
            onPointerEnter={(ev) => {
              const wb = wrapRef.current?.getBoundingClientRect();
              const rb = (ev.currentTarget as HTMLElement).getBoundingClientRect();
              setHover({ i, top: rb.top - (wb?.top ?? 0) - 30 });
            }}
            onPointerLeave={() => setHover(null)}
          >
            <span className="hb-name">{d.name}</span>
            <span className="hb-track">
              <span
                className="hb-fill"
                style={{ width: `${Math.max((d.value / max) * 100, 0.5)}%`, background: color }}
              />
            </span>
            <span className="hb-val">
              {valueFmt(d.value)}
              {suffix}
            </span>
          </div>
        ))}
      </div>
      {hover && (
        <div className="tip" style={{ opacity: 1, left: 0, top: hover.top }}>
          <span className="k">{items[hover.i].name}</span>{" "}
          <span className="v">
            {valueFmt(items[hover.i].value)}
            {suffix}
          </span>{" "}
          <span className="k">{t("Share: ", "占 ")}{((items[hover.i].value / total) * 100).toFixed(1)}%</span>
        </div>
      )}
    </div>
  );
}

interface BenchmarkRowProps {
  metric: string;
  value: number;
  p25: number | null;
  p50: number | null;
  p75: number | null;
  lowerIsBetter: boolean;
}

/** 同类分位数对比条：一根我们的值 + P25/P50/P75 三根刻度。 */
export function BenchmarkRow({ metric, value, p25, p50, p75, lowerIsBetter }: BenchmarkRowProps) {
  const [wrapRef, W] = useWidth<HTMLDivElement>();
  const H = 50;
  const scale = Math.max(value, p75 ?? 0) * 1.18 || 1;
  const barW = Math.max(3, (value / scale) * W);
  const beatsP75 = value >= (p75 ?? 0);

  // Use a neutral color for metrics where a lower score is better.
  const barColor = lowerIsBetter || beatsP75 ? "var(--series-1)" : "var(--series-2)";

  // 分位数刻度挨得太近就错到第二行，免得标签叠在一起
  let prevX = -Infinity;
  let second = false;
  const marks = ([["P25", p25], ["P50", p50], ["P75", p75]] as [string, number | null][])
    .filter(([, v]) => v !== null && v !== undefined)
    .map(([tag, v]) => {
      const x = Math.min(((v as number) / scale) * W, W - 1);
      second = x - prevX < 95 ? !second : false;
      prevX = x;
      return { tag, v: v as number, x, y: second ? 46 : 32 };
    });

  const verdict: string[] = [];
  if (lowerIsBetter) verdict.push(t("Lower is better", "越低越好"));
  if (lowerIsBetter && p50 !== null && value <= p50) {
    verdict.push(t(`At or below the peer median (${p50}%)`, `低于或等于同类中位数（${p50}%）`));
  } else if (p75 !== null) {
    verdict.push(value > p75
      ? t(`Above peer P75 (${p75}%)`, `高于同类 P75（${p75}%）`)
      : t(`At or below peer P75 (${p75}%)`, `低于或等于同类 P75（${p75}%）`));
  }
  if (!lowerIsBetter && p50 && beatsP75) {
    verdict.push(`${(value / p50).toFixed(1)}${t("× the peer median", " 倍同类中位数")}`);
  }

  return (
    <div className="bench-row" ref={wrapRef}>
      <div className="head">
        <span className="name">{metric}</span>
        <span className="val">{value}%</span>
      </div>
      <svg viewBox={`0 0 ${W} ${H}`} height={H} role="img">
        <rect x={0} y={6} width={W} height={12} rx={4} fill="var(--grid)" />
        <rect x={0} y={6} width={barW} height={12} rx={4} fill={barColor} />
        {marks.map((m) => (
          <g key={m.tag}>
            {/* 刻度线统一收在条形正下方——再往下画会穿过第一行的标签文字 */}
            <line x1={m.x} x2={m.x} y1={2} y2={22} stroke="var(--axis)" strokeWidth={1} />
            <text
              x={Math.min(m.x + 4, W - 62)}
              y={m.y}
              fill="var(--ink-3)"
              fontSize={10.5}
              fontFamily="inherit"
            >
              {m.tag} {m.v}%
            </text>
          </g>
        ))}
      </svg>
      <div className="verdict">{verdict.join(" · ")}</div>
    </div>
  );
}


function DataTableInline({ columns, rows }: { columns: string[]; rows: (string | number)[][] }) {
  const [open, setOpen] = useState(false);
  if (!rows.length) return null;
  return (
    <>
      <button className="tbl-toggle" onClick={() => setOpen((v) => !v)}>
        {open ? t("Hide table", "隐藏数据表") : t("Show table", "显示数据表")}
      </button>
      {open && (
        <div className="scroll-x">
          <table className="data">
            <thead>
              <tr>{columns.map((c) => <th key={c}>{c}</th>)}</tr>
            </thead>
            <tbody>
              {rows.map((r, i) => (
                <tr key={i}>{r.map((c, j) => <td key={j}>{c}</td>)}</tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
    </>
  );
}

export interface Bucket {
  key: string;
  value: number;
  days: number;
  span: number;
  /** 周期是否走完。半周/半月的桶不参与比较，图上画空心点 */
  complete: boolean;
  delta_pct: number | null;
}

/** 日 / 周 / 月切换的趋势图。
 *
 * 粒度不是随便切的：数据不足一个完整周期时，该粒度只会显示一个残缺的点，
 * 画出来会被误读成暴跌，所以此时直接禁用并说明还差多少。
 */
export function GranularityChart({
  daily,
  weekly,
  monthly,
  height = 210,
  color = "var(--series-1)",
  unit = "",
}: {
  daily: { date: string; value: number }[];
  weekly: Bucket[];
  monthly: Bucket[];
  height?: number;
  color?: string;
  unit?: string;
}) {
  const [mode, setMode] = useState<"day" | "week" | "month">("day");
  const enough = (b: Bucket[]) => b.filter((x) => x.complete).length >= 2;

  const opts: { key: "day" | "week" | "month"; label: string; ok: boolean; why: string }[] = [
    { key: "day", label: t("Daily", "按日"), ok: daily.length >= 2,
      why: t("Requires two days of data.", `还需 ${2 - daily.length} 天`) },
    { key: "week", label: t("Weekly", "按周"), ok: enough(weekly),
      why: t("Requires two complete weeks.", `需 2 个完整周，现有 ${weekly.filter((w) => w.complete).length} 个`) },
    { key: "month", label: t("Monthly", "按月"), ok: enough(monthly),
      why: t("Requires two complete months.", `需 2 个完整月，现有 ${monthly.filter((m) => m.complete).length} 个`) },
  ];
  const active = opts.find((o) => o.key === mode) ?? opts[0];

  const points: Point[] =
    mode === "day"
      ? daily.map((x) => ({ x: x.date.slice(5), y: x.value, label: x.date }))
      : (mode === "week" ? weekly : monthly).map((b) => ({
          x: mode === "week" ? b.key.slice(5) : b.key,
          y: b.value,
          label: (mode === "week" ? t(`Week of ${b.key}`, `${b.key} 起那周`) : b.key) +
            (b.complete ? "" : t(` (${b.days}/${b.span} days)`, `（仅 ${b.days}/${b.span} 天，未走完）`)),
          estimated: !b.complete,
        }));

  const rows = mode === "day"
    ? daily.slice().reverse().map((x) => [x.date, fmt(x.value)])
    : (mode === "week" ? weekly : monthly).slice().reverse().map((b) => [
        b.key,
        fmt(b.value),
        b.delta_pct === null ? "—" : `${b.delta_pct >= 0 ? "+" : ""}${b.delta_pct}%`,
        b.complete ? t("Complete", "完整") : `${b.days}/${b.span}${t(" days", " 天")}`,
      ]);

  return (
    <>
      <div className="seg">
        {opts.map((o) => (
          <button
            key={o.key}
            className={mode === o.key ? "on" : ""}
            disabled={!o.ok}
            title={o.ok ? "" : o.why}
            onClick={() => setMode(o.key)}
          >
            {o.label}
          </button>
        ))}
        {!active.ok && <span className="seg-note">{active.why}</span>}
      </div>
      <AreaChart points={points} height={height} color={color} zeroBased={mode === "day"} />
      <DataTableInline
        columns={mode === "day"
          ? [t("Date", "日期"), t("Value", "数值") + unit]
          : [t("Period", "周期"), t("Value", "数值") + unit, t("Change", "环比"), t("Coverage", "完整性")]}
        rows={rows}
      />
    </>
  );
}

export interface StackedPoint {
  /** x 轴标签，通常是日期 */
  date: string;
  /** 各段的值，键顺序即堆叠顺序（第一个贴基线） */
  bands: Record<string, number>;
}

interface StackedAreaProps {
  points: StackedPoint[];
  /** 堆叠顺序，从贴基线的那段开始 */
  order: string[];
  height?: number;
  /** 归一化成 100%——看构成比例变化用这个，看绝对量关掉 */
  normalize?: boolean;
  /** 与 order 一一对应的颜色。顺序色阶的方向由调用方决定——「新 = 深」还是
   *  「多 = 深」取决于数据含义，组件不该替它选 */
  colors: string[];
  emptyText?: string;
}

/**
 * 堆叠面积图，用于「构成随时间变化」。
 *
 * 配色刻意用单色明度梯而不是分类色：这里的分段（App 版本号）是**有序**的，
 * 用互不相干的色相会暗示它们是并列类别，读者就看不出「深色带在长大 = 新版在铺开」。
 * 相邻两级明度差 0.15（OKLCH），CVD 相邻分离度 ΔE 14，另配 2px 间隙 + 直标 + 表格视图
 * 作为补偿编码——顺序色阶靠明度而不是色相区分，这三样缺一不可。
 */
export function StackedArea({
  points,
  order,
  colors,
  height = 240,
  normalize = true,
  emptyText = t("No data yet", "暂无数据"),
}: StackedAreaProps) {
  const [wrapRef, W] = useWidth<HTMLDivElement>();
  const svgRef = useRef<SVGSVGElement>(null);
  const [hover, setHover] = useState<{ i: number; left: number; top: number } | null>(null);

  if (!points.length || !order.length)
    return (
      <div className="chart" ref={wrapRef}>
        <p className="empty">{emptyText}</p>
      </div>
    );

  const H = Math.max(height, Math.min(310, Math.round(W * 0.23)));
  // 右边距要塞得下直标（版本号最长 4 位 + 边距）
  const pad = { t: 12, r: 46, b: 26, l: 46 };
  const totals = points.map((p) => order.reduce((s, k) => s + (p.bands[k] ?? 0), 0));
  const top = normalize ? 100 : niceTop(Math.max(...totals, 1));

  const sx = (i: number) =>
    pad.l + (points.length === 1
      ? (W - pad.l - pad.r) / 2
      : (i * (W - pad.l - pad.r)) / (points.length - 1));
  const sy = (v: number) => H - pad.b - (v / top) * (H - pad.t - pad.b);

  // 每个点上各段的累计上界，按 order 从下往上累加
  const cum = points.map((p, i) => {
    const scale = normalize ? (totals[i] ? 100 / totals[i] : 0) : 1;
    let run = 0;
    return order.map((k) => (run += (p.bands[k] ?? 0) * scale));
  });

  const bandPath = (bi: number) => {
    const upper = points.map((_, i) => `${i ? "L" : "M"}${sx(i)},${sy(cum[i][bi])}`).join("");
    const lower = points
      .map((_, i) => `L${sx(points.length - 1 - i)},${sy(bi === 0 ? 0 : cum[points.length - 1 - i][bi - 1])}`)
      .join("");
    return `${upper}${lower}Z`;
  };

  const onMove = (ev: React.PointerEvent<SVGSVGElement>) => {
    const box = svgRef.current?.getBoundingClientRect();
    if (!box) return;
    const px = ev.clientX - box.left;
    let best = 0;
    let bestD = Infinity;
    points.forEach((_, i) => {
      const d = Math.abs(sx(i) - px);
      if (d < bestD) [bestD, best] = [d, i];
    });
    setHover({ i: best, left: Math.min(Math.max(sx(best) - 60, 0), Math.max(W - 170, 0)), top: pad.t });
  };

  const step = points.length <= 12 ? 1 : Math.ceil(points.length / 6);
  const last = points.length - 1;

  return (
    <div className="chart" ref={wrapRef}>
      <div className="legend">
        {order.map((k, bi) => (
          <span className="item" key={k}>
            <span className="swatch" style={{ background: colors[bi] }} />
            {k}
          </span>
        ))}
      </div>
      <svg
        ref={svgRef}
        viewBox={`0 0 ${W} ${H}`}
        height={H}
        role="img"
        onPointerMove={onMove}
        onPointerLeave={() => setHover(null)}
      >
        {[0, 0.25, 0.5, 0.75, 1].map((r) => (
          <g key={r}>
            <line x1={pad.l} x2={W - pad.r} y1={sy(top * r)} y2={sy(top * r)} stroke="var(--grid)" strokeWidth={1} />
            <text x={pad.l - 8} y={sy(top * r) + 4} textAnchor="end" fill="var(--ink-3)" fontSize={11} fontFamily="inherit">
              {normalize ? `${Math.round(top * r)}%` : fmt(Math.round(top * r))}
            </text>
          </g>
        ))}

        {order.map((k, bi) => (
          <path
            key={k}
            d={bandPath(bi)}
            fill={colors[bi]}
            // 2px 的表面色描边就是段间隙——相邻明度只差一级，没有间隙会糊在一起
            stroke="var(--surface)"
            strokeWidth={2}
            strokeLinejoin="round"
          />
        ))}

        {points.map((p, i) =>
          i % step === 0 || i === last ? (
            <text key={`t${i}`} x={sx(i)} y={H - pad.b + 16} textAnchor="middle" fill="var(--ink-3)" fontSize={11} fontFamily="inherit">
              {p.date.slice(5)}
            </text>
          ) : null,
        )}

        {/* 直标画在绘图区右侧留白里，不压在色带上——相邻明度只差一级，
            压上去的文字在中间几段会读不清。窄到放不下的段不标，交给 tooltip */}
        {order.map((k, bi) => {
          const hi = cum[last][bi];
          const lo = bi === 0 ? 0 : cum[last][bi - 1];
          if (sy(lo) - sy(hi) < 16) return null;
          return (
            <text
              key={`l${k}`}
              x={W - pad.r + 6}
              y={(sy(hi) + sy(lo)) / 2 + 4}
              textAnchor="start"
              fill="var(--ink-2)"
              fontSize={11}
              fontWeight={600}
              fontFamily="inherit"
            >
              {k}
            </text>
          );
        })}

        {hover && <line x1={sx(hover.i)} x2={sx(hover.i)} y1={pad.t} y2={H - pad.b} stroke="var(--axis)" strokeWidth={1} />}
      </svg>

      {hover && (
        <div className="tip stack" style={{ opacity: 1, left: hover.left, top: hover.top }}>
          <span className="k">{points[hover.i].date}</span>
          {[...order].reverse().map((k) => {
            const v = points[hover.i].bands[k] ?? 0;
            const t = totals[hover.i];
            return (
              <span className="row" key={k}>
                <span className="swatch" style={{ background: colors[order.indexOf(k)] }} />
                {k} <span className="v">{normalize && t ? `${((v / t) * 100).toFixed(0)}%` : fmt(v)}</span>
              </span>
            );
          })}
        </div>
      )}
    </div>
  );
}
