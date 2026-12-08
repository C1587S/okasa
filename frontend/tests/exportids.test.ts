/**
 * The SVG export of the view draws an asset once per place. Glyph outlines are stored once per asset and placed with
 * `<use href="#id">`. Each drawn copy gets ids of its own, so the exported file has unique ids and every
 * `use` places the outline of its own copy.
 */
import { readFileSync } from "node:fs";
import { resolve } from "node:path";
import { describe, expect, it } from "vitest";
import { buildExportSvg, suffixIds } from "../src/export";
import { visibleGraph } from "../src/graph";
import { layoutGraph } from "../src/layout";
import type { ViewPayload } from "../src/payload";

const schemaStyle = JSON.parse(readFileSync(resolve(process.cwd(), "../tests/fixtures/view-0.3/schema_style.payload.json"), "utf8")) as ViewPayload;

describe("unique ids in the export", () => {
  it("suffixes ids, use hrefs and url references together, and leaves outside references alone", () => {
    const doc = new DOMParser().parseFromString(
      '<svg xmlns="http://www.w3.org/2000/svg"><defs><path id="g1" d="M0 0"/><clipPath id="c"><rect width="1" height="1"/></clipPath></defs><use href="#g1"/><use href="#other"/><rect clip-path="url(#c)" fill="url(#far)"/></svg>',
      "image/svg+xml",
    );
    const svg = doc.documentElement;
    suffixIds(svg, "-a7");
    expect(svg.querySelector("path")!.getAttribute("id")).toBe("g1-a7");
    expect(svg.querySelector("clipPath")!.getAttribute("id")).toBe("c-a7");
    const uses = Array.from(svg.querySelectorAll("use")).map((u) => u.getAttribute("href"));
    expect(uses).toEqual(["#g1-a7", "#other"]);
    expect(svg.querySelector("rect[clip-path]")!.getAttribute("clip-path")).toBe("url(#c-a7)");
    expect(svg.querySelector("rect[clip-path]")!.getAttribute("fill")).toBe("url(#far)");
  });

  it("an export that draws one asset twice has unique ids, and every use names an outline of its own copy", async () => {
    // Two nodes share one glyph asset that places its outlines with use.
    const p = JSON.parse(JSON.stringify(schemaStyle)) as ViewPayload;
    const withUse = Object.entries(p.assets!).find(([, v]) => v.includes("<use"))![0];
    const art = { name: "shared", width: 40, height: 20, assets: { schema: withUse } };
    for (const id of ["raw", "weights", "meta"]) p.nodes!.find((n) => n.id === id)!.glyph = art;
    const vg = visibleGraph(p, []);
    const sizes = new Map(vg.nodes.map((n) => [n.id, { w: 200, h: 80 }]));
    const layout = await layoutGraph(vg, sizes, "LR");
    const { svg } = buildExportSvg({ payload: p, vg, layout, themeName: "schema" });
    const doc = new DOMParser().parseFromString(svg, "image/svg+xml");
    const ids = Array.from(doc.querySelectorAll("[id]")).map((e) => e.getAttribute("id")!);
    expect(ids.length).toBeGreaterThan(3);
    expect(new Set(ids).size).toBe(ids.length);
    const uses = Array.from(doc.querySelectorAll("use"));
    expect(uses.length).toBeGreaterThan(2);
    for (const u of uses) {
      const target = doc.getElementById(u.getAttribute("href")!.slice(1));
      expect(target, u.getAttribute("href")!).not.toBeNull();
      // The outline lies in the same drawn copy as the use that places it.
      expect(target!.closest("svg svg")).toBe(u.closest("svg svg"));
    }
  }, 60000);
});
