// Developer tool. Drives a real headless Chrome through the DevTools protocol. Never part of the bundle.
//
// It talks to a LOCAL browser on 127.0.0.1 (a loopback test connection, not a runtime call of the product)
// with Node's built-in WebSocket and fetch. It injects no script element, so it works under the page policy.
//
// Usage (from frontend/, Node 22 or newer):
//   node scripts/interact.mjs export <page.html> <out-dir>    click the SVG and PNG buttons, read the blobs back,
//                                                            assert no securitypolicyviolation, write export_policy.svg
//   node scripts/interact.mjs tour   <page.html> <out-dir>    real keys and mouse: Tab, arrows, Enter, "/", chip, click, "?"
//   node scripts/interact.mjs fit    <page.html>...           print the first-view and the "f" (fit) zoom of each page
//   node scripts/interact.mjs first  <page.html>...           first view: zoom, nodes fully visible, cut by the canvas edge, covered by an overlay
//   node scripts/interact.mjs shot   <page.html> <png> [width height [state-json [actions]]]
//                                                            actions, separated by ;;: fit, drag:<node id>[+<inner selector>]:<dx>:<dy>, dragat:<x>:<y>:<dx>:<dy> (screen pixels), key:<character>, eval:<js>, wait:<ms>
//
// Environment: CHROME (path of the browser), WIDTH and HEIGHT (default 1600 and 1000).
// The browser profile is a temporary folder next to the output. It is deleted at the end.

import { spawn } from "node:child_process";
import { mkdirSync, mkdtempSync, rmSync, writeFileSync } from "node:fs";
import { createServer } from "node:net";
import { join, resolve } from "node:path";
import { setTimeout as sleep } from "node:timers/promises";
import { pathToFileURL } from "node:url";

const CHROME = process.env.CHROME ?? "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome";
const WIDTH = Number(process.env.WIDTH ?? 1600);
const HEIGHT = Number(process.env.HEIGHT ?? 1000);

function freePort() {
  return new Promise((ok, fail) => {
    const s = createServer();
    s.listen(0, "127.0.0.1", () => {
      const { port } = s.address();
      s.close(() => ok(port));
    });
    s.on("error", fail);
  });
}

