import { readFileSync } from "node:fs";
import { resolve } from "node:path";
import { afterEach, beforeAll, describe, expect, it } from "vitest";
import { act, cleanup, fireEvent, waitFor } from "@testing-library/react";
import { pageWithState, scriptSafeJson } from "../src/download";
import { hiddenClosure, visibleGraph, withoutHidden } from "../src/graph";
import { mount, type ViewerHandle } from "../src/index";
import type { ViewPayload } from "../src/payload";
import { sanitizeIcon } from "../src/sanitize";
import { decodeHash, encodeHashLimited } from "../src/state";
import { ViewerStore } from "../src/store";
import { installDomMocks } from "./helpers";

const load = (name: string): ViewPayload => JSON.parse(readFileSync(resolve(process.cwd(), "../tests/fixtures/view-0.3", name), "utf8")) as ViewPayload;

beforeAll(installDomMocks);
let handle: ViewerHandle | null = null;
afterEach(() => {
  handle?.destroy();
  handle = null;
  cleanup();
  document.body.replaceChildren();
  location.hash = "";
});
const host = () => {
  const el = document.createElement("div");
  document.body.appendChild(el);
  return el;
};
const key = (el: Element, k: string, init: KeyboardEventInit = {}) =>
  act(() => {
    fireEvent.keyDown(el, { key: k, ...init });
  });

describe("marks and notes are view state", () => {
  it("round trip through the store and the URL hash, and drop ids the payload does not know", () => {
    const p = load("schema_style.payload.json");
    const store = new ViewerStore(p, { marks: { aggregate_ext: "m1", stats: "m4", ghost: "m2" }, notes: { aggregate_ext: "check the weights", "aggregate_ext->aggregated": "why here?", ghost: "x" } });
    const st = store.getState();
    expect(st.marks).toEqual({ aggregate_ext: "m1", stats: "m4" });
    expect(st.notes).toEqual({ aggregate_ext: "check the weights", "aggregate_ext->aggregated": "why here?" });
    const back = decodeHash(encodeHashLimited(st, { legend: false, inspector: true, view: "graph" }).hash)!;
    const again = new ViewerStore(p, back.state).getState();
    expect(again.marks).toEqual(st.marks);
    expect(again.notes).toEqual(st.notes);
  });

  it("draws a mark as the outline and the digit square, and m cycles it on the selected node", async () => {
    const el = host();
    handle = mount(el, load("schema_style.payload.json"), { state: { collapsed: [], selected: "reduced", marks: { aggregate_ext: "m2" } } });
    await waitFor(() => expect(el.querySelector('.react-flow__node[data-id="aggregate_ext"]')).not.toBeNull(), { timeout: 15000 });
    const aggregate_ext = el.querySelector<HTMLElement>('.react-flow__node[data-id="aggregate_ext"]')!;
    expect(aggregate_ext.dataset.mark).toBe("m2");
    expect(aggregate_ext.querySelector(".dn-mark-sq")!.textContent).toBe("2");
    key(el.querySelector(".okasa-root")!, "m");
    expect(handle.getState().marks).toEqual({ aggregate_ext: "m2", reduced: "m1" });
    key(el.querySelector(".okasa-root")!, "m");
    expect(handle.getState().marks!.reduced).toBe("m2");
    // The legend lists the marks under "Marks (view only)".
    key(el.querySelector(".okasa-root")!, "l");
    expect(el.querySelector(".okasa-legend")!.textContent).toContain("Marks (view only)");
  }, 30000);

  it("writes a plain text note on a node from the inspector, and the node says it has one", async () => {
    const el = host();
    handle = mount(el, load("schema_style.payload.json"), { state: { collapsed: [], selected: "weights" } });
    await waitFor(() => expect(el.querySelector('textarea[data-note-for="weights"]')).not.toBeNull(), { timeout: 15000 });
    const area = el.querySelector<HTMLTextAreaElement>('textarea[data-note-for="weights"]')!;
    act(() => {
      fireEvent.change(area, { target: { value: "<b>not markup</b>" } });
      fireEvent.blur(area);
    });
    expect(handle.getState().notes).toEqual({ weights: "<b>not markup</b>" });
    await waitFor(() => expect(el.querySelector('.react-flow__node[data-id="weights"]')!.classList.contains("dn-noted")).toBe(true));
    expect(el.querySelector('.react-flow__node[data-id="weights"]')!.getAttribute("title")).toBe("Note: <b>not markup</b>");
    expect(el.querySelector("b")).toBeNull();
  }, 30000);
});

