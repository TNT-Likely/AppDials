import { lazy, Suspense, useEffect, useRef, useState } from "react";
import { useLocation, useNavigate } from "react-router-dom";
import { AreaChart, Sparkline } from "../components/charts";
import { Select, useConfirm } from "../components/controls";
import { Icon } from "../components/Icon";
import { DetailSkeleton } from "../components/Loading";
import { DataTable } from "../components/ui";
import { fmt } from "../data";
import { t } from "../i18n";
import { keyOf, mergeDays, parseFiles, type Daily, type LocalReport } from "./parse";
import { changeReport, loadReports } from "./storage";
import "./importer.css";

const LocalRecap = lazy(() => import("../recap/RecapPage").then(m => ({ default: m.LocalRecap })));
const dayMs = 86_400_000;
type Metric = Exclude<keyof Daily, "date">;
type Preview = Awaited<ReturnType<typeof parseFiles>> & { files: number; sample?: File };

const examples = [
  { platform: "ios", title: "App Store", type: t("Daily sales", "销售日报"), format: "TSV",
    values: [42, 66, 50, 59, 47, 76, 86, 65, 78, 92, 75, 88, 97, 106] },
  { platform: "play", title: "Google Play", type: t("Installs overview", "安装概览"), format: "CSV",
    values: [28, 39, 31, 33, 50, 46, 58, 43, 59, 52, 66, 77, 60, 71] },
];

function sampleFile(example: typeof examples[number]) {
  const apple = example.platform === "ios";
  const rows = [apple
    ? ["Title", "Apple Identifier", "Begin Date", "End Date", "Product Type Identifier", "Units"]
    : ["Date", "Package Name", "Daily Device Installs", "Daily Device Uninstalls", "Daily Device Upgrades", "Active Device Installs"]];
  // Keep the previous year's example available during recap season in January.
  const today = new Date();
  const year = today.getUTCFullYear() - (today.getUTCMonth() === 0 ? 1 : 0);
  const start = Date.UTC(year, 0, 1);
  const end = Math.min(Date.UTC(year + 1, 0, 1), Date.UTC(today.getUTCFullYear(), today.getUTCMonth(), today.getUTCDate()));
  for (let time = start; time < end; time += dayMs) {
    const i = (time - start) / dayMs;
    const x = i / 366 * (example.values.length - 1);
    const n = Math.floor(x);
    const baseline = example.values[n] + (example.values[n + 1] - example.values[n]) * (x - n);
    const value = Math.round(baseline + 5 * Math.sin(i * .9) + 3 * Math.cos(i * 2.3) + 43 * Math.exp(-(i % 79) / 6));
    const date = new Date(time).toISOString().slice(0, 10);
    if (apple) {
      const us = date.slice(5, 7) + "/" + date.slice(8) + "/" + date.slice(0, 4);
      const fields = ["Orbit Notes", "6400123456", us, us];
      rows.push([...fields, "1", String(value)], [...fields, "3F", String(Math.floor(value / 7))],
        [...fields, "7F", String(value + 8 * Math.floor(i / 12))]);
    } else {
      rows.push([date, "com.orbitnotes.app", String(value), String(Math.round(value / 3)), String(value * 2), String(3200 + i * 24)]);
    }
  }
  return new File([rows.map(row => row.join(apple ? "\t" : ",")).join("\r\n")],
    apple ? "sample-sales.tsv" : "sample-installs.csv");
}

function download(file: File) {
  const a = document.createElement("a");
  a.download = file.name;
  a.href = URL.createObjectURL(file);
  a.click();
  setTimeout(() => URL.revokeObjectURL(a.href), 1000);
}

