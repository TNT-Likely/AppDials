/** 系统：自检、备份、改密、版本。 */

import { useEffect, useState } from "react";
import { get, post } from "../api";
import { SourceLink, t } from "../i18n";
import { adminMessage } from "./messages";
import { AdminSection, run, useMessage } from "./shared";
import Automation from "./Automation";
import type { DoctorCheck } from "./types";

export default function SystemPage() {
  const [checks, setChecks] = useState<DoctorCheck[] | null>(null);
  const [checking, setChecking] = useState(false);
  const [pw, setPw] = useState({ current: "", next: "" });
  const [version, setVersion] = useState("");
  const [includeKey, setIncludeKey] = useState(false);
  const [importForce, setImportForce] = useState(false);
  const { show, node: msgNode } = useMessage();

  useEffect(() => {
    get<{ version: string }>("/api/system/version").then((v) => setVersion(v.version));
  }, []);

  const doctor = () => {
    setChecking(true);
    get<DoctorCheck[]>("/api/system/doctor")
      .then(setChecks, (e: Error) => show("err", e.message))
      .finally(() => setChecking(false));
  };

  const changePassword = () => run(show, async () => {
    await post("/api/auth/password", { current: pw.current, new: pw.next });
    setPw({ current: "", next: "" });
  }, t("Password changed", "密码已修改"));

  const doImport = (file: File) => run(show, async () => {
    const form = new FormData();
    form.append("file", file);
    const res = await fetch(`/api/system/import?force=${importForce}`, {
      method: "POST", body: form, credentials: "same-origin",
    });
    if (!res.ok) {
      const body = await res.json().catch(() => null);
      throw new Error(body?.error?.message ?? `HTTP ${res.status}`);
    }
  }, t(
    "Import complete. Restart the container (docker compose restart), then refresh this page.",
    "导入完成。建议重启容器（docker compose restart）后刷新页面。",
  ));

  return (
    <>
      {msgNode}
      <AdminSection
        title={t("Diagnostics", "自检（doctor）")}
        actions={<button className="btn" disabled={checking} onClick={doctor}>
          {checking ? t("Checking…", "检查中…") : t("Run checks", "运行自检")}</button>}
      >
        <p className="hint">
          {t("Run diagnostics and get suggested fixes. CLI command · ", "运行自检并查看修复建议。命令行 · ")}
          <code>python3 cli.py doctor</code>
        </p>
        {checks && (
          <div className="doctor-list">
            {checks.map((c, i) => (
              <div key={i} className={`doctor-row ${c.status}`}>
                <span className="d-mark">{{ ok: "✔", warn: "⚠", fail: "✘" }[c.status]}</span>
                <span className="d-name">{adminMessage(c.name)}</span>
                <span className="d-detail">{adminMessage(c.detail)}</span>
                {c.hint && <span className="d-hint">→ {adminMessage(c.hint)}</span>}
              </div>
            ))}
          </div>
        )}
      </AdminSection>

      <AdminSection title={t("Backup and restore", "备份")}>
        <p className="hint">
          {t(
            "The archive contains raw reports, a database snapshot and a manifest. Keep a copy off-site. ",
            "归档包含原始文件（raw/）、数据库快照和清单。建议异地保存一份副本。",
          )}
          <b>{t("The master key is excluded by default.", "默认不含加密主密钥。")}</b>
          {t(
            " Store it separately to restore encrypted credentials. Include it only for migration. Anyone with the archive and the key can decrypt your credentials.",
            "请单独保存主密钥，恢复加密凭据时需要它。仅在换机迁移时勾选包含主密钥。任何拿到归档和密钥的人都能解密凭据。",
          )}
        </p>
        <div className="admin-actions">
          <a className="btn primary"
             href={`/api/system/export?include_key=${includeKey}`}
             onClick={(e) => {
               // FileResponse 下载走原生导航拿不到 POST——用带 method 的 fetch 再触发下载
               e.preventDefault();
               fetch(`/api/system/export?include_key=${includeKey}`,
                     { method: "POST", credentials: "same-origin" })
                 .then((res) => {
                   if (!res.ok) throw new Error(t("Backup export failed", "备份导出失败"));
                   return res.blob();
                 })
                 .then((blob) => {
                   const url = URL.createObjectURL(blob);
                   const a = document.createElement("a");
                   a.href = url;
                   a.download = "appdials-backup.tar.gz";
                   a.click();
                   URL.revokeObjectURL(url);
                 }).catch((err: Error) => show("err", err.message));
             }}>
            {t("Export backup", "导出备份")}
          </a>
          <label className="af-inline">
            <input type="checkbox" checked={includeKey}
                   onChange={(e) => setIncludeKey(e.target.checked)} />
            {t("Include master key for migration", "含主密钥（换机迁移用）")}
          </label>
        </div>
        <div className="admin-actions" style={{ marginTop: 10 }}>
          <label className="btn file-action">
            {t("Import backup…", "导入备份…")}
            <input type="file" accept=".gz,.tar.gz"
                   onChange={(e) => {
                     const f = e.target.files?.[0];
                     if (f) doImport(f);
                     e.target.value = "";
                   }} />
          </label>
          <label className="af-inline">
            <input type="checkbox" checked={importForce}
                   onChange={(e) => setImportForce(e.target.checked)} />
            {t("Overwrite current data (destructive)", "覆盖当前数据（危险）")}
          </label>
        </div>
      </AdminSection>

      <Automation />

      <AdminSection title={t("Change password", "修改密码")}>
        <div className="admin-inline-form">
          <input type="password" placeholder={t("Current password", "当前密码")} value={pw.current}
                 onChange={(e) => setPw({ ...pw, current: e.target.value })} />
          <input type="password" placeholder={t("New password (8+ characters)", "新密码（至少 8 位）")} value={pw.next}
                 onChange={(e) => setPw({ ...pw, next: e.target.value })} />
          <button className="btn primary" disabled={!pw.current || pw.next.length < 8}
                  onClick={changePassword}>{t("Change password", "修改")}</button>
        </div>
      </AdminSection>

      <AdminSection title={t("About", "关于")}>
        <p className="hint">
          AppDials {version} · <SourceLink />
        </p>
      </AdminSection>
    </>
  );
}