describe("hidden subtrees", () => {
  const p = load("schema_style.payload.json");

  it("hide a node with every node downstream of it", () => {
    expect([...hiddenClosure(p, ["aggregate_ratio"])].sort()).toEqual(["aggregate_ratio", "aggregated", "map_view", "out", "rename_step", "renamed", "report", "stats", "table_view"]);
    expect(hiddenClosure(p, ["ghost"]).size).toBe(0);
    const vg = visibleGraph(withoutHidden(p, hiddenClosure(p, ["stats"])), []);
    expect(vg.nodes.map((n) => n.id)).not.toContain("out");
    expect(vg.edges.some((e) => e.target === "stats")).toBe(false);
  });

  it("hides with h, says how many are hidden, and brings them back", async () => {
    const el = host();
    handle = mount(el, p, { state: { collapsed: [], selected: "stats" } });
    await waitFor(() => expect(el.querySelector('.react-flow__node[data-id="out"]')).not.toBeNull(), { timeout: 15000 });
    key(el.querySelector(".okasa-root")!, "h");
    expect(handle.getState().hidden).toEqual(["stats"]);
    await waitFor(() => expect(el.querySelector('.react-flow__node[data-id="out"]')).toBeNull());
    expect(el.querySelector(".okasa-titles")!.textContent).toContain("5 nodes hidden");
    act(() => {
      fireEvent.click(Array.from(el.querySelectorAll("button")).find((b) => b.textContent === "Show all")!);
    });
    expect(handle.getState().hidden).toBeUndefined();
    await waitFor(() => expect(el.querySelector('.react-flow__node[data-id="out"]')).not.toBeNull());
  }, 30000);
});

describe("download this view", () => {
  it("writes the page again with the view state in the payload, and nothing can close the payload block", () => {
    const doc = document.implementation.createHTMLDocument("t");
    const payload = { payload_version: "0.3", id: "x", title: "</script><script>alert(1)</script>", state: {} };
    doc.body.innerHTML = '<div data-okasa-viewer class="okasa-host"><p>live viewer</p></div>';
    const block = doc.createElement("script");
    block.type = "application/json";
    block.setAttribute("data-okasa-payload", "");
    block.textContent = scriptSafeJson(payload);
    doc.body.appendChild(block);
    const text = pageWithState(doc, { tracks: ["dim:admin"], marks: { aggregate_ext: "m1" }, notes: { aggregate_ext: "a < b" } })!;
    expect(text.startsWith("<!doctype html>")).toBe(true);
    expect(text).not.toContain("live viewer");
    expect(text).not.toContain("</script><script>");
    const back = new DOMParser().parseFromString(text, "text/html");
    const data = JSON.parse(back.querySelector("script[data-okasa-payload]")!.textContent!);
    expect(data.title).toBe(payload.title);
    expect(data.state).toEqual({ tracks: ["dim:admin"], marks: { aggregate_ext: "m1" }, notes: { aggregate_ext: "a < b" }, version: "0.3" });
  });
});

