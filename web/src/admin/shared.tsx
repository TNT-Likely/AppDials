/** 管理页共用的小件：消息条、凭据表单（由 Provider 声明驱动渲染）。 */

import { useEffect, useRef, useState, type ReactNode } from "react";
import { Icon } from "../components/Icon";
import { t } from "../i18n";
import { localField } from "./fields";
import { adminMessage } from "./messages";
import type { FieldSpec } from "./types";
import "./admin.css";

export function useMessage() {
  const [msg, setMsg] = useState<{ kind: "ok" | "err"; text: string } | null>(null);
  const show = (kind: "ok" | "err", text: string) => setMsg({ kind, text });
  useEffect(() => {
    if (msg?.kind !== "ok") return;
    const timer = window.setTimeout(() => setMsg(null), 4000);
    return () => window.clearTimeout(timer);
  }, [msg]);
  const node = msg ? (
    <div className={`admin-msg ${msg.kind}`} role={msg.kind === "err" ? "alert" : "status"}>
      {adminMessage(msg.text)}
    </div>
  ) : null;
  return { show, node };
}

export function run(show: (k: "ok" | "err", t: string) => void,
                    fn: () => Promise<void>, okText = t("Saved", "已保存")) {
  fn().then(() => show("ok", okText),
            (e: Error) => show("err", e.message));
}

/**
 * 凭据表单——完全由后端的字段声明渲染，加数据源不改这里一行。
 * file 类型在浏览器里读出文本内容提交（.p8 / service-account.json 都是文本）。
 */
function CredentialFile({ onRead }: { onRead: (contents: string) => void }) {
  const [name, setName] = useState("");
  const [error, setError] = useState(false);
  const input = useRef<HTMLInputElement>(null);
  return <>
    <span className="credential-file">
      <input ref={input} type="file" onChange={async e => {
        const file = e.target.files?.[0];
        if (!file) return;
        setError(false);
        try {
          const text = await file.text();
          if (input.current?.files?.[0] !== file) return;
          setName(file.name);
          onRead(text);
        } catch {
          if (input.current?.files?.[0] === file) setError(true);
        }
      }} />
      <Icon name="upload" size={15} />
      <span>{name || t("Choose a file", "选择文件")}</span>
    </span>
    {error && <span role="alert">{t("Could not read the file.", "无法读取该文件。")}</span>}
  </>;
}

export function CredentialFields({ type, fields, values, onChange, isEdit }: {
  type: string;
  fields: FieldSpec[];
  values: Record<string, string>;
  onChange: (key: string, value: string) => void;
  isEdit: boolean;
}) {
  const localized = fields.map((field) => localField(field, type));
  return (
    <>
      {localized.map((f) => (
        <label className="admin-field" key={f.key}>
          <span className="af-label">
            {f.label}
            {f.required && <em>*</em>}
          </span>
          {f.type === "file" ? (
            <span className="af-file">
              <CredentialFile key={type} onRead={text => onChange(f.key, text)} />
              {isEdit && values[f.key] === "******" && (
                <span className="af-note">
                  {t("A file is already saved. Choose a new file to replace it.", "已配置，选择新文件即可替换。")}
                </span>
              )}
            </span>
          ) : (
            <input
              type={f.type === "secret" ? "password" : "text"}
              value={values[f.key] ?? ""}
              placeholder={f.placeholder || (isEdit && f.type === "secret" ? t("Keep the current value", "不改请留原样") : "")}
              onChange={(e) => onChange(f.key, e.target.value)}
            />
          )}
          {f.help && <span className="af-help">{f.help}</span>}
        </label>
      ))}
    </>
  );
}

export function AdminSection({ title, children, actions }: {
  title: string; children: ReactNode; actions?: ReactNode;
}) {
  return (
    <section className="card admin-section">
      <header className="admin-sec-head">
        <h3>{title}</h3>
        {actions}
      </header>
      {children}
    </section>
  );
}

export const STATUS_MARK: Record<string, string> = {
  ok: "✔", partial: "⚠", failed: "✘", skipped: "⊘", running: "▶",
};

/** 后端所有时间都带 Z（UTC）；这里按浏览器本地时区格式化。
 *  切字符串显示会把 UTC 当本地时间读（实测差 8 小时），必须走 Date。 */
export const fmtTime = (iso: string | null | undefined): string => {
  if (!iso) return "—";
  const d = new Date(iso);
  if (isNaN(d.getTime())) return iso.slice(5, 16);
  const p = (n: number) => String(n).padStart(2, "0");
  return `${p(d.getMonth() + 1)}-${p(d.getDate())} ${p(d.getHours())}:${p(d.getMinutes())}`;
};

export const fmtClock = (iso: string | null | undefined): string => {
  if (!iso) return "";
  const d = new Date(iso);
  if (isNaN(d.getTime())) return iso.slice(11, 19);
  const p = (n: number) => String(n).padStart(2, "0");
  return `${p(d.getHours())}:${p(d.getMinutes())}:${p(d.getSeconds())}`;
};
