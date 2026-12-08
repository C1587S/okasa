import { afterEach, beforeAll, describe, expect, it } from "vitest";
import { act, cleanup, fireEvent, waitFor } from "@testing-library/react";
import { mount, type ViewerHandle } from "../src/index";
import { BAND_GAP, LABEL_COL, LABEL_STRIP, applyBands, assignLevels, bandOfVisible } from "../src/bands";
import { diffKeep } from "../src/flow";
import { initialCollapsed, visibleGraph } from "../src/graph";
import { diffLine, levelSpan, stepsText } from "../src/nodes";
import { ViewerStore } from "../src/store";
import type { Box, LayoutResult } from "../src/layout";
import type { ViewPayload } from "../src/payload";
import { installDomMocks, samplePayload } from "./helpers";

beforeAll(installDomMocks);

function lum(hex: string): number {
  const h = hex.replace("#", "");
  const c = [0, 2, 4].map((i) => parseInt(h.slice(i, i + 2), 16) / 255).map((x) => (x <= 0.03928 ? x / 12.92 : ((x + 0.055) / 1.055) ** 2.4));
  return 0.2126 * c[0] + 0.7152 * c[1] + 0.0722 * c[2];
}
function contrast(a: string, b: string): number {
  const [x, y] = [lum(a), lum(b)].sort((m, n) => n - m);
  return (x + 0.05) / (y + 0.05);
}

let handle: ViewerHandle | null = null;
afterEach(() => {
  handle?.destroy();
  handle = null;
  cleanup();
  document.body.innerHTML = "";
});

function host(): HTMLElement {
  const el = document.createElement("div");
  document.body.appendChild(el);
  return el;
}
const key = (target: Element | Document, k: string) =>
  act(() => {
    fireEvent.keyDown(target, { key: k });
  });
const nodeEl = (el: HTMLElement, id: string) => el.querySelector<HTMLElement>(`.react-flow__node[data-id="${id}"]`);

/** Synthetic plan, labelled as such: raw (input, no level) -> load (D1) -> a (D1) -> agg (D2) -> b (no level). `orphan` has no edge. */
function plan(): ViewPayload {
  const node = (id: string, kind: "data" | "op", extra: Record<string, unknown> = {}) => ({ id, kind, label: id, ...extra });
  return {
    payload_version: "0.3",
    id: "synthetic_plan_levels",
    title: "Synthetic plan with levels",
    levels: [
      { id: "D1", label: "model output, native regions" },
      { id: "D2", label: "aggregated to target regions" },
      { id: "D3", label: "summary statistics" },
    ],
    nodes: [
      node("raw", "data", { number: "1.1" }),
      node("load", "op", { level: "D1", function: "1.0", number: "1.2" }),
      node("a", "data", { level: "D1", function: "1.0" }),
      node("agg", "op", { level: "D2", function: "2.0", number: "2.1" }),
      node("b", "data", { function: "2.0" }),
      node("orphan", "data"),
    ],
    groups: [{ id: "fn1", kind: "stage", label: "Load", function: "1.0", levels: ["D1"], members: ["load", "a"], summary: { steps: 2 } }, { id: "fn2", kind: "stage", label: "Aggregate", function: "2.0", levels: ["D1", "D2"], members: ["agg", "b"], summary: { steps: 4 }, collapsed: true }],
    edges: [
      { key: "raw->load", source: "raw", target: "load", kind: "data" },
      { key: "load->a", source: "load", target: "a", kind: "data" },
      { key: "a->agg", source: "a", target: "agg", kind: "data" },
      { key: "agg->b", source: "agg", target: "b", kind: "data" },
    ],
  } as ViewPayload;
}

describe("level of a node", () => {
  it("keeps a declared level, gives an input the level of its first consumer, and sends the rest to ?", () => {
    const lv = assignLevels(plan());
    expect(lv.get("load")).toBe("D1");
    expect(lv.get("a")).toBe("D1");
    expect(lv.get("agg")).toBe("D2");
    expect(lv.get("raw")).toBe("D1");
    expect(lv.get("b")).toBe("?");
    expect(lv.get("orphan")).toBe("?");
  });

  it("gives an operation without a level the level of its output", () => {
    const p = plan();
    p.nodes![1].level = null;
    p.nodes![2].level = "D2";
    expect(assignLevels(p).get("load")).toBe("D2");
  });

  it("keeps the band of every node when a group unfolds", () => {
    const p = plan();
    const folded = visibleGraph(p, ["fn2"]);
    const open = visibleGraph(p, []);
    const was = bandOfVisible(p, folded);
    const now = bandOfVisible(p, open);
    // A folded group sits in the band of its last level.
    expect(was.get("fn2")).toBe("D2");
    for (const id of ["raw", "load", "a", "orphan"]) expect(now.get(id)).toBe(was.get(id));
    expect(now.get("agg")).toBe("D2");
    expect(now.get("b")).toBe("?");
  });
});

