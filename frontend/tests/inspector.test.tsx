import { describe, expect, it } from "vitest";
import { render } from "@testing-library/react";
import { Inspector, changeLine, resolveSelection } from "../src/Inspector";
import { ViewerContext } from "../src/parts";
import { arrowAt, labelPoint, roundedPath } from "../src/geometry";
import { samplePayload } from "./helpers";
import type { ViewPayload } from "../src/payload";

function renderInspector(payload: ViewPayload, id: string | null) {
  const ctx = { payload, themeName: "paper" as const, tokens: payload.themes?.paper, face: "card" as const, vertical: false, detail: "full" as const, icons: null, tracks: [] as string[], toggleTrack() {}, marks: {}, notes: {}, hl: null, rowMarkOf: () => undefined, selected: null, toggleGroup() {}, select() {}, announce() {} };
  return render(
    <ViewerContext.Provider value={ctx}>
      <Inspector payload={payload} selection={resolveSelection(payload, id)} />
    </ViewerContext.Provider>,
  );
}

describe("changeLine", () => {
  it("prints the dimension, the target and the kind", () => {
    expect(changeLine({ dim: "draw", kind: "reduce" })).toBe("draw: reduce");
    expect(changeLine({ dim: "hierid", kind: "contract", into: "gid_1" })).toBe("hierid → gid_1: contract");
    expect(changeLine({ dim: "a", kind: "join", source: ["x", "y"] })).toBe("a: join (from x, y)");
  });
});

describe("resolveSelection", () => {
  it("finds nodes, groups and edges", () => {
    const p = samplePayload();
    expect(resolveSelection(p, "impacts")).toEqual({ type: "node", id: "impacts" });
    expect(resolveSelection(p, "reduce")).toEqual({ type: "group", id: "reduce" });
    expect(resolveSelection(p, "impacts->mean")).toEqual({ type: "edge", id: "impacts->mean" });
    expect(resolveSelection(p, "none")).toBeNull();
    expect(resolveSelection(p, null)).toBeNull();
  });
});

describe("Inspector", () => {
  it("shows the document with title, caveats and checks when nothing is selected", () => {
    const p = samplePayload();
    const { container } = renderInspector(p, null);
    expect(container.querySelector("h2")?.textContent).toBe(p.title);
    expect(container.textContent).toContain("Synthetic sample. Not a real pipeline.");
    expect(container.textContent).toContain("dims match the spec");
  });

  it("renders every section kind of the sample as text", () => {
    const p = samplePayload();
    const kinds = new Set<string>();
    for (const n of p.nodes ?? []) {
      const { container, unmount } = renderInspector(p, n.id);
      for (const s of n.sections ?? []) kinds.add(s.kind ?? "rows");
      // Every payload section is drawn. 0.3 adds sections of its own: the tracks through the node.
      const titles = Array.from(container.querySelectorAll("h3")).map((h) => h.textContent);
      for (const s of n.sections ?? []) expect(titles).toContain(s.title);
      expect(container.querySelector("script")).toBeNull();
      expect(container.querySelector("img")).toBeNull();
      unmount();
    }
    expect(kinds.size).toBeGreaterThanOrEqual(2);
  });

  it("renders a dims table, copy buttons and escapes the hostile value", () => {
    const p = samplePayload();
    const { container } = renderInspector(p, "impacts");
    const table = container.querySelector("table")!;
    expect(table.textContent).toContain("region");
    expect(table.textContent).toContain("24,378");
    expect(table.textContent).toContain("?");
    expect(container.querySelectorAll("button.dn-copy").length).toBeGreaterThan(0);
    expect(container.innerHTML).not.toContain("<script>");
    expect(container.textContent).toContain("<script>alert(1)</script>");
  });

  it("renders text, code, changes, checks and art sections", () => {
    const p = samplePayload();
    p.sections = [
      { id: "t", title: "T", kind: "text", text: "one\n\ntwo" },
      { id: "c", title: "C", kind: "code", text: "x = 1" },
      { id: "ch", title: "Ch", kind: "changes", changes: [{ dim: "hierid", kind: "contract", into: "gid_1" }] },
      { id: "k", title: "K", kind: "checks", checks: [{ label: "bad", status: "fail", detail: "why" }] },
      { id: "a", title: "A", kind: "art", text: "caption", art: Object.values(p.nodes ?? []).find((n) => n.glyph)?.glyph ?? null },
    ];
    const { container } = renderInspector(p, null);
    expect(container.querySelectorAll(".dn-section p").length).toBeGreaterThanOrEqual(2);
    expect(container.querySelector("pre code")?.textContent).toBe("x = 1");
    // The title of a code section is printed once, with the copy button on the title line.
    expect(Array.from(container.querySelectorAll("h3")).filter((h) => h.textContent === "C")).toHaveLength(1);
    expect(container.querySelector(".dn-code-title button.dn-copy")).not.toBeNull();
    expect(container.querySelector(".dn-code-bar")).toBeNull();
    expect(container.textContent?.match(/C/g)?.length ?? 0).toBeGreaterThan(0);
    expect(container.textContent).toContain("hierid → gid_1: contract");
    expect(container.querySelector('[aria-label="status: failed"]')).not.toBeNull();
    expect(container.querySelector("figcaption")?.textContent).toBe("caption");
  });
});

describe("edge geometry", () => {
  it("rounds corners and trims the end", () => {
    const d = roundedPath([{ x: 0, y: 0 }, { x: 50, y: 0 }, { x: 50, y: 50 }], 8, 5);
    expect(d.startsWith("M0,0")).toBe(true);
    expect(d).toContain("Q50,0");
    expect(d.endsWith("L50,45")).toBe(true);
  });
  it("finds the arrow angle and the label point", () => {
    expect(arrowAt([{ x: 0, y: 0 }, { x: 0, y: 10 }])?.angle).toBe(90);
    expect(labelPoint([{ x: 0, y: 0 }, { x: 10, y: 0 }, { x: 10, y: 40 }])).toEqual({ x: 10, y: 20 });
    expect(roundedPath([{ x: 1, y: 1 }])).toBe("");
  });
});