describe("the inspector shows the content of 0.3", () => {
  it("an edge: what flows, and its links by kind, each name opens its track", async () => {
    const el = host();
    handle = mount(el, load("schema_style.payload.json"), { state: { collapsed: [], selected: "reduced->aggregate_ext:values" } });
    await waitFor(() => expect(el.querySelector(".dn-links")).not.toBeNull(), { timeout: 15000 });
    const insp = el.querySelector("#okasa-inspector")!;
    expect(insp.textContent).toContain("What flows");
    expect(insp.textContent).toMatch(/contract \(1\)/);
    expect(insp.textContent).toMatch(/pass \(3\)/);
    expect(insp.querySelector('[data-link="reduced->aggregate_ext:values#region"]')!.textContent).toContain("admin");
    act(() => {
      fireEvent.click(Array.from(insp.querySelectorAll<HTMLButtonElement>(".dn-links button")).find((b) => b.textContent === "region")!);
    });
    expect(handle.getState().tracks).toEqual(["dim:region"]);
  }, 30000);

  it("a node: rows with change marks, tracks, config records with call:, checks with their key", async () => {
    const el = host();
    handle = mount(el, load("synthetic_plan.payload.json"), { state: { collapsed: [], selected: "agg" } });
    await waitFor(() => expect(el.querySelector("#okasa-inspector .dn-rows-table")).not.toBeNull(), { timeout: 15000 });
    const insp = el.querySelector("#okasa-inspector")!;
    expect(insp.textContent).toContain("Tracks through this node");
    expect(insp.textContent).toContain("call: menu");
    expect(insp.textContent).toContain("run.synthetic.call.yaml");
    expect(insp.textContent).toContain("config.synthetic.toml, line 4");
    // The payload's own config section is not drawn twice.
    expect(Array.from(insp.querySelectorAll("h3")).filter((h) => h.textContent === "Config")).toHaveLength(1);
    act(() => handle!.select(null));
    await waitFor(() => expect(el.querySelector("#okasa-inspector")!.textContent).toContain("key data.kind"));
  }, 30000);
});

describe("icons are sanitized again before they are embedded", () => {
  it("drops script, handlers, foreign colours, references and transforms other than translate", () => {
    const bad = `<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24" onload="alert(1)"><script>alert(2)</script><style>*{}</style><path d="M1 1 L2 2" fill="red" stroke="currentColor" onclick="x()"/><use href="#a"/><text>t</text><g transform="rotate(4)"><rect x="1" y="1" width="2" height="2" fill="url(#g)"/></g><g transform="translate(2 3)"><circle cx="4" cy="4" r="2" fill="none"/></g></svg>`;
    const svg = sanitizeIcon(bad)!;
    const out = svg.outerHTML;
    for (const word of ["script", "alert", "onload", "onclick", "style", "use", "text", "red", "url(", "rotate"]) expect(out, word).not.toContain(word);
    expect(svg.querySelector("path")!.getAttribute("stroke")).toBe("currentColor");
    expect(svg.querySelector("g[transform]")!.getAttribute("transform")).toBe("translate(2 3)");
    expect(sanitizeIcon('<!DOCTYPE svg [<!ENTITY x "y">]><svg xmlns="http://www.w3.org/2000/svg"/>')).toBeNull();
  });

  it("embeds the icon of the active pack, and only the sanitized drawing", async () => {
    const p = load("schema_style.payload.json");
    p.packs = [{ id: "geometric", name: "Geometric", license: "Original work. Synthetic test pack." }];
    p.options = { ...p.options, icons: "geometric" };
    p.assets = { ...p.assets, icon1: '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24"><script>alert(1)</script><rect x="2" y="2" width="20" height="20" fill="none" stroke="currentColor"/></svg>' };
    p.nodes = p.nodes!.map((n) => (n.id === "reduced" ? { ...n, icon: { ref: "table", art: { geometric: "icon1" } } } : n));
    const el = host();
    handle = mount(el, p, { state: { collapsed: [] } });
    await waitFor(() => expect(el.querySelector('.react-flow__node[data-id="reduced"] .dn-icon svg')).not.toBeNull(), { timeout: 15000 });
    const icon = el.querySelector('.react-flow__node[data-id="reduced"] .dn-icon svg')!;
    expect(icon.querySelector("rect")).not.toBeNull();
    expect(icon.querySelector("script")).toBeNull();
    expect(el.innerHTML).not.toContain("alert(1)");
  }, 30000);
});