/** Start Chrome, connect to its page target. Returns a small client. */
async function launch(profileRoot, width = WIDTH, height = HEIGHT) {
  mkdirSync(profileRoot, { recursive: true });
  const profile = mkdtempSync(join(profileRoot, "chrome-profile-"));
  const port = await freePort();
  const proc = spawn(
    CHROME,
    ["--headless=new", "--disable-gpu", "--hide-scrollbars", `--remote-debugging-port=${port}`, `--user-data-dir=${profile}`, `--window-size=${width},${height}`, "--no-first-run", "--no-default-browser-check", "about:blank"],
    { stdio: "ignore" },
  );
  let target = null;
  for (let i = 0; i < 80 && !target; i++) {
    await sleep(250);
    try {
      const list = await (await fetch(`http://127.0.0.1:${port}/json`)).json();
      target = list.find((t) => t.type === "page");
    } catch {
      /* not up yet */
    }
  }
  if (!target) throw new Error("Chrome did not start");
  const ws = new WebSocket(target.webSocketDebuggerUrl);
  await new Promise((ok, fail) => {
    ws.onopen = ok;
    ws.onerror = () => fail(new Error("websocket failed"));
  });
  let id = 0;
  const pending = new Map();
  ws.onmessage = (m) => {
    const msg = JSON.parse(m.data);
    if (msg.id && pending.has(msg.id)) {
      const { ok, fail } = pending.get(msg.id);
      pending.delete(msg.id);
      msg.error ? fail(new Error(`${msg.error.message}`)) : ok(msg.result);
    }
  };
  const send = (method, params = {}) =>
    new Promise((ok, fail) => {
      const n = ++id;
      pending.set(n, { ok, fail });
      ws.send(JSON.stringify({ id: n, method, params }));
    });
  const client = {
    send,
    async close() {
      try {
        ws.close();
      } catch {
        /* ignore */
      }
      proc.kill("SIGKILL");
      await sleep(300);
      rmSync(profile, { recursive: true, force: true });
    },
    /** Evaluate an expression in the page. Awaits promises. Returns the value. */
    async eval(expression) {
      const r = await send("Runtime.evaluate", { expression, awaitPromise: true, returnByValue: true });
      if (r.exceptionDetails) throw new Error(`page error: ${r.exceptionDetails.exception?.description ?? r.exceptionDetails.text}`);
      return r.result.value;
    },
    async open(file, hash = "") {
      await send("Page.enable");
      await send("Emulation.setDeviceMetricsOverride", { width, height, deviceScaleFactor: 1, mobile: false });
      await send("Page.navigate", { url: pathToFileURL(resolve(file)).href + hash });
      await client.waitFor(`document.querySelectorAll('.react-flow__node').length > 0`, Number(process.env.OPEN_TIMEOUT ?? 20000));
      await sleep(1200); // layout and the first fit
    },
    async waitFor(expr, ms = 8000) {
      const t0 = Date.now();
      while (Date.now() - t0 < ms) {
        if (await client.eval(`Boolean(${expr})`)) return;
        await sleep(100);
      }
      throw new Error(`timeout waiting for ${expr}`);
    },
    async key(key, { code = key, vk = 0, text, modifiers = 0 } = {}) {
      const base = { key, code, windowsVirtualKeyCode: vk, nativeVirtualKeyCode: vk, modifiers };
      await send("Input.dispatchKeyEvent", { type: text ? "keyDown" : "rawKeyDown", ...base, text });
      await send("Input.dispatchKeyEvent", { type: "keyUp", ...base });
    },
    async type(text) {
      await send("Input.insertText", { text });
    },
    async click(selector) {
      const r = await client.eval(`(() => { const e = document.querySelector(${JSON.stringify(selector)}); if (!e) return null; const b = e.getBoundingClientRect(); return {x: b.x + b.width / 2, y: b.y + b.height / 2}; })()`);
      if (!r) throw new Error(`no element for ${selector}`);
      for (const type of ["mouseMoved", "mousePressed", "mouseReleased"]) {
        await send("Input.dispatchMouseEvent", { type, x: r.x, y: r.y, button: "left", buttons: type === "mousePressed" ? 1 : 0, clickCount: type === "mouseMoved" ? 0 : 1 });
      }
    },
    /** Drag from the point x, y on the screen by dx, dy pixels. */
    async dragAt(x, y, dx, dy) {
      const at = (type, px, py, buttons) => send("Input.dispatchMouseEvent", { type, x: px, y: py, button: "left", buttons, clickCount: type === "mouseMoved" ? 0 : 1 });
      await at("mouseMoved", x, y, 0);
      await at("mousePressed", x, y, 1);
      for (let i = 1; i <= 8; i++) {
        await at("mouseMoved", x + (dx * i) / 8, y + (dy * i) / 8, 1);
        await sleep(40);
      }
      await at("mouseReleased", x + dx, y + dy, 0);
    },
    /** Drag an element with the mouse by dx, dy screen pixels. */
    async drag(selector, dx, dy) {
      const r = await client.eval(`(() => { const e = document.querySelector(${JSON.stringify(selector)}); if (!e) return null; const b = e.getBoundingClientRect(); return {x: b.x + b.width / 2, y: b.y + b.height / 2}; })()`);
      if (!r) throw new Error(`no element for ${selector}`);
      const at = (type, x, y, buttons) => send("Input.dispatchMouseEvent", { type, x, y, button: "left", buttons, clickCount: type === "mouseMoved" ? 0 : 1 });
      await at("mouseMoved", r.x, r.y, 0);
      await at("mousePressed", r.x, r.y, 1);
      for (let i = 1; i <= 8; i++) {
        await at("mouseMoved", r.x + (dx * i) / 8, r.y + (dy * i) / 8, 1);
        await sleep(40);
      }
      await at("mouseReleased", r.x + dx, r.y + dy, 0);
    },
    async shot(file) {
      const { data } = await send("Page.captureScreenshot", { format: "png" });
      writeFileSync(file, Buffer.from(data, "base64"));
      console.log(`wrote ${file}`);
    },
    scale: () => client.eval(`(() => { const v = document.querySelector('.react-flow__viewport'); return v ? new DOMMatrixReadOnly(getComputedStyle(v).transform).a : null; })()`),
  };
  return client;
}