/** A layout as ELK might give it: one lane, in flow order. */
function lane(p: ViewPayload, collapsed: string[], vertical: boolean) {
  const vg = visibleGraph(p, collapsed);
  const ids = [...vg.nodes.map((n) => n.id), ...vg.collapsed.map((g) => g.id)];
  const abs = new Map<string, Box>();
  ids.forEach((id, i) => abs.set(id, vertical ? { x: 40, y: 20 + i * 90, w: 160, h: 60 } : { x: 20 + i * 200, y: 40, w: 160, h: 60 }));
  const base: LayoutResult = { rel: new Map(abs), abs, edges: new Map(), width: 800, height: 800 };
  return { vg, base };
}

describe("band pass", () => {
  it("makes rows in top-to-bottom flow, in level order, 4 px apart, and draws no empty band", () => {
    const p = plan();
    const { vg, base } = lane(p, [], true);
    const out = applyBands(p, vg, base, true);
    expect(out.bands.map((b) => b.id)).toEqual(["D1", "D2", "?"]);
    for (let i = 1; i < out.bands.length; i++) expect(out.bands[i].y - (out.bands[i - 1].y + out.bands[i - 1].h)).toBe(BAND_GAP);
    const lv = bandOfVisible(p, vg);
    for (const [id, level] of lv) {
      const b = out.result.abs.get(id)!;
      const band = out.bands.find((x) => x.id === level)!;
      expect(b.y).toBeGreaterThanOrEqual(band.y);
      expect(b.y + b.h).toBeLessThanOrEqual(band.y + band.h);
      // The node moves only along the band axis. Across it, it shifts by the label column.
      expect(b.x).toBe(base.abs.get(id)!.x + LABEL_COL);
    }
  });

  it("makes columns in left-to-right flow with a label strip on top", () => {
    const p = plan();
    const { vg, base } = lane(p, [], false);
    const out = applyBands(p, vg, base, false);
    expect(out.bands.map((b) => b.id)).toEqual(["D1", "D2", "?"]);
    for (let i = 1; i < out.bands.length; i++) expect(out.bands[i].x - (out.bands[i - 1].x + out.bands[i - 1].w)).toBe(BAND_GAP);
    for (const [id, level] of bandOfVisible(p, vg)) {
      const b = out.result.abs.get(id)!;
      const band = out.bands.find((x) => x.id === level)!;
      expect(b.x).toBeGreaterThanOrEqual(band.x);
      expect(b.x + b.w).toBeLessThanOrEqual(band.x + band.w);
      expect(b.y).toBe(base.abs.get(id)!.y + LABEL_STRIP);
    }
  });

  it("keeps the band of a node when the group unfolds, and the bands resize", () => {
    const p = plan();
    const folded = lane(p, ["fn2"], true);
    const open = lane(p, [], true);
    const a = applyBands(p, folded.vg, folded.base, true);
    const b = applyBands(p, open.vg, open.base, true);
    const inBand = (r: ReturnType<typeof applyBands>, id: string, level: string) => {
      const box = r.result.abs.get(id)!;
      const band = r.bands.find((x) => x.id === level)!;
      return box.y >= band.y && box.y + box.h <= band.y + band.h;
    };
    expect(inBand(a, "load", "D1")).toBe(true);
    expect(inBand(b, "load", "D1")).toBe(true);
    expect(inBand(a, "fn2", "D2")).toBe(true);
    expect(inBand(b, "agg", "D2")).toBe(true);
    expect(inBand(b, "b", "?")).toBe(true);
    expect(b.bands.map((x) => x.id)).toContain("?");
    expect(inBand(a, "orphan", "?")).toBe(true);
  });
});

