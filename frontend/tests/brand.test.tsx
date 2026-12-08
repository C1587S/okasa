import { render } from "@testing-library/react";
import { describe, expect, it } from "vitest";
import { Brand, brandTone } from "../src/brand";
import { buildExportSvg } from "../src/export";
import { visibleGraph } from "../src/graph";
import { layoutGraph } from "../src/layout";
import { normalizePayload } from "../src/normalize";
import { samplePayload } from "./helpers";

describe("brand chrome", () => {
  it("picks gold on a dark ground and dark gold on a light one", () => {
    expect(brandTone("#0D1117")).toBe("gold");
    expect(brandTone("#111111")).toBe("gold");
    expect(brandTone("#FFFFFF")).toBe("ink");
    expect(brandTone("#F5F0E3")).toBe("ink");
    expect(brandTone(undefined)).toBe("ink");
    expect(brandTone("rgb(0,0,0)")).toBe("ink");
  });

  it("is a labelled mark of 24 px with the word", () => {
    const { container } = render(<Brand canvas="#0D1117" />);
    const root = container.querySelector(".okasa-brand")!;
    expect(root.getAttribute("aria-label")).toBe("okasa");
    expect(root.getAttribute("data-tone")).toBe("gold");
    const svg = root.querySelector("svg")!;
    expect(svg.getAttribute("width")).toBe("24");
    expect(svg.querySelector("path")!.getAttribute("d")!.length).toBeGreaterThan(100);
    expect(root.textContent).toBe("okasa");
  });

  it("never enters the exported figure", async () => {
    const payload = normalizePayload(samplePayload());
    const vg = visibleGraph(payload, []);
    const sizes = new Map(vg.nodes.map((n) => [n.id, { w: 190, h: 110 }]));
    const layout = await layoutGraph(vg, sizes, "LR");
    const out = buildExportSvg({ payload, vg, layout, themeName: "paper", root: null, emph: null });
    const text = JSON.stringify(out);
    expect(text).not.toMatch(/d4af37|292419/i);
    expect(text).not.toContain("M8 6.8L8.47");
    expect(text).not.toContain('aria-label=\\"okasa\\"');
  });
});