const TAB = { code: "Tab", vk: 9 };

async function cmdExport(page, outDir) {
  mkdirSync(outDir, { recursive: true });
  const c = await launch(join(outDir, ".profile"));
  try {
    await c.open(page);
    const csp = await c.eval(`document.querySelector('meta[http-equiv="Content-Security-Policy"]')?.content ?? null`);
    console.log("policy:", csp);
    await c.eval(`(() => {
      window.__violations = [];
      document.addEventListener('securitypolicyviolation', (e) => window.__violations.push(e.violatedDirective + ' ' + e.blockedURI));
      window.__blobs = [];
      const orig = URL.createObjectURL.bind(URL);
      URL.createObjectURL = (b) => { window.__blobs.push(b); return orig(b); };
      return true;
    })()`);
    // SVG
    await c.eval(`(() => { [...document.querySelectorAll('.okasa-menubtn')].find((b) => /^Export/.test(b.textContent)).click(); })()`);
    await c.waitFor(`document.querySelector('.okasa-menu')`);
    await c.eval(`[...document.querySelectorAll('.okasa-menu [role="menuitem"]')].find((b) => /SVG/.test(b.textContent)).click()`);
    await c.waitFor(`window.__blobs.some((b) => b.type.startsWith('image/svg'))`);
    const svg = await c.eval(`window.__blobs.find((b) => b.type.startsWith('image/svg')).text()`);
    const parsed = await c.eval(`(() => { const d = new DOMParser().parseFromString(${JSON.stringify(svg)}, 'image/svg+xml'); return { error: d.getElementsByTagName('parsererror').length, root: d.documentElement.localName, texts: d.getElementsByTagName('text').length, foreign: d.getElementsByTagName('foreignObject').length, scripts: d.getElementsByTagName('script').length }; })()`);
    writeFileSync(join(outDir, "export_policy.svg"), svg);
    // PNG
    const before = await c.eval(`window.__blobs.length`);
    await c.eval(`(() => { [...document.querySelectorAll('.okasa-menubtn')].find((b) => /^Export/.test(b.textContent)).click(); })()`);
    await c.waitFor(`document.querySelector('.okasa-menu')`);
    await c.eval(`[...document.querySelectorAll('.okasa-menu [role="menuitem"]')].find((b) => /PNG/.test(b.textContent)).click()`);
    await c.waitFor(`window.__blobs.slice(${before}).some((b) => b.type === 'image/png')`, 20000);
    const png = await c.eval(`(() => { const b = window.__blobs.slice(${before}).find((x) => x.type === 'image/png'); return { size: b.size, type: b.type }; })()`);
    // Save the real PNG blob too, so it can be looked at next to a screenshot of the same view.
    const dataUrl = await c.eval(`new Promise((ok) => { const b = window.__blobs.slice(${before}).find((x) => x.type === 'image/png'); const fr = new FileReader(); fr.onload = () => ok(fr.result); fr.readAsDataURL(b); })`);
    writeFileSync(join(outDir, "export_policy_blob.png"), Buffer.from(String(dataUrl).split(",")[1], "base64"));
    const violations = await c.eval(`window.__violations`);
    const result = { svgBytes: svg.length, parsed, png, violations };
    console.log(JSON.stringify(result, null, 1));
    const ok = parsed.error === 0 && parsed.root === "svg" && parsed.foreign === 0 && parsed.scripts === 0 && png.size > 0 && violations.length === 0;
    console.log(ok ? "EXPORT OK under the page policy" : "EXPORT FAILED");
    process.exitCode = ok ? 0 : 1;
  } finally {
    await c.close();
    rmSync(join(outDir, ".profile"), { recursive: true, force: true });
  }
}

