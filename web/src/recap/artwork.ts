import type { Card } from "./data";

export const formats = {
  "1:1": [1800, 1800],
  "3:4": [1800, 2400],
  "16:9": [2560, 1440],
  "9:16": [1440, 2560],
} as const;
export type Format = keyof typeof formats;
export type Theme = "light" | "dark" | "gradient";
type Context = CanvasRenderingContext2D;

export interface Design {
  theme: Theme;
  format: Format;
  accent: string;
  icon?: HTMLImageElement;
}

function chart(ctx: Context, points: Card["points"], accent: string, ink: string,
  left: number, top: number, width: number, height: number) {
  const known = points.filter(v => v !== null);
  const peak = Math.max(...known);
  const floor = Math.min(...known);
  const spread = peak - floor;
  const step = width / Math.max(1, points.length - 1);
  const x = (i: number) => points.length === 1 ? left + width / 2 : left + step * i;
  const y = (v: number) => top + height * (spread ? .88 - .76 * (v - floor) / spread : .5);

  ctx.save();
  ctx.lineWidth = 1.5;
  ctx.strokeStyle = ink + "20";
  ctx.setLineDash([3, 7]);
  for (let i = 0; i < 4; i++) {
    const line = top + i * height / 3;
    ctx.beginPath();
    ctx.moveTo(left, line);
    ctx.lineTo(left + width, line);
    ctx.stroke();
  }
  ctx.setLineDash([]);
  const fill = ctx.createLinearGradient(0, top, 0, top + height);
  fill.addColorStop(0, accent + "5c");
  fill.addColorStop(1, accent + "00");
  ctx.lineJoin = "round";
  ctx.lineCap = "round";
  ctx.lineWidth = Math.min(7, Math.max(3, step / 2));
  // Keep gaps empty. A standalone observation is a dot, never a zero or a
  // line joining the samples on either side of a missing report.
  let last = 0;
  for (let i = 0; i < points.length; i++) {
    const v = points[i];
    if (v === null) continue;
    const start = i;
    ctx.beginPath();
    ctx.moveTo(x(i), y(v));
    while (i + 1 < points.length && points[i + 1] !== null) {
      i++;
      ctx.lineTo(x(i), y(points[i]!));
    }
    if (i === start) {
      ctx.arc(x(i), y(v), 5, 0, Math.PI * 2);
      ctx.fillStyle = accent;
      ctx.fill();
    } else {
      ctx.strokeStyle = accent;
      ctx.stroke();
      ctx.lineTo(x(i), top + height);
      ctx.lineTo(x(start), top + height);
      ctx.closePath();
      ctx.fillStyle = fill;
      ctx.fill();
    }
    last = i;
  }
  for (const radius of [19, 9]) {
    ctx.beginPath();
    ctx.arc(x(last), y(points[last]!), radius, 0, 2 * Math.PI);
    ctx.fillStyle = radius === 9 ? accent : accent + "38";
    ctx.fill();
  }
  ctx.restore();
}

function legibleAccent(hex: string, dark: boolean) {
  const channels = hex.slice(1).match(/../g)!.map(pair => parseInt(pair, 16));
  const brightness = channels[0] * .3 + channels[1] * .6 + channels[2] * .1;
  const factor = dark ? Math.max(0, (145 - brightness) / (255 - brightness || 1))
    : Math.max(0, (brightness - 138) / (brightness || 1));
  return "#" + channels.map(channel =>
    Math.round(channel * (1 - factor) + (dark ? 255 : 0) * factor).toString(16).padStart(2, "0")).join("");
}

