import { t } from "../i18n";

export interface Daily {
  date: string;
  installs: number;
  redownloads?: number;
  upgrades?: number;
  uninstalls?: number;
  active?: number;
}

export interface LocalReport {
  platform: "ios" | "play";
  id: string;
  name: string;
  days: Daily[];
}

export const keyOf = (app: LocalReport) => app.platform + ":" + app.id;
const chronological = (a: Daily, b: Daily) => a.date.localeCompare(b.date);

// Keep the same Sales & Trends classifications as appdials_providers.apple.parse.
const typeToMetric = new Map<string, "installs" | "redownloads" | "upgrades">();
for (const code of ["1", "1-B", "F1-B", "1E", "1EP", "1EU", "1F", "1T", "F1"]) typeToMetric.set(code, "installs");
for (const code of ["3", "3F", "3T", "F3"]) typeToMetric.set(code, "redownloads");
for (const code of ["7", "7F", "7T", "F7"]) typeToMetric.set(code, "upgrades");

const unsupported = t(
  "Choose an Apple daily sales TSV or Google Play installs overview CSV with the original headers.",
  "请选择保留原始表头的 Apple 销售日报 TSV 或 Google Play 安装概览 CSV。",
);

function* records(text: string, delimiter: string) {
  // Quoted names can include commas, escaped quotes and line breaks.
  let record: string[] = [];
  let field = "";
  let quoted = false;
  let closed = false;
  for (let i = 0; i <= text.length; i++) {
    const ch = text[i] ?? "\n";
    if (quoted) {
      if (ch !== '"') field += ch;
      else if (text[i + 1] === '"') {
        field += '"';
        i++;
      } else {
        quoted = false;
        closed = true;
      }
    } else if (ch === delimiter || ch === "\n" || ch === "\r") {
      record.push(field.trim());
      field = "";
      closed = false;
      if (ch !== delimiter) {
        if (record.some(Boolean)) yield record;
        record = [];
        if (ch === "\r" && text[i + 1] === "\n") i++;
      }
    } else if (ch === '"' && !field && !closed) {
      quoted = true;
    } else if (closed) {
      if (ch.trim()) throw new Error(unsupported);
    } else {
      field += ch;
    }
    if (record.length > 256 || field.length > 65_536) throw new Error(unsupported);
  }
  if (quoted) throw new Error(t("Unclosed quoted field.", "引号未闭合，请检查报表。"));
}

function parseDate(raw: string) {
  const us = /^(\d{1,2})\/(\d{1,2})\/(\d{4})$/.exec(raw);
  const iso = us ? us[3] + "-" + us[1].padStart(2, "0") + "-" + us[2].padStart(2, "0") : raw;
  if (!/^20\d{2}-\d{2}-\d{2}$/.test(iso) || !Number.isFinite(Date.parse(iso)) ||
      new Date(iso).toISOString().slice(0, 10) !== iso) {
    throw new Error(t("Invalid report date.", "报表日期无效。"));
  }
  return iso;
}

function quantity(value: string) {
  if (!/^-?(?:\d+|\d{1,3}(?:,\d{3})+)(?:\.0+)?$/.test(value)) {
    throw new Error(t("Missing or invalid unit count.", "数量缺失或格式有误。"));
  }
  const number = Number(value.replaceAll(",", ""));
  if (!Number.isSafeInteger(number)) throw new Error(t("Unit count is too large.", "数量超出范围。"));
  return number;
}

function parseReport(text: string, filename: string) {
  const firstLine = text.split(/\r|\n/, 1)[0];
  const apple = firstLine.includes("\t");
  const rows = records(text, apple ? "\t" : ",");
  const header = rows.next().value;
  if (!header) throw new Error(unsupported);
  const columns = header.map(s => s.toLowerCase());
  const index = (key: string) => columns.indexOf(key);
  const fallback = /^installs_(.+)_\d{6}_overview\.csv(?:\.gz)?$/i.exec(filename)?.[1];
  const required = apple ? ["apple identifier", "product type identifier", "units", "begin date"]
    : ["date", "daily device installs", ...(fallback ? [] : ["package name"])];
  if (!required.every(key => index(key) >= 0) || new Set(columns).size !== columns.length) throw new Error(unsupported);
  if (!apple && ["country", "device", "android os version", "app version code", "language", "carrier"].some(key => index(key) >= 0)) {
    throw new Error(t("Choose the installs overview CSV, without a dimension breakdown.",
      "请选择安装概览 CSV，请勿使用按地区或设备等拆分的文件。"));
  }

  const apps = new Map<string, { name: string; daily: Map<string, Daily> }>();
  let ignored = 0;
  let line = 1;
  for (const row of rows) {
    line++;
    try {
      if (row.length !== columns.length) throw new Error(t("Column count differs from header.", "列数与表头不一致。"));
      const cell = (key: string) => row[index(key)];
      const date = parseDate(cell(apple ? "begin date" : "date"));
      const id = apple ? cell("apple identifier") : cell("package name") ?? fallback;
      if (apple && cell("end date") && parseDate(cell("end date")) !== date) {
        throw new Error(t("Use daily sales reports. A row spans multiple dates.", "该记录跨越多天，请使用销售日报。"));
      }
      const metric = typeToMetric.get(cell("product type identifier"));
      if (apple && !metric) {
        ignored++;
        continue;
      }
      if (!id || !(apple ? /^\d+$/ : /^[\w]+(?:\.[\w]+)+$/).test(id)) {
        throw new Error(t("Invalid app identifier.", "应用标识有误。"));
      }
      const app = apps.get(id) ?? { name: cell("title") || id, daily: new Map<string, Daily>() };
      apps.set(id, app);
      if (apple && metric) {
        const day = app.daily.get(date) ?? { date, installs: 0, redownloads: 0, upgrades: 0 };
        const sum = (day[metric] ?? 0) + quantity(cell("units"));
        if (!Number.isSafeInteger(sum)) throw new Error(t("Unit count is too large.", "数量超出范围。"));
        day[metric] = sum;
        app.daily.set(date, day);
      } else {
        const optional = (key: string) => cell(key) ? quantity(cell(key)) : undefined;
        const day = { date, installs: quantity(cell("daily device installs")),
          uninstalls: optional("daily device uninstalls"), upgrades: optional("daily device upgrades"),
          active: optional("active device installs") };
        const previous = app.daily.get(date);
        if (previous && !sameDay(previous, day)) throw new Error(t("Conflicting rows for one date.", "同一天有不一致的记录。"));
        app.daily.set(date, day);
      }
    } catch (err) {
      throw new Error(t("Record ", "记录 ") + line + " · " + (err as Error).message);
    }
  }
  // An Apple daily file may contain only in-app purchases. Keep the other
  // days in a yearly batch without treating this file as zero downloads.
  if (!apps.size && !ignored) throw new Error(noRows);
  return { apps, platform: apple ? "ios" as const : "play" as const, ignored };
}