async function cmdTour(page, outDir) {
  mkdirSync(outDir, { recursive: true });
  const c = await launch(join(outDir, ".profile"));
  const p = (n) => join(outDir, `tour_${n}.png`);
  const active = () => c.eval(`(() => { const a = document.activeElement; return a ? { tag: a.tagName, id: a.dataset?.id ?? null, cls: String(a.className).slice(0, 60) } : null; })()`);
  try {
    await c.open(page);
    console.log("first view scale:", await c.scale());
    await c.shot(p("00_open"));
    // Tab from the page start through the toolbar to the first node.
    let a = null;
    for (let i = 0; i < 60; i++) {
      await c.key("Tab", TAB);
      a = await active();
      if (a?.cls.includes("react-flow__node")) break;
    }
    console.log("Tab reached:", a);
    await sleep(150);
    await c.shot(p("01_tab_focus"));
    // The key along the flow moves from an open frame to its first member: down in TB, right in LR.
    await c.key("ArrowDown", { code: "ArrowDown", vk: 40 });
    await sleep(250);
    if (a?.id === (await active())?.id) await c.key("ArrowRight", { code: "ArrowRight", vk: 39 });
    await sleep(250);
    console.log("ArrowRight went to:", await active());
    await c.shot(p("02_arrow_neighbour"));
    // Enter on a group collapses it.
    const group = await c.eval(`document.querySelector('.react-flow__node .dn-frame')?.closest('.react-flow__node').dataset.id ?? null`);
    await c.eval(`document.querySelector('.react-flow__node[data-id=${JSON.stringify(group)}]').focus()`);
    await c.key("Enter", { code: "Enter", vk: 13, text: "\r" });
    await sleep(900);
    console.log("Enter on group", group, "-> collapsed:", await c.eval(`!!document.querySelector('.react-flow__node[data-id=${JSON.stringify(group)}] .dn-collapsed')`));
    await c.shot(p("03_group_collapsed"));
    await c.key("Enter", { code: "Enter", vk: 13, text: "\r" });
    await sleep(900);
    // Search.
    await c.eval(`document.activeElement.blur()`);
    await c.key("/", { code: "Slash", vk: 191, text: "/" });
    await sleep(100);
    await c.type("surge");
    await sleep(400);
    await c.shot(p("04_search"));
    console.log("search results:", await c.eval(`document.querySelectorAll('.okasa-search-results li, .okasa-results li, [role="listbox"] [role="option"]').length`));
    await c.key("Escape", { code: "Escape", vk: 27 });
    await c.key("Escape", { code: "Escape", vk: 27 });
    await c.eval(`document.activeElement.blur()`);
    // g switches to the static figure and back.
    await c.key("g", { code: "KeyG", vk: 71, text: "g" });
    await sleep(700);
    console.log("figure view:", await c.eval(`!!document.querySelector('.okasa-figure svg')`));
    await c.shot(p("04b_figure"));
    await c.key("g", { code: "KeyG", vk: 71, text: "g" });
    await sleep(700);
    console.log("back to graph:", await c.eval(`!!document.querySelector('.react-flow__node')`));
    await c.shot(p("04c_graph_again"));
    // Trace by clicking a chip.
    await c.click(`.react-flow__node .dn-chip[data-dim="storm"]`);
    await sleep(500);
    await c.shot(p("05_trace_storm"));
    await c.key("Escape", { code: "Escape", vk: 27 });
    await sleep(300);
    // Select the surge job. The inspector shows its execution and runs sections.
    await c.click(`.react-flow__node[data-id="tracks"] .dn-label`);
    await sleep(600);
    console.log("after select (tour step 6):", JSON.stringify(await c.eval(`(() => { const es = [...document.querySelectorAll('.react-flow__edge')]; return { edges: es.length, dimmed: es.filter((e) => e.querySelector('.dn-dim')).length, trace: !!document.querySelector('.okasa-tracebar'), selected: document.querySelectorAll('.react-flow__node.selected').length }; })()`)));
    await c.shot(p("06_select_surge"));
    await c.eval(`(() => { const hs = [...document.querySelectorAll('.okasa-inspector h3')]; const insp = document.querySelector('.okasa-inspector'); const h = hs.find((x) => /runs/i.test(x.textContent)) ?? hs[hs.length - 1]; if (insp && h) insp.scrollTop = h.offsetTop - 20; return hs.map((x) => x.textContent); })()`).then((t) => console.log("inspector sections:", t));
    await sleep(300);
    await c.shot(p("07_inspector_runs"));
    await c.key("Escape", { code: "Escape", vk: 27 });
    await c.eval(`document.querySelector('.react-flow__pane')?.focus?.(); document.body.focus()`);
    await c.key("?", { code: "Slash", vk: 191, text: "?", modifiers: 8 });
    await sleep(400);
    await c.shot(p("08_help"));
  } finally {
    await c.close();
    rmSync(join(outDir, ".profile"), { recursive: true, force: true });
  }
}

