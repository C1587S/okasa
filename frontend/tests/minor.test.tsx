import { readFileSync } from "node:fs";
import { resolve } from "node:path";
import { afterEach, beforeAll, describe, expect, it } from "vitest";
import { act, cleanup, fireEvent, waitFor } from "@testing-library/react";
import { buildExportSvg } from "../src/export";
import { visibleGraph } from "../src/graph";
import { layoutGraph } from "../src/layout";
import { mount, type ViewerHandle } from "../src/index";
import { normalizePayload } from "../src/normalize";
import type { ViewPayload } from "../src/payload";
import { installDomMocks, samplePayload, to03 } from "./helpers";

beforeAll(installDomMocks);
let handle: ViewerHandle | null = null;
afterEach(() => {
  handle?.destroy();
  handle = null;
  cleanup();
  document.body.innerHTML = "";
});
const css = readFileSync(resolve(process.cwd(), "src/styles.css"), "utf8");
const fixture = (f: string): ViewPayload => to03(JSON.parse(readFileSync(resolve(process.cwd(), "../tests/fixtures/view", f), "utf8")));

/** The items of the View menu, opened by a click. Canvas part C (critic C6): the collapse toggle lives there. */
function viewMenuItems(el: HTMLElement): string[] {
  const btn = Array.from(el.querySelectorAll<HTMLButtonElement>(".okasa-menubtn")).find((b) => /^View/.test(b.textContent ?? ""))!;
  act(() => {
    fireEvent.click(btn);
  });
  const items = Array.from(el.querySelectorAll('.okasa-menu [role="menuitem"], .okasa-menu [role="menuitemcheckbox"], .okasa-menu [role="menuitemradio"]')).map((b) => (b.textContent ?? "").trim());
  act(() => {
    fireEvent.click(btn);
  });
  return items;
}

describe("collapse all", () => {
  it("is not offered when the flow has no groups", async () => {
    const p = fixture("quickstart.payload.json");
    expect((p.groups ?? []).length).toBe(0);
    const el = document.createElement("div");
    document.body.appendChild(el);
    handle = mount(el, p);
    await waitFor(() => expect(el.querySelectorAll(".react-flow__node").length).toBeGreaterThan(0), { timeout: 20000 });
    const labels = viewMenuItems(el).join("|");
    expect(labels).not.toContain("Collapse all");
    expect(labels).not.toContain("Expand all");
  }, 30000);
  it("is offered in the View menu when it has groups, never in the bar", async () => {
    const el = document.createElement("div");
    document.body.appendChild(el);
    handle = mount(el, fixture("slurm_stages.payload.json"));
    await waitFor(() => expect(el.querySelectorAll(".react-flow__node").length).toBeGreaterThan(0), { timeout: 30000 });
    expect(viewMenuItems(el).join("|")).toContain("Collapse all");
    expect(Array.from(el.querySelectorAll(".okasa-actions > button")).map((b) => b.textContent)).not.toContain("Collapse all");
  }, 60000);
});


describe("the attribution stays visible, on a backing", () => {
  it("has a canvas-coloured background and sits above the nodes", () => {
    expect(css).toMatch(/\.react-flow__attribution \{[^}]*background: var\(--d-canvas\)[^}]*z-index: 6000/s);
  });
});

describe("the export prints the mode badges and the tone marks", () => {
  it("has the mode (CONCEPT or INSPECT), SCHEMATIC and the tone mark of a document badge", async () => {
    const payload = normalizePayload(samplePayload());
    payload.badges = [{ text: "synthetic run records", tone: "warn" }];
    payload.schematic = true;
    const vg = visibleGraph(payload, []);
    const layout = await layoutGraph(vg, new Map(vg.nodes.map((n) => [n.id, { w: 200, h: 80 }])), "LR");
    const out = buildExportSvg({ payload, vg, layout, themeName: "paper", root: null });
    const texts = Array.from(new DOMParser().parseFromString(out.svg, "image/svg+xml").getElementsByTagName("text")).map((t) => t.textContent ?? "");
    expect(texts.some((t) => t === "CONCEPT" || t === "INSPECT")).toBe(true);
    expect(texts).toContain("SCHEMATIC");
    expect(texts.some((t) => t.startsWith("▲") && t.includes("synthetic run records"))).toBe(true);
  });
});
