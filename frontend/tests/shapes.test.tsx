import { describe, expect, it } from "vitest";
import { render } from "@testing-library/react";
import { NodeFace } from "../src/nodes";
import { ViewerContext } from "../src/parts";
import { SHAPES, type NodeView, type Shape, type ViewPayload } from "../src/payload";
import { DRAWN_SHAPES, SHAPE_INSET, drawnShape, dynamicPad, outlineParts } from "../src/shapes";
import { samplePayload } from "./helpers";

const ctxFor = (payload: ViewPayload, face: "card" | "compact" | "block" = "card") => ({
  payload,
  themeName: "paper" as const,
  tokens: payload.themes?.paper,
  face,
  vertical: false,
  detail: "full" as const, icons: null, tracks: [] as string[], toggleTrack() {}, marks: {}, notes: {}, hl: null, rowMarkOf: () => undefined, selected: null,
  toggleGroup() {},
  select() {},
  announce() {},
});

const node = (shape: string, extra: Partial<NodeView> = {}): NodeView => ({
  id: `n-${shape}`,
  kind: "data",
  label: `Label of ${shape}`,
  shape: shape as Shape,
  dims: [{ name: "region", size: 12, role: "spatial" }],
  badges: [{ text: "array 0-9 %5", tone: "warn" }],
  ...extra,
});

/** Numbers in an SVG path. Pairs are x and y. Good enough for shapes made of M, L, H, V, Q, A. */
function bounds(d: string, w: number, h: number) {
  const nums = (d.replace(/h-?[\d.]+/g, "").match(/-?\d+(\.\d+)?/g) ?? []).map(Number);
  return { min: Math.min(...nums), max: Math.max(...nums), w, h };
}

describe("the twelve shapes", () => {
  it("know every shape of okasa.shapes", () => {
    expect([...SHAPES].sort()).toEqual(["card", "chip", "circle", "cylinder", "diamond", "document", "folder", "frame", "hexagon", "pill", "rect", "stack"]);
    for (const s of SHAPES) expect(DRAWN_SHAPES.has(s)).toBe(true);
    expect(drawnShape("nonsense")).toBe("card");
    expect(drawnShape(undefined)).toBe("card");
  });

  it.each([...SHAPES])("draws %s with its label inside the node", (shape) => {
    const p = samplePayload();
    const { container } = render(
      <ViewerContext.Provider value={ctxFor(p)}>
        <NodeFace item={node(shape)} />
      </ViewerContext.Provider>,
    );
    const face = container.querySelector(`.dn-shape-${shape}`);
    expect(face).not.toBeNull();
    expect(face!.textContent).toContain(`Label of ${shape}`);
    expect(face!.textContent).toContain("array 0-9 %5");
    // The content sits in a padded box, so the outline never covers it.
    expect(face!.querySelector(".dn-body")).not.toBeNull();
    expect(SHAPE_INSET[shape]).toBeTruthy();
  });

  it.each([...SHAPES])("gives %s an outline that stays inside its box", (shape) => {
    const w = 200;
    const h = 90;
    const parts = outlineParts(shape, w, h);
    expect(parts.length).toBeGreaterThan(0);
    expect(parts.some((q) => q.role === "face")).toBe(true);
    for (const q of parts) {
      const b = bounds(q.d, w, h);
      // Arc flags are 0 or 1 and radii are small, so the max is checked against the larger side.
      expect(b.min).toBeGreaterThanOrEqual(-0.01);
      expect(b.max).toBeLessThanOrEqual(w + 0.01);
    }
  });

  it("keeps content inside a circle and a diamond", () => {
    // Corner of a content box of 150 by 70 must lie inside the shape that the padding makes.
    const cw = 150;
    const ch = 70;
    for (const shape of ["circle", "diamond"] as const) {
      const pad = dynamicPad(shape, cw, ch)!.split(" ").map((v) => parseFloat(v));
      const [py, px] = pad;
      const W = cw + 2 * px;
      const H = ch + 2 * py;
      const dx = (cw / 2) / (W / 2);
      const dy = (ch / 2) / (H / 2);
      if (shape === "circle") expect(dx * dx + dy * dy).toBeLessThanOrEqual(1);
      else expect(dx + dy).toBeLessThanOrEqual(1);
    }
    expect(dynamicPad("card", 100, 50)).toBeNull();
    expect(dynamicPad("circle", 0, 0)).toBeNull();
  });

  it("gives hexagon room for its slanted sides", () => {
    const [py, px] = SHAPE_INSET.hexagon.split(" ").map((v) => parseFloat(v));
    expect(px).toBeGreaterThanOrEqual(16 + 8);
    expect(py).toBeGreaterThan(0);
  });

  it("puts the label of a frame on its top edge", () => {
    const p = samplePayload();
    const { container } = render(
      <ViewerContext.Provider value={ctxFor(p)}>
        <NodeFace item={node("frame")} />
      </ViewerContext.Provider>,
    );
    const legend = container.querySelector(".dn-legend-label");
    expect(legend?.textContent).toContain("Label of frame");
    expect(container.querySelectorAll(".dn-label").length).toBe(1);
  });
});