describe("folded function group", () => {
  it("shows the number, n steps and D1–D2 and no count pill", async () => {
    const el = host();
    handle = mount(el, plan());
    await waitFor(() => expect(nodeEl(el, "fn2")).not.toBeNull(), { timeout: 8000 });
    const n = nodeEl(el, "fn2")!;
    expect(n.querySelector(".dn-fn-num")!.textContent).toBe("2.0");
    expect(n.querySelector(".dn-fn-steps")!.textContent).toBe("4 steps");
    expect(n.querySelector(".dn-fn-levels")!.textContent).toBe("D1–D2");
    expect(n.querySelector(".dn-count-badge")).toBeNull();
    expect(n.querySelector(".dn-disc24")!.getAttribute("aria-expanded")).toBe("false");
  });

  it("opens with Enter and closes with Space, and with the disclosure and the frame label", async () => {
    const el = host();
    handle = mount(el, plan());
    await waitFor(() => expect(nodeEl(el, "fn2")).not.toBeNull(), { timeout: 8000 });
    key(nodeEl(el, "fn2")!, "Enter");
    expect(handle.getState().collapsed).toEqual([]);
    await waitFor(() => expect(nodeEl(el, "agg")).not.toBeNull(), { timeout: 8000 });
    const head = el.querySelector<HTMLElement>(".dn-frame-head .dn-fn-num-open");
    expect(head?.textContent).toMatch(/^[12]\.0$/);
    // The frame label folds the group.
    const h = Array.from(el.querySelectorAll<HTMLElement>(".dn-frame-head")).find((x) => x.textContent?.includes("Aggregate"))!;
    act(() => {
      fireEvent.click(h);
    });
    expect(handle.getState().collapsed).toEqual(["fn2"]);
    await waitFor(() => expect(el.querySelector(".dn-folded .dn-disc24")).not.toBeNull(), { timeout: 8000 });
    act(() => {
      fireEvent.click(el.querySelector(".dn-folded .dn-disc24")!);
    });
    expect(handle.getState().collapsed).toEqual([]);
    await waitFor(() => expect(el.querySelector(".dn-frame-head .dn-disc24")).not.toBeNull(), { timeout: 8000 });
    key(nodeEl(el, "fn2")!, " ");
    expect(handle.getState().collapsed).toEqual(["fn2"]);
  }, 30000);

  it("words the count and the span", () => {
    expect(stepsText(1)).toBe("1 step");
    expect(stepsText(4)).toBe("4 steps");
    expect(levelSpan(["D1", "D2"])).toBe("D1–D2");
    expect(levelSpan(["D2"])).toBeNull();
    expect(levelSpan(["D2", "D2"])).toBeNull();
  });
});

describe("layer bands in the viewer", () => {
  const viewItems = (el: HTMLElement) => {
    const btn = Array.from(el.querySelectorAll<HTMLButtonElement>(".okasa-menubtn")).find((b) => /^View/.test(b.textContent ?? ""))!;
    act(() => {
      fireEvent.click(btn);
    });
    return Array.from(el.querySelectorAll<HTMLButtonElement>(".okasa-menu button"));
  };

  it("draws a band for each level that holds a node, and the ? band at the end", async () => {
    const el = host();
    handle = mount(el, plan(), { state: { collapsed: [], layers: true, direction: "TB" } });
    await waitFor(() => expect(el.querySelectorAll(".dn-band").length).toBe(3), { timeout: 8000 });
    expect(Array.from(el.querySelectorAll(".dn-band")).map((b) => b.getAttribute("data-level"))).toEqual(["D1", "D2", "?"]);
    expect(el.querySelector('.dn-band[data-level="D2"] .dn-band-id')!.textContent).toBe("D2");
    expect(el.querySelector('.dn-band[data-level="D2"] .dn-band-words')!.textContent).toBe("aggregated to target regions");
    expect(handle.getState().layers).toBe(true);
  }, 20000);

  it("offers the toggle only when the payload has levels", async () => {
    const el = host();
    handle = mount(el, plan(), { state: { collapsed: [] } });
    await waitFor(() => expect(nodeEl(el, "load")).not.toBeNull(), { timeout: 8000 });
    expect(el.querySelectorAll(".dn-band").length).toBe(0);
    const on = viewItems(el).find((b) => /Layer bands/.test(b.textContent ?? ""))!;
    expect(on).toBeTruthy();
    act(() => {
      fireEvent.click(on);
    });
    await waitFor(() => expect(el.querySelectorAll(".dn-band").length).toBe(3), { timeout: 8000 });
    handle.destroy();
    document.body.innerHTML = "";
    const el2 = host();
    const bare = plan();
    bare.levels = [];
    handle = mount(el2, bare, { state: { collapsed: [], layers: true } });
    await waitFor(() => expect(nodeEl(el2, "load")).not.toBeNull(), { timeout: 8000 });
    expect(el2.querySelectorAll(".dn-band").length).toBe(0);
    expect(viewItems(el2).some((b) => /Layer bands/.test(b.textContent ?? ""))).toBe(false);
  }, 30000);

  it("keeps the layers option in the state only with levels", () => {
    const p = plan();
    p.options = { layers: true };
    expect(new ViewerStore(p).getSnapshot().layers).toBe(true);
    p.levels = [];
    expect(new ViewerStore(p).getSnapshot().layers).toBe(false);
  });
});