async function cmdFit(pages) {
  const root = mkdtempSync(join(mkdirSync(resolve(".build"), { recursive: true }) ?? resolve(".build"), "fit-"));
  const c = await launch(root);
  try {
    for (const page of pages) {
      await c.open(page);
      const first = await c.scale();
      await c.eval(`document.body.focus()`);
      await c.key("f", { code: "KeyF", vk: 70, text: "f" });
      await sleep(600);
      const fit = await c.scale();
      console.log(`${page.split("/").pop()}  first view ${first?.toFixed(2)}  fit (f) ${fit?.toFixed(2)}`);
    }
  } finally {
    await c.close();
    rmSync(root, { recursive: true, force: true });
  }
}

/** The first view of each page. A node is "visible" when fully inside the free canvas (the canvas without its bottom 24 px band),
 *  "cut" when it only touches it, and "covered" when an overlay (minimap, help, menu, attribution) lies over it. */
async function cmdFirst(pages) {
  const root = mkdtempSync(join(mkdirSync(resolve(".build"), { recursive: true }) ?? resolve(".build"), "first-"));
  const c = await launch(root);
  const rows = [];
  try {
    for (const page of pages) {
      await c.open(page);
      const r = await c.eval(`(() => {
        const canvas = document.querySelector('.okasa-canvas').getBoundingClientRect();
        const free = { l: canvas.left, t: canvas.top, r: canvas.right, b: canvas.bottom - 24 };
        const over = [...document.querySelectorAll('.react-flow__minimap, .okasa-help, .okasa-menu, .okasa-sticky, .react-flow__attribution')].map((e) => e.getBoundingClientRect());
        const hit = (a, b) => a.left < b.right && a.right > b.left && a.top < b.bottom && a.bottom > b.top;
        let total = 0, visible = 0, cut = 0, covered = 0;
        document.querySelectorAll('.react-flow__node').forEach((n) => {
          const f = n.querySelector('.dn-node');
          if (!f) return;
          total++;
          const b = f.getBoundingClientRect();
          const inside = b.left >= free.l - 0.5 && b.right <= free.r + 0.5 && b.top >= free.t - 0.5 && b.bottom <= free.b + 0.5;
          const touches = b.left < free.r && b.right > free.l && b.top < free.b && b.bottom > free.t;
          const vis = { left: Math.max(b.left, free.l), right: Math.min(b.right, free.r), top: Math.max(b.top, free.t), bottom: Math.min(b.bottom, free.b) };
          if (touches && over.some((o) => hit(vis, o))) covered++;
          if (inside) visible++; else if (touches) cut++;
        });
        const v = document.querySelector('.react-flow__viewport');
        const zoom = new DOMMatrixReadOnly(getComputedStyle(v).transform).a;
        return { zoom: Number(zoom.toFixed(2)), total, visible, cut, covered, hint: document.querySelector('.okasa-hint')?.textContent ?? null, width: innerWidth, height: innerHeight };
      })()`);
      rows.push({ page: page.split("/").pop(), ...r });
      console.log(JSON.stringify({ page: page.split("/").pop(), ...r }));
    }
  } finally {
    await c.close();
    rmSync(root, { recursive: true, force: true });
  }
  return rows;
}

