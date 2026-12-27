import { t } from "../i18n";
import { keyOf, type LocalReport } from "./parse";

const storeName = "reports";

function openStore(demo: boolean): Promise<IDBDatabase> {
  return new Promise((resolve, reject) => {
    const scope = demo ? "demo" : "dashboard";
    const request = indexedDB.open("appdials-imports-" + scope + ":" + location.pathname, 1);
    request.onupgradeneeded = () => request.result.createObjectStore(storeName);
    request.onsuccess = () => resolve(request.result);
    request.onerror = () => reject(request.error);
  });
}

export async function loadReports(demo: boolean): Promise<LocalReport[]> {
  const db = await openStore(demo);
  try {
    return await new Promise<LocalReport[]>((resolve, reject) => {
      const transaction = db.transaction(storeName);
      const request = transaction.objectStore(storeName).getAll();
      transaction.oncomplete = () => resolve(request.result);
      transaction.onabort = () => reject(transaction.error);
    });
  } finally {
    db.close();
  }
}

// A replacement or deletion must still match what this tab showed in its preview.
export async function changeReport(demo: boolean, previous: LocalReport | undefined, next: LocalReport | null) {
  const db = await openStore(demo);
  try {
    return await new Promise<void>((resolve, reject) => {
      const transaction = db.transaction(storeName, "readwrite");
      const store = transaction.objectStore(storeName);
      const key = keyOf(next ?? previous!);
      const request = store.get(key);
      let conflict = false;
      request.onsuccess = () => {
        if (JSON.stringify(request.result) !== JSON.stringify(previous)) {
          conflict = true;
          transaction.abort();
        } else if (next) store.put(next, key);
        else store.delete(key);
      };
      transaction.oncomplete = () => resolve();
      transaction.onabort = () => reject(new Error(conflict
        ? t("Another tab changed this report. Reload and try again.", "其他标签页修改了这份报表，请刷新后重试。")
        : t("Could not write to browser storage. Check available space.", "无法写入浏览器存储，请检查可用空间。")));
    });
  } finally {
    db.close();
  }
}