/** Synthetic diff: `load` changed in config and shape, `b` is new in B, the rest is unchanged. */
function diffPlan(): ViewPayload {
  const p = plan();
  p.groups = [];
  p.levels = [];
  p.nodes![1].diff = ["config", "shape"];
  p.nodes![4].diff = ["new"];
  p.diff = { a: "a.toml", b: "b.toml", key: "Δ changed from A to B. Unchanged steps are dimmed.", only_in_a: ["2.3 resample"] };
  p.tracks = [{ id: "dim:x", kind: "dim", name: "x", label: "x", role: null, rows: [], links: [], edges: ["a->agg"], nodes: ["a", "agg"], starts: [], ends: [], summary: "x" }];
  return p;
}

describe("diff outline", () => {
  it("words the change line", () => {
    expect(diffLine(["config", "shape"])).toBe("Δ config, shape");
    expect(diffLine(["new"])).toBe("Δ new in B");
    expect(diffLine(null)).toBeNull();
    expect(diffLine([])).toBeNull();
  });

  it("keeps the changed nodes and the edges of a changed shape at full weight", () => {
    const p = diffPlan();
    const keep = diffKeep(p, visibleGraph(p, initialCollapsed(p, null)));
    expect([...keep.nodes].sort()).toEqual(["b", "load"]);
    expect([...keep.edges].sort()).toEqual(["load->a", "raw->load"]);
  });

  it("dims the unchanged nodes, labels the changed ones and prints the key lines", async () => {
    const el = host();
    handle = mount(el, diffPlan(), { state: { collapsed: [] } });
    await waitFor(() => expect(nodeEl(el, "b")).not.toBeNull(), { timeout: 8000 });
    for (const id of ["raw", "a", "agg", "orphan"]) expect(nodeEl(el, id)!.classList.contains("dn-dim"), id).toBe(true);
    for (const id of ["load", "b"]) expect(nodeEl(el, id)!.classList.contains("dn-dim"), id).toBe(false);
    expect(nodeEl(el, "load")!.querySelector(".dn-diff-line")!.textContent).toBe("Δ config, shape");
    expect(nodeEl(el, "b")!.querySelector(".dn-diff-line")!.textContent).toBe("Δ new in B");
    expect(nodeEl(el, "a")!.querySelector(".dn-diff-line")).toBeNull();
    expect(el.querySelector(".dn-diff-keyline")!.textContent).toBe("Δ changed from A to B. Unchanged steps are dimmed.");
    expect(el.querySelector(".dn-diff-only")!.textContent).toBe("Not in B: 2.3 resample");
  }, 20000);

  it("disables tracks with a reason, and opens none", async () => {
    const el = host();
    handle = mount(el, diffPlan(), { state: { collapsed: [], tracks: ["dim:x"] } });
    await waitFor(() => expect(nodeEl(el, "b")).not.toBeNull(), { timeout: 8000 });
    expect(handle.getState().tracks ?? []).toEqual([]);
    const btn = Array.from(el.querySelectorAll<HTMLButtonElement>(".okasa-menubtn")).find((b) => /^Tracks/.test(b.textContent ?? ""))!;
    expect(btn.disabled).toBe(true);
    expect(btn.title).toMatch(/No track in a diff/);
    expect(el.querySelector(".okasa-trackkey")).toBeNull();
    expect(new ViewerStore(diffPlan()).toggleTrack("dim:x")).toBe(false);
  }, 20000);

  it("draws no diff mark without a diff", async () => {
    const el = host();
    const p = samplePayload();
    handle = mount(el, p, { state: { collapsed: [] } });
    await waitFor(() => expect(el.querySelectorAll(".react-flow__node").length).toBeGreaterThan(0), { timeout: 8000 });
    expect(el.querySelector(".dn-diff-line")).toBeNull();
    expect(el.querySelector(".okasa-diffkey")).toBeNull();
  });
});

describe("contrast of the new text", () => {
  const themes = Object.entries(samplePayload().themes!).filter(([, t]) => t.family !== "math");
  it.each(themes)("%s: the band words (muted) and the band id (ink) have 4.5:1 on the band fill (faint)", (_n, t) => {
    expect(contrast(t.colors.muted, t.colors.faint)).toBeGreaterThanOrEqual(4.5);
    expect(contrast(t.colors.ink, t.colors.faint)).toBeGreaterThanOrEqual(4.5);
  });
  it.each(Object.entries(samplePayload().themes!))("%s: the change line (ink) and the key line (muted) have 4.5:1 on the canvas and the card", (_n, t) => {
    expect(contrast(t.colors.ink, t.colors.card)).toBeGreaterThanOrEqual(4.5);
    expect(contrast(t.colors.muted, t.colors.canvas)).toBeGreaterThanOrEqual(4.5);
  });
});
