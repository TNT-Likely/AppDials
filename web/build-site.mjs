import { copyFile, mkdir, readFile, rm, writeFile } from "node:fs/promises";

const output = new URL("../.cache/pages/AppDials/", import.meta.url);
await mkdir(new URL("images/", output), { recursive: true });
for (const page of ["overview", "revenue", "all-apps"]) {
  for (const suffix of ["", "-zh"]) {
    const name = page + suffix + ".png";
    await copyFile(new URL("../docs/images/" + name, import.meta.url), new URL("images/" + name, output));
  }
}

// Only self-hosted installations have an installable app shell.
const index = new URL("index.html", output);
const html = await readFile(index, "utf8");
await writeFile(index, html.replace(/<link rel="manifest"[^>]+>/, ""));
for (const file of ["manifest.json", "sw.js"]) await rm(new URL(file, output), { force: true });