async function cmdShot(page, png, w, h, state, action) {
  const root = mkdtempSync(join(mkdirSync(resolve(".build"), { recursive: true }) ?? resolve(".build"), "shot-"));
  const c = await launch(root, Number(w ?? WIDTH), Number(h ?? HEIGHT));
  try {
    const hash = state ? `#okasa=${Buffer.from(state).toString("base64url")}` : "";
    await c.open(page, hash);
    // Actions, separated by ;;: fit, drag:<node id>[+<inner selector>]:<dx>:<dy>, dragat:<x>:<y>:<dx>:<dy> (screen pixels), key:<character>, eval:<js>, wait:<ms>.
    for (const act of (action ?? "").split(";;").filter(Boolean)) {
      const [kind, ...rest] = act.split(":");
      if (kind === "fit") {
        await c.eval(`[...document.querySelectorAll('button')].find((b) => b.textContent.trim() === 'Fit' && b.closest('.okasa-actions'))?.click()`);
        await sleep(900);
      } else if (kind === "drag") {
        // The id may carry an inner selector after a plus sign: equity+.dn-label grabs the label, not a chip.
        const [target, dx, dy] = rest;
        const [id, inner] = target.split("+");
        await c.drag(`.react-flow__node[data-id="${id}"]${inner ? " " + inner : ""}`, Number(dx), Number(dy));
        await sleep(500);
      } else if (kind === "dragat") {
        const [x, y, dx, dy] = rest.map(Number);
        await c.dragAt(x, y, dx, dy);
        await sleep(500);
      } else if (kind === "key") {
        await c.key(rest[0], { code: "Key" + rest[0].toUpperCase(), vk: rest[0].toUpperCase().charCodeAt(0), text: rest[0] });
        await sleep(1800);
      } else if (kind === "eval") {
        console.log(JSON.stringify(await c.eval(rest.join(":"))));
      } else if (kind === "wait") {
        await sleep(Number(rest[0]));
      }
    }
    await c.shot(png);
  } finally {
    await c.close();
    rmSync(root, { recursive: true, force: true });
  }
}

async function cmdEdges(page, outDir) {
  mkdirSync(outDir, { recursive: true });
  const count = `(() => { const es = [...document.querySelectorAll('.react-flow__edge')]; const paths = es.map((e) => (e.querySelector('path.react-flow__edge-path')?.getAttribute('d') ?? '').length); return { edges: es.length, emptyPaths: paths.filter((n) => n < 4).length, minPath: Math.min(...paths, 1e9), nodes: document.querySelectorAll('.react-flow__node').length, selected: document.querySelectorAll('.react-flow__node.selected').length }; })()`;
  for (const how of ["keyboard", "search", "click"]) {
    const c = await launch(join(outDir, `.profile-${how}`));
    try {
      await c.open(page);
      await sleep(600);
      console.log(how, "before:", JSON.stringify(await c.eval(count)));
      if (how === "keyboard") {
        await c.eval(`document.querySelector('.react-flow__node[data-id="surge"]').focus()`);
        await c.key("Enter", { code: "Enter", vk: 13, text: "\r" });
      } else if (how === "search") {
        await c.key("/", { code: "Slash", vk: 191, text: "/" });
        await c.type("Synthetic storm");
        await sleep(300);
        await c.key("Enter", { code: "Enter", vk: 13, text: "\r" });
      } else {
        await c.click(`.react-flow__node[data-id="tracks"] .dn-label`);
      }
      for (const ms of [50, 500, 2000]) {
        await sleep(ms === 50 ? 50 : ms - (ms === 500 ? 50 : 500));
        console.log(how, `+${ms}ms:`, JSON.stringify(await c.eval(count)));
      }
      await c.shot(join(outDir, `select_${how}.png`));
    } finally {
      await c.close();
      rmSync(join(outDir, `.profile-${how}`), { recursive: true, force: true });
    }
  }
}

const [cmd, ...args] = process.argv.slice(2);
try {
  if (cmd === "export") await cmdExport(args[0], args[1]);
  else if (cmd === "tour") await cmdTour(args[0], args[1]);
  else if (cmd === "fit") await cmdFit(args);
  else if (cmd === "first") await cmdFirst(args);
  else if (cmd === "shot") await cmdShot(...args);
  else if (cmd === "edges") await cmdEdges(args[0], args[1]);
  else console.log("usage: node scripts/interact.mjs export|tour|fit|shot ... (see the comment at the top of the file)");
} catch (e) {
  console.error(e);
  process.exitCode = 1;
}
process.exit(process.exitCode ?? 0);
