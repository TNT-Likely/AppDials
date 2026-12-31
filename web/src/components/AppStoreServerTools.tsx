import { useState } from "react";
import { post } from "../api";
import { t } from "../i18n";
import { Select } from "./controls";
import { DataTable } from "./ui";

type Environment = "production" | "sandbox";
type Cursor = { start: string; end: string; next: string | null };

export default function AppStoreServerTools({ app, changed }: { app: string; changed: () => void }) {
  const [environment, setEnvironment] = useState<Environment>("production");
  const [replay, setReplay] = useState<Cursor>();
  const [transaction, setTransaction] = useState("");
  const [result, setResult] = useState<Record<string, unknown>[]>([]);
  const [lookupCursor, setLookupCursor] = useState<string | null>(null);
  const [pending, setPending] = useState(false);
  const [feedback, setFeedback] = useState("");
  const [error, setError] = useState("");

  async function recover(continuing: boolean) {
    setPending(true);
    setError("");
    setFeedback("");
    const now = Date.now() - 1000;
    const range = continuing && replay ? replay : {
      start: new Date(now - 7 * 86400000).toISOString(),
      end: new Date(now).toISOString(),
      next: null,
    };
    try {
      const page = await post<{ received: number; saved: number; cursor: string | null }>(
        "/api/data/app-store-server/replay",
        { app, environment, start: range.start, end: range.end, cursor: range.next },
      );
      setReplay({ ...range, next: page.cursor });
      setFeedback(t(`Verified ${page.received} events, saved ${page.saved} new events.`,
        `已验证 ${page.received} 条通知，新增归档 ${page.saved} 条。`));
      changed();
    } catch (err) {
      setError((err as Error).message);
    } finally {
      setPending(false);
    }
  }

  async function lookup(continuing: boolean) {
    setPending(true);
    setError("");
    setFeedback("");
    try {
      const page = await post<{ records: Record<string, unknown>[]; cursor: string | null }>(
        "/api/data/app-store-server/transactions",
        { app, environment, transaction_id: transaction.trim(), cursor: continuing ? lookupCursor : null },
      );
      setResult(page.records);
      setLookupCursor(page.cursor);
      if (!page.records.length) setFeedback(t("No matching transactions.", "没有查到交易记录。"));
    } catch (err) {
      setError((err as Error).message);
    } finally {
      setPending(false);
    }
  }

  return <details className="catalog-import">
    <summary>{t("Notification history & transaction lookup", "通知补采与交易查询")}</summary>
    <div className="catalog-actions">
      <Select value={environment} aria-label={t("App Store environment", "App Store 环境")} disabled={pending}
        options={[{ value: "production", label: t("Production", "生产") }, { value: "sandbox", label: t("Sandbox", "沙盒") }]}
        onChange={value => {
          setEnvironment(value as Environment);
          setReplay(undefined);
          setLookupCursor(null);
          setResult([]);
          setError("");
          setFeedback("");
        }} />
      <button type="button" className="btn" disabled={pending} onClick={() => void recover(false)}>
        {t("Recover 7 days of notifications", "补采近 7 天通知")}
      </button>
      {replay?.next && <button type="button" className="btn" disabled={pending} onClick={() => void recover(true)}>
        {t("Continue recovery", "继续补采")}
      </button>}
    </div>
    <form className="catalog-actions" onSubmit={event => {
      event.preventDefault();
      if (transaction.trim()) void lookup(false);
    }}>
      <input className="ui-field" aria-label={t("Transaction ID", "交易 ID")} maxLength={120}
        disabled={pending} value={transaction} autoComplete="off"
        placeholder={t("Known transaction ID", "已知交易 ID")}
        onChange={event => {
          setTransaction(event.target.value);
          setResult([]);
          setLookupCursor(null);
        }} />
      <button type="submit" className="btn" disabled={pending || !transaction.trim()}>{t("Look up", "查询")}</button>
      {lookupCursor && <button type="button" className="btn" disabled={pending} onClick={() => void lookup(true)}>
        {t("Next result page", "下一页")}
      </button>}
    </form>
    {pending && <p role="status">{t("Requesting Apple…", "正在向 Apple 请求…")}</p>}
    {feedback && <p role="status">{feedback}</p>}
    {error && <p role="alert" className="repair-error">{error}</p>}
    {result.length > 0 && <DataTable open columns={[
      t("Product", "商品"), t("Purchase date", "购买日期"), t("Expires", "到期日"),
      t("Revoked", "撤销日期"), t("Currency", "币种"),
    ]} rows={result.map(row => ["product_id", "purchased_at", "expires_at", "revoked_at", "currency"]
      .map(key => String(row[key] ?? "—")))} />}
  </details>;
}
