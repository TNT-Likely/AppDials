import { copyFile, mkdir, readFile, rm, writeFile } from "node:fs/promises";

const output = new URL("../.cache/pages/AppDials/", import.meta.url);
await mkdir(new URL("images/", output), { recursive: true });
for (const page of ["overview", "revenue", "all-apps", "recap"]) {
  for (const suffix of ["", "-zh"]) {
    const name = page + suffix + ".png";
    await copyFile(new URL("../docs/images/" + name, import.meta.url), new URL("images/" + name, output));
  }
}

// Link previews read the static HTML before the app can render a route.
const title = "AppDials — Free yearly app recaps and self-hosted analytics";
const description = "Turn App Store or Google Play reports into a shareable PNG in your browser. No sign-up or server needed. Your files stay on your device.";
const metadata = `<meta name="description" content="${description}" />
    <meta property="og:type" content="website" />
    <meta property="og:title" content="${title}" />
    <meta property="og:description" content="${description}" />
    <meta property="og:image" content="https://tnt-likely.github.io/AppDials/images/recap.png" />
    <meta property="og:image:width" content="1280" />
    <meta property="og:image:height" content="720" />
    <meta property="og:image:alt" content="A yearly app recap created with sample data in AppDials" />
    <meta name="twitter:card" content="summary_large_image" />`;

const index = new URL("index.html", output);
const html = await readFile(index, "utf8");
// Only self-hosted installations have an installable app shell.
await writeFile(index, html
  .replace(/<link rel="manifest"[^>]+>/, "")
  .replace(/<meta name="description"[^>]+>/, metadata));
for (const file of ["manifest.json", "sw.js"]) await rm(new URL(file, output), { force: true });