export function draw(canvas: HTMLCanvasElement, card: Card, design: Design) {
  const [width, height] = formats[design.format];
  canvas.width = width;
  canvas.height = height;
  const ctx = canvas.getContext("2d")!;
  const scale = Math.min(width, height) / 1000;
  ctx.scale(scale, scale);
  const w = width / scale, h = height / scale;
  const wide = w > 1100, tall = h > 1300;
  const pad = 70, full = w - 2 * pad;
  const dark = design.theme === "dark";
  const ink = dark ? "#f9faff" : "#141621";
  const subtle = dark ? "#afb2c4" : "#55586c";
  const accent = legibleAccent(design.accent, dark);
  const base = dark ? "#101117" : "#ffffff";
  const round = (x: number, y: number, boxWidth: number, boxHeight: number, radius: number) => {
    ctx.beginPath();
    ctx.roundRect(x, y, boxWidth, boxHeight, radius);
  };
  function label(value: string, x: number, y: number, size: number,
    weight: number, color: string, maxWidth: number, align: CanvasTextAlign = "left") {
    ctx.font = `${weight} ${size}px "DM Sans", "PingFang SC", "Microsoft YaHei", sans-serif`;
    ctx.textAlign = align;
    ctx.textBaseline = "middle";
    ctx.fillStyle = color;
    // Resize once and trim the tail of exceptionally long app names.
    const factor = Math.min(1, maxWidth / (ctx.measureText(value).width || 1));
    if (factor < 1) {
      ctx.font = `${weight} ${Math.max(20, size * factor)}px "DM Sans", "PingFang SC", "Microsoft YaHei", sans-serif`;
      const chars = Array.from(value);
      if (ctx.measureText(value).width > maxWidth + 1) {
        while (chars.length && ctx.measureText(chars.join("") + "…").width > maxWidth) chars.pop();
        value = chars.join("") + "…";
      }
    }
    ctx.fillText(value, x, y, maxWidth);
    return ctx.measureText(value).width;
  }
  function divider(y: number) {
    ctx.fillStyle = ink + "25";
    ctx.fillRect(pad, y, full, 1.4);
  }

  ctx.fillStyle = base;
  ctx.fillRect(0, 0, w, h);
  if (design.theme === "gradient") {
    const wash = ctx.createLinearGradient(0, 0, w, h);
    wash.addColorStop(0, design.accent + "2b");
    wash.addColorStop(.5, design.accent + "08");
    wash.addColorStop(1, design.accent + "36");
    ctx.fillStyle = wash;
    ctx.fillRect(0, 0, w, h);
    // Fine contour lines in the corner echo the arc of the AppDials mark.
    ctx.strokeStyle = accent + "19";
    ctx.lineWidth = 1.5;
    for (let radius = 135; radius <= 560; radius += 14) {
      ctx.beginPath();
      ctx.arc(w + 55, -120, radius, 0, Math.PI * 2);
      ctx.stroke();
    }
  }

  const header = tall ? 110 : 87;
  let nameStart = pad;
  if (card.name) {
    const icon = design.icon;
    ctx.save();
    round(pad, header - 33, 66, 66, 18);
    ctx.clip();
    if (icon) {
      const edge = Math.min(icon.naturalHeight, icon.naturalWidth);
      ctx.drawImage(icon, (icon.naturalWidth - edge) / 2, (icon.naturalHeight - edge) / 2, edge, edge,
        pad, header - 33, 66, 66);
    } else {
      ctx.fillStyle = accent;
      ctx.fillRect(pad, header - 33, 66, 66);
      label(Array.from(card.name.trim())[0]?.toUpperCase() ?? "", pad + 33, header + 2,
        42, 760, base, 54, "center");
    }
    ctx.restore();
    nameStart += 86;
    label(card.name, nameStart, header, 39, 700, ink, full * .53 - 86);
  }
  label(card.title, card.name ? w - pad : pad, header, 32, 620, ink,
    card.name ? full * .44 : full, card.name ? "right" : "left");
  const line = header + (tall ? 94 : 71);
  divider(line);
  label(card.dates, pad, line + 48, 27, 550, subtle, full * .72);
  label(card.demo, w - pad, line + 48, 25, 650, subtle, full * .25, "right");

  const footer = h - (tall ? 113 : 74);
  const rows = card.details.length;
  const stacked = tall && rows > 0;
  const detailHeight = stacked ? rows * (h > 1500 ? 133 : 92) : rows > 0 ? 191 : 0;
  const separator = footer - 52 - detailHeight;
  const headline = card.primary;
  const mainY = line + (wide ? 181 : tall ? 182 : 115);
  const mainWidth = wide ? full * .41 : full;
  const amount = headline.amount || headline.delta || headline.label;
  const showDelta = headline.amount && headline.delta;
  const amountSize = wide ? 138 : tall ? 154 : 128;
  const amountY = mainY + amountSize * .81;
  const title = headline.amount || headline.delta ? headline.label : "";
  label([title, headline.coverage].filter(Boolean).join("   ·   "), pad, mainY, tall ? 34 : 29, 550,
    subtle, mainWidth);
  const amountWidth = label(amount, pad - 4, amountY, amountSize, 740, ink,
    showDelta && !wide ? mainWidth - 234 : mainWidth);
  if (showDelta) {
    const x = wide ? pad : pad + amountWidth + 25;
    const y = wide ? amountY + 106 : amountY;
    ctx.font = '650 35px "DM Sans", sans-serif';
    const badgeWidth = Math.min(203, ctx.measureText(headline.delta).width + 42);
    round(x, y - 31, badgeWidth, 62, 31);
    ctx.fillStyle = accent + "1c";
    ctx.fill();
    label(headline.delta, x + badgeWidth / 2, y + 1, 35, 650, accent, badgeWidth - 28, "center");
  }
  const chartTop = wide ? line + 136 : amountY + amountSize * .61;
  const chartLeft = wide ? pad + full * .48 : pad;
  chart(ctx, card.points, accent, ink, chartLeft, chartTop, w - pad - chartLeft,
    separator - chartTop - (tall ? 60 : 40));

  card.details.forEach((stat, index) => {
    const column = full / rows;
    const amount = stat.amount || stat.delta;
    if (stacked) {
      const top = separator + detailHeight * index / rows;
      const y = top + detailHeight / rows / 2;
      divider(top);
      label(stat.label, pad, y - 13, 32, 620, ink, full * .5);
      label(stat.coverage, pad, y + 20, 23, 500, subtle, full * .47);
      label(amount, w - pad, y, 54, 670, ink, full * .47, "right");
    } else {
      if (index === 0) divider(separator);
      const x = pad + column * index;
      label(stat.label, x, separator + 43, 26, 550, subtle, column - 19);
      label(amount, x, separator + 99, 49, 700, ink, column - 19);
      label(stat.coverage, x, separator + 150, 22, 500, subtle, column - 19);
    }
  });

  divider(footer - 52);
  label(card.comparison, pad, footer, 23, 500, subtle, card.attribution ? full * .6 : full);
  label(card.attribution, w - pad, footer, 24, 660, ink, full * .38, "right");
}