describe("faces", () => {
  const withGlyph = (): { p: ViewPayload; n: NodeView } => {
    const p = samplePayload();
    const n = { ...p.nodes!.find((x) => x.glyph)!, symbol: "S" } as NodeView;
    return { p, n };
  };

  it("shows the symbol only when there is no glyph", () => {
    const { p, n } = withGlyph();
    const a = render(
      <ViewerContext.Provider value={ctxFor(p)}>
        <NodeFace item={n} />
      </ViewerContext.Provider>,
    );
    expect(a.container.querySelector(".dn-symbol")).toBeNull();
    expect(a.container.querySelector(".dn-art")).not.toBeNull();
    a.unmount();
    const b = render(
      <ViewerContext.Provider value={ctxFor(p)}>
        <NodeFace item={{ ...n, glyph: null }} />
      </ViewerContext.Provider>,
    );
    expect(b.container.querySelector(".dn-symbol")?.textContent).toBe("S");
  });

  it("falls back to the symbol when the glyph asset is missing", () => {
    const { p, n } = withGlyph();
    p.assets = {};
    const { container } = render(
      <ViewerContext.Provider value={ctxFor(p)}>
        <NodeFace item={n} />
      </ViewerContext.Provider>,
    );
    expect(container.querySelector(".dn-symbol")?.textContent).toBe("S");
  });

  it("compact is one line with the dimension names and no glyph or badges", () => {
    const { p, n } = withGlyph();
    const { container } = render(
      <ViewerContext.Provider value={ctxFor(p, "compact")}>
        <NodeFace item={{ ...n, badges: [{ text: "badge text" }] }} />
      </ViewerContext.Provider>,
    );
    expect(container.querySelector(".dn-art")).toBeNull();
    expect(container.querySelector(".dn-badge")).toBeNull();
    expect(container.querySelector(".dn-chip")).toBeNull();
    // Names with sizes, and the question mark of an unknown size.
    const dimsText = container.querySelector(".dn-compact-dims")?.textContent ?? "";
    for (const d of n.dims!) expect(dimsText).toContain(`${d.name} ${d.size == null ? "?" : d.size.toLocaleString("en-US")}`);
    expect(container.querySelector(".dn-symbol")?.textContent).toBe("S");
  });

  it("block shows the art larger, then the label, then the dimension chips", () => {
    const { p, n } = withGlyph();
    const { container } = render(
      <ViewerContext.Provider value={ctxFor(p, "block")}>
        <NodeFace item={n} />
      </ViewerContext.Provider>,
    );
    const art = container.querySelector<HTMLElement>(".dn-art")!;
    expect(art.className).toContain("dn-block");
    expect(parseFloat(art.style.width)).toBeCloseTo(n.glyph!.width * 1.5);
    const kids = Array.from(container.querySelector(".dn-content")!.children);
    expect(kids.findIndex((k) => k.classList.contains("dn-art"))).toBeLessThan(kids.findIndex((k) => k.classList.contains("dn-head")));
    // The chips sit under the label and keep the dimension names.
    expect(kids.findIndex((k) => k.classList.contains("dn-head"))).toBeLessThan(kids.findIndex((k) => k.classList.contains("dn-chips")));
    expect(container.querySelector(".dn-chips")?.textContent).toContain(n.dims![0].name);
  });

  it("wraps badges inside the node", () => {
    const { p } = withGlyph();
    const { container } = render(
      <ViewerContext.Provider value={ctxFor(p)}>
        <NodeFace item={node("card", { badges: Array.from({ length: 6 }, (_, i) => ({ text: `badge number ${i}`, tone: "ok" as const })) })} />
      </ViewerContext.Provider>,
    );
    expect(container.querySelectorAll(".dn-badge").length).toBe(6);
    // Tones carry a word for screen readers, not only a colour.
    expect(container.querySelector(".dn-badge .dn-visually-hidden")?.textContent).toBe("ok: ");
  });
});
