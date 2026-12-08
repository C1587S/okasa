import { readFileSync } from "node:fs";
import { resolve } from "node:path";
import { afterEach, beforeAll, describe, expect, it } from "vitest";
import { cleanup, waitFor } from "@testing-library/react";
import { mount, type ViewerHandle } from "../src/index";
import { normalizePayload } from "../src/normalize";
import type { ViewPayload } from "../src/payload";
import { drawnRows, drawsRows } from "../src/rowfacts";
import { installDomMocks } from "./helpers";

const load = (name: string): ViewPayload => JSON.parse(readFileSync(resolve(process.cwd(), "../tests/fixtures/view-0.3", name), "utf8")) as ViewPayload;

beforeAll(installDomMocks);
let handle: ViewerHandle | null = null;
afterEach(() => {
  handle?.destroy();
  handle = null;
  cleanup();
  document.body.replaceChildren();
});

describe("which rows a face draws", () => {
  const p = normalizePayload(load("schema_style.payload.json"));
  const node = (id: string) => p.nodes!.find((n) => n.id === id)!;

  it("table and tui draw the rows of data and external nodes, never of an operation", () => {
    expect(drawsRows("table", node("reduced"))).toBe(true);
    expect(drawsRows("tui", node("lookup"))).toBe(true);
    expect(drawsRows("table", node("aggregate_ext"))).toBe(false);
    expect(drawsRows("card", node("reduced"))).toBe(false);
    expect(drawsRows("notation", node("reduced"))).toBe(false);
  });

  it("full detail draws dimensions then variables, minimal only dimensions", () => {
    const wts = node("weights");
    expect(drawnRows("table", wts, "full").map((r) => r.id)).toEqual(["weights#region", "weights#admin", "weights#weight"]);
    expect(drawnRows("table", wts, "minimal").map((r) => r.id)).toEqual(["weights#region", "weights#admin"]);
  });
});

describe("handles", () => {
  it("each drawn row has in:<row id> and out:<row id>, each node in:<id> and out:<id>, and quiet edges use the node handles", async () => {
    const el = document.createElement("div");
    document.body.appendChild(el);
    handle = mount(el, load("schema_style.payload.json"), { state: { collapsed: [] } });
    await waitFor(() => expect(el.querySelectorAll(".react-flow__node .dn-tface").length).toBeGreaterThan(0), { timeout: 15000 });
    const ids = new Set(Array.from(el.querySelectorAll<HTMLElement>(".react-flow__handle")).map((h) => h.dataset.handleid));
    for (const row of ["reduced#region", "weights#admin", "weights#weight", "lookup#admin"]) {
      expect(ids.has(`in:${row}`), row).toBe(true);
      expect(ids.has(`out:${row}`), row).toBe(true);
    }
    // An operation draws no rows: only its node handles.
    expect(ids.has("in:aggregate_ext#admin")).toBe(false);
    for (const n of ["aggregate_ext", "reduced", "weights"]) {
      expect(ids.has(`in:${n}`)).toBe(true);
      expect(ids.has(`out:${n}`)).toBe(true);
    }
    // The row handle sits inside its row.
    const row = el.querySelector('[data-row="reduced#region"]')!;
    expect(row.querySelector('[data-handleid="in:reduced#region"]')).not.toBeNull();
    expect(row.querySelector('[data-handleid="out:reduced#region"]')).not.toBeNull();
  }, 30000);

  it("the card face draws no rows, so it has node handles only", async () => {
    const el = document.createElement("div");
    document.body.appendChild(el);
    handle = mount(el, load("schema_style.payload.json"), { state: { collapsed: [], face: "card" } });
    await waitFor(() => expect(el.querySelectorAll(".react-flow__node").length).toBeGreaterThan(5), { timeout: 15000 });
    const ids = Array.from(el.querySelectorAll<HTMLElement>(".react-flow__handle")).map((h) => h.dataset.handleid ?? "");
    expect(ids.some((i) => i.includes("#"))).toBe(false);
    expect(ids).toContain("in:reduced");
  }, 30000);
});
