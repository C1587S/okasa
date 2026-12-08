// Write one self-contained HTML page for review: inline CSS, inline module, inline payload.
// Usage: node scripts/demo.mjs [payload.json] [out.html]
import { mkdirSync, readFileSync, writeFileSync } from "node:fs";
import { dirname, resolve } from "node:path";
import { fileURLToPath } from "node:url";

const here = dirname(fileURLToPath(import.meta.url));
const repo = resolve(here, "../..");
const viewerDir = resolve(repo, "src/okasa/_static/viewer");
const payloadPath = resolve(process.argv[2] ?? resolve(repo, "tests/fixtures/view/sample.payload.json"));
const outPath = resolve(process.argv[3] ?? resolve(repo, "_review/viewer/sample.html"));

const js = readFileSync(resolve(viewerDir, "viewer.js"), "utf8");
const css = readFileSync(resolve(viewerDir, "viewer.css"), "utf8");
const payload = JSON.stringify(JSON.parse(readFileSync(payloadPath, "utf8")));

// Inside inline code, "</script" and "<!--" would end or confuse the element.
const safeJs = js.replace(/<\/script/gi, "<\\/script").replace(/<!--/g, "<\\!--");
const safeCss = css.replace(/<\/style/gi, "<\\/style");
// In JSON "<" can always be written as <.
const safeJson = payload.replace(/</g, "\\u003c").split("\u2028").join("\\u2028").split("\u2029").join("\\u2029");
const html = `<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>Okasa viewer review page</title>
<style>html,body{margin:0;height:100%}[data-okasa-viewer]{height:100vh}</style>
<style>${safeCss}</style>
</head>
<body>
<div data-okasa-viewer></div>
<script type="application/json" data-okasa-payload>${safeJson}</script>
<script type="module">${safeJs}</script>
</body>
</html>
`;
mkdirSync(dirname(outPath), { recursive: true });
writeFileSync(outPath, html);
console.log(`wrote ${outPath} (${html.length} bytes)`);