function ReportChart({ app }: { app: LocalReport }) {
  const [metric, setMetric] = useState<Metric>("installs");
  const apple = app.platform === "ios";
  const latestActive = app.days.filter(day => day.active != null).at(-1);
  const labels: Record<Metric, string> = {
    installs: apple ? t("First-time downloads", "首次下载") : t("Device installs", "设备安装"),
    redownloads: t("Redownloads", "重新下载"),
    uninstalls: t("Uninstalls", "卸载"),
    upgrades: t("Updates", "更新"),
    active: t("Active devices", "活跃设备"),
  };
  const metrics = (Object.keys(labels) as Metric[]).filter(key => app.days.some(row => row[key] != null));
  const first = app.days[0].date;
  const last = app.days.at(-1)!;
  const span = (Date.parse(last.date) - Date.parse(first)) / dayMs + 1;
  const byDate = new Map(app.days.map(row => [row.date, row]));
  const points = Array.from({ length: span }, (_, i) => {
    const date = new Date(Date.parse(first) + i * dayMs).toISOString().slice(0, 10);
    return { x: date.slice(5), label: date, y: byDate.get(date)?.[metric] ?? null };
  });
  return <>
    <div className="import-heading">
      <span className={"src-chip " + app.platform}>{apple ? "App Store" : "Google Play"}</span>
      <strong>{app.name}</strong>
      {app.name !== app.id && <span>{app.id}</span>}
    </div>
    <p className="import-coverage">
      {first}{span > 1 && " – " + last.date} · {t("Days reported", "已有数据")} {app.days.length}/{span}
      {app.days.length < span && <span> · {t("Totals cover the available days.", "合计仅含有数据的日期。")}</span>}
    </p>
    <div className="import-metrics">
      {metrics.map(key => {
        const values = app.days.map(day => day[key]).filter(value => value != null);
        const value = key === "active" ? latestActive?.active : values.reduce((sum, v) => sum + v, 0);
        const coverage = key === "active" ? latestActive?.date
          : values.length < app.days.length ? values.length + "/" + span + t(" days", " 天") : null;
        return <button key={key} aria-pressed={metric === key} onClick={() => setMetric(key)}>
          {labels[key]}{coverage && " · " + coverage}
          <strong>{fmt(value)}</strong>
        </button>;
      })}
    </div>
    <AreaChart key={metric} points={points} label={labels[metric]} height={200}
      color={apple ? "var(--src-ios)" : "var(--src-play)"} />
    <DataTable columns={[t("Date", "日期"), ...metrics.map(key => labels[key])]}
      rows={app.days.slice().reverse().map(day => [day.date, ...metrics.map(key => fmt(day[key]))])} />
  </>;
}