// Use a bounded stream for compressed Sales & Trends downloads as well as plain text.
const sizeLimit = 16 * 1024 * 1024;
const noRows = t("No supported download or install rows found.", "报表没有可用的下载或安装记录。");
async function readFile(file: File, remaining: number) {
  const limit = t("Select up to 16 MB of uncompressed data at a time.", "单次请选择解压后不超过 16 MB 的报表。");
  if (file.size > sizeLimit) throw new Error(limit);
  const prefix = new Uint8Array(await file.slice(0, 2).arrayBuffer());
  const gzip = prefix[0] === 31 && prefix[1] === 139;
  if (gzip && typeof DecompressionStream === "undefined") {
    throw new Error(t("Unzip this report first.", "请先解压报表。"));
  }
  const stream = gzip ? file.stream().pipeThrough(new DecompressionStream("gzip")) : file.stream();
  const reader = stream.getReader();
  const chunks: Uint8Array[] = [];
  let size = 0;
  while (true) {
    const { done, value } = await reader.read();
    if (done) break;
    size += value.length;
    if (size > remaining) {
      await reader.cancel();
      throw new Error(limit);
    }
    chunks.push(value);
  }
  const bytes = new Uint8Array(await new Blob(chunks).arrayBuffer());
  const encoding = (bytes[0] === 255 && bytes[1] === 254) || bytes[1] === 0 ? "utf-16le"
    : (bytes[0] === 254 && bytes[1] === 255) || bytes[0] === 0 ? "utf-16be" : "utf-8";
  return { size, text: new TextDecoder(encoding, { fatal: true }).decode(bytes).trimStart() };
}

function sameDay(a: Daily, b: Daily) {
  return a.installs === b.installs && a.uninstalls === b.uninstalls && a.active === b.active &&
    a.upgrades === b.upgrades && a.redownloads === b.redownloads;
}

export async function parseFiles(files: File[]) {
  const apps = new Map<string, { app: LocalReport; daily: Map<string, Daily> }>();
  let remaining = sizeLimit;
  let ignored = 0;
  let duplicates = 0;
  for (const file of files) {
    try {
      const { size, text } = await readFile(file, remaining);
      remaining -= size;
      const report = parseReport(text, file.name);
      ignored += report.ignored;
      for (const [id, data] of report.apps) {
        const incoming: LocalReport = { id, platform: report.platform, name: data.name, days: [] };
        const key = keyOf(incoming);
        const target = apps.get(key) ?? { app: incoming, daily: new Map<string, Daily>() };
        apps.set(key, target);
        for (const [date, day] of data.daily) {
          const previous = target.daily.get(date);
          if (previous && !sameDay(previous, day)) {
            throw new Error(t("Conflicting files for ", "多份文件数据不一致，应用 ") + id + " · " + date);
          }
          if (previous) duplicates++;
          target.daily.set(date, day);
        }
      }
    } catch (error) {
      const detail = error instanceof TypeError ? t("Check the file format and encoding.", "请检查文件格式与编码。")
        : (error as Error).message;
      throw new Error(file.name + " · " + detail);
    }
  }
  if (!apps.size) throw new Error(noRows);
  const reports = Array.from(apps.values(), ({ app, daily }) => ({
    ...app, days: [...daily.values()].sort(chronological),
  }));
  return { reports, ignored, duplicates };
}

export function mergeDays(saved: LocalReport | undefined, incoming: LocalReport) {
  const daily = new Map(saved?.days.map(day => [day.date, day]));
  let added = 0;
  let replaced = 0;
  for (const day of incoming.days) {
    const previous = daily.get(day.date);
    if (!previous) added++;
    else if (!sameDay(previous, day)) replaced++;
    daily.set(day.date, day);
  }
  const report = { ...incoming, days: [...daily.values()].sort(chronological) };
  return { report, added, replaced, duplicates: incoming.days.length - added - replaced };
}