export default function ImportPage({ demo = false }: { demo?: boolean }) {
  const confirm = useConfirm();
  const location = useLocation();
  const navigate = useNavigate();
  const picker = useRef<HTMLInputElement>(null);
  const create = useRef<HTMLButtonElement>(null);
  const back = useRef<HTMLButtonElement>(null);
  const [recapFrom, setRecapFrom] = useState<string>();
  const [dragging, setDragging] = useState(false);
  const [preview, setPreview] = useState<Preview>();
  const [saved, setSaved] = useState<LocalReport[]>([]);
  const [selected, setSelected] = useState("");
  const [busy, setBusy] = useState(false);
  const [storage, setStorage] = useState<"loading" | "available" | "blocked">("loading");
  const [error, setError] = useState("");
  const [notice, setNotice] = useState("");
  const reports = preview?.reports ?? saved;
  const app = reports.find(row => keyOf(row) === selected) ?? reports[0];
  const previous = app && saved.find(row => keyOf(row) === keyOf(app));
  const changes = preview && !preview.sample && app ? mergeDays(previous, app) : null;
  // Keep the preview in memory. History carries only an opaque navigation key,
  // so Back works and refreshing cannot open an unrelated saved app's card.
  const editing = !!recapFrom && location.state?.recapFrom === recapFrom;
  useEffect(() => {
    if (!recapFrom) return;
    if (editing) window.scrollTo(0, 0);
    (editing ? back : create).current?.focus({ preventScroll: editing });
  }, [editing, recapFrom]);

  useEffect(() => {
    let active = true;
    loadReports(demo).then(rows => {
      if (active) {
        setSaved(rows);
        setStorage("available");
      }
    }, () => { if (active) setStorage("blocked"); });
    return () => { active = false; };
  }, [demo]);

  async function read(files: File[], sample?: File) {
    if (busy || !files.length) return;
    setRecapFrom(undefined);
    setBusy(true);
    setError("");
    setNotice("");
    setPreview(undefined);
    try {
      const result = await parseFiles(files);
      setPreview({ ...result, files: files.length, sample });
      setSelected(keyOf(result.reports[0]));
    } catch (err) {
      setError((err as Error).message);
    } finally {
      setBusy(false);
    }
  }

  async function update(next: LocalReport | null) {
    if (busy || !app) return;
    if (!next && !await confirm({
      title: t("Delete local report?", "删除本地报表？"),
      message: t("Remove all saved days for ", "从此浏览器删除以下应用的全部已存日期：") + app.name + " · " + app.id,
      action: t("Delete", "删除"),
    })) return;
    if (next && changes?.replaced && !await confirm({
      title: t("Replace overlapping days?", "替换已有日期？"),
      message: t("The file changes these saved days for ", "将按文件内容更新以下应用有变化的日期：") +
        app.name + " · " + app.id + " (" + changes.replaced + ")",
      action: t("Replace", "替换"),
    })) return;
    setBusy(true);
    setError("");
    setNotice("");
    try {
      await changeReport(demo, previous, next);
      setRecapFrom(undefined);
      const rest = saved.filter(row => keyOf(row) !== keyOf(app));
      setSaved(next ? [next, ...rest] : rest);
      if (!preview || preview.reports.length === 1) setPreview(undefined);
      setNotice(app.name + " · " + (next ? t("Saved in this browser.", "已保存在此浏览器。") : t("Local report deleted.", "本地报表已删除。")));
    } catch (err) {
      setError((err as Error).message);
    } finally {
      setBusy(false);
    }
  }

  const appPicker = app && reports.length > 1 && (
    <Select aria-label={t("Report app", "报表应用")} disabled={busy}
      value={keyOf(app)} onChange={value => { setSelected(value); setNotice(""); }}
      options={reports.map(row => ({ value: keyOf(row), label: row.name === row.id ? row.id : row.name + " · " + row.id }))} />
  );
  const source = preview?.sample ? t("Sample report", "样例报表")
    : preview ? t("Import preview", "导入预览") : t("Saved in this browser", "浏览器中已保存的报表");

  if (editing && app) return <div className="import-page">
    <div className="import-toolbar import-recap">
      <button ref={back} className="btn" onClick={() => navigate(-1)}>
        <Icon name="prev" size={15} />{t("Back to report", "返回报表")}
      </button>
      <div>
        <h2>{t("Growth recap", "增长成绩单")}</h2>
        <p>{preview && !preview.sample ? t("Selected files only", "仅本次选中的文件") : source}
          {" · "}{app.platform === "ios" ? "App Store" : "Google Play"}</p>
      </div>
      {appPicker}
    </div>
    <Suspense fallback={<DetailSkeleton />}>
      <LocalRecap report={app} sample={!!preview?.sample} />
    </Suspense>
  </div>;

  return <div className="import-page">
    <section className="card">
      <div className={"import-drop" + (dragging ? " hovering" : "") + (app ? " compact" : "")}
        onDragOver={event => { event.preventDefault(); setDragging(true); }}
        onDragLeave={event => {
          if (!(event.relatedTarget instanceof Node) || !event.currentTarget.contains(event.relatedTarget)) setDragging(false);
        }}
        onDrop={event => {
          event.preventDefault();
          setDragging(false);
          void read(Array.from(event.dataTransfer.files));
        }}>
        <span className="import-symbol"><Icon name="upload" size={22} /></span>
        <div>
          <h2>{busy ? t("Processing…", "处理中…") : app ? t("Drop store reports here", "将商店报表拖到这里")
            : t("Drop reports to create your year in review", "拖入报表，生成年度应用成绩单")}</h2>
          <p>{t("Apple daily sales (.tsv, .txt, .gz) or Google Play installs overview (.csv) · 16 MB",
            "Apple 销售日报（TSV、TXT、GZ）或 Google Play 安装概览（CSV）· 16 MB")}</p>
        </div>
        <button className="btn primary" disabled={busy} onClick={() => picker.current?.click()}>
          {t("Choose files", "选择文件")}
        </button>
        <input hidden type="file" multiple ref={picker} accept=".csv,.tsv,.txt,.gz"
          onChange={event => {
            void read(Array.from(event.target.files ?? []));
            event.target.value = "";
          }} />
      </div>
      <p className="import-privacy">
        {t("Files stay on this device. Export a PNG without saving, or save app details and daily totals in this browser for next time.",
          "文件仅在本机解析，无需保存即可导出 PNG。选择保存后，当前浏览器会保留应用信息和每日汇总。")}
      </p>
      {storage === "blocked" && <p role="alert">{t("Local storage unavailable. Preview is available.", "浏览器存储不可用，仍可预览。")}</p>}
      {error && <p role="alert">{error}</p>}
      {notice && <p role="status">{notice}</p>}
    </section>
    {!app && !busy && <div className="import-examples">
      {examples.map(example => <button key={example.platform} onClick={() => {
        const file = sampleFile(example);
        void read([file], file);
      }}>
        <span className="import-example-title">
          <i className={"g-dot " + example.platform} />{example.title}
        </span>
        <span className="import-spark">
          <Sparkline values={example.values} color={"var(--src-" + example.platform + ")"} />
        </span>
        <span>{example.type} · {example.format}</span>
        <strong>{t("Try sample", "查看样例")} <Icon name="next" size={14} /></strong>
      </button>)}
    </div>}
    {app && <section className="card import-chart">
      <div className="import-toolbar">
        <h2>{source}</h2>
        {appPicker}
        {preview && <button className="btn" disabled={busy} onClick={() => {
          setRecapFrom(undefined);
          setPreview(undefined);
          setError("");
          setNotice("");
        }}>{t("Close preview", "关闭预览")}</button>}
        {preview?.sample && <button className="btn" onClick={() => download(preview.sample!)}>
          {t("Download sample", "下载样例")}
        </button>}
        {!preview && <button className="btn danger" disabled={busy} onClick={() => update(null)}>
          {t("Delete report", "删除报表")}
        </button>}
        <button ref={create} className="btn primary" disabled={busy} onClick={() => {
          setRecapFrom(location.key);
          navigate(location.pathname, { state: { recapFrom: location.key } });
        }}>
          {t("Create recap", "生成成绩单")} <Icon name="next" size={15} />
        </button>
      </div>
      {preview && changes && <div className="import-plan">
        <div>
          <span>{t("Files", "文件")} {preview.files} · {t("Apps", "应用")} {reports.length}</span>
          {preview.ignored > 0 && <span> · {t("Skipped rows outside download types", "已跳过非下载类型记录")} {preview.ignored}</span>}
          {preview.duplicates > 0 && <span> · {t("Repeated days in files", "文件内重复日期")} {preview.duplicates}</span>}
          <p>{t("Selected app", "当前应用")} · {t("New days", "新增日期")} {changes.added} · {t("Unchanged", "相同")} {changes.duplicates}
            {" · "}{t("Changed", "有变化")} {changes.replaced}</p>
          {previous && <p>{t("The preview uses these files only. To include saved days, save the app and open its saved report.",
            "预览只统计本次文件。要包含已存日期，请保存当前应用后打开已保存的报表。")}</p>}
        </div>
        <button className="btn" disabled={busy || storage !== "available" || !changes.added && !changes.replaced}
          onClick={() => update(changes.report)}>
          {changes.added || changes.replaced ? t("Save selected app", "保存当前应用") : t("Already saved", "已保存")}
        </button>
      </div>}
      <ReportChart key={keyOf(app) + (preview ? "-preview" : "-saved")} app={app} />
    </section>}
  </div>;
}
