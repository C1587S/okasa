/**
 * Canvas part C, item 8 (critic C7): the inspector in a scientist's order. The document: caveats, notes, checks, then
 * provenance collapsed to repository, commit and a count of paths. A node: label, kind and id in muted text, caveats,
 * what it needs, rows, config records, checks, notes, and provenance last.
 */
import { readFileSync } from "node:fs";
import { resolve } from "node:path";
import { afterEach, describe, expect, it } from "vitest";
import { cleanup, render } from "@testing-library/react";
import { Inspector, resolveSelection } from "../src/Inspector";
import { ViewerContext } from "../src/parts";
import type { ViewPayload } from "../src/payload";
import { to03 } from "./helpers";

const load = (f: string) => JSON.parse(readFileSync(resolve(process.cwd(), "../tests/fixtures/view-0.3", f), "utf8")) as ViewPayload;
const schemaStyle = load("schema_style.payload.json");
const plan = load("synthetic_plan.payload.json");
/** A synthetic concept with checks, notes and a code path. */
const kind = load("kind_normalization.synthetic.payload.json");
/** The same concept without its checks: the order of the other sections must hold. */
const unchecked = (): ViewPayload => {
  const p = JSON.parse(JSON.stringify(kind)) as ViewPayload;
  p.checks = [];
  for (const n of p.nodes ?? []) n.sections = (n.sections ?? []).filter((s) => s.id !== "checks");
  p.sections = (p.sections ?? []).filter((s) => s.id !== "checks");
  return p;
};
/** A synthetic flow whose provenance names paths and a note. */
const followup = to03(JSON.parse(readFileSync(resolve(process.cwd(), "../tests/fixtures/view/slurm_followup.payload.json"), "utf8")));
/** Synthetic provenance rows: a repository, a commit and two paths, put before the rows the fixture holds. */
const rowsOf = (key: string, value: string) => ({ key, value, mono: false, copyable: false, tone: null });
for (const sec of [...(followup.sections ?? [])]) {
  if (sec.id === "provenance" && sec.rows) {
    sec.rows = [rowsOf("repository", "example/toy"), rowsOf("commit", "0".repeat(40)), rowsOf("path", "a.py"), rowsOf("path", "b.py"), ...sec.rows];
  }
}

afterEach(cleanup);

function renderInspector(payload: ViewPayload, id: string | null) {
  const ctx = { payload, themeName: "schema", tokens: payload.themes?.schema, face: "table" as const, vertical: false, detail: "full" as const, icons: null, tracks: [] as string[], toggleTrack() {}, marks: {}, notes: {}, hl: null, rowMarkOf: () => undefined, selected: null, toggleGroup() {}, select() {}, announce() {} };
  return render(
    <ViewerContext.Provider value={ctx}>
      <Inspector payload={payload} selection={resolveSelection(payload, id)} />
    </ViewerContext.Provider>,
  );
}
const headings = (el: HTMLElement) => Array.from(el.querySelectorAll("h3")).map((h) => h.textContent);

describe("the document", () => {
  it("reads caveats, notes, checks, then provenance, and prints the checks once", () => {
    const p = { ...kind, caveats: ["Synthetic caveat."] };
    const { container } = renderInspector(p, null);
    const h = headings(container);
    expect(h.indexOf("Caveats")).toBe(0);
    expect(h.indexOf("Notes")).toBeGreaterThan(h.indexOf("Caveats"));
    expect(h.indexOf("Checks")).toBeGreaterThan(h.indexOf("Notes"));
    expect(h.indexOf("Provenance")).toBeGreaterThan(h.indexOf("Checks"));
    expect(h.filter((x) => x === "Checks")).toHaveLength(1);
  });

  it("collapses the provenance to repository and commit, and a count of paths that opens on a click", () => {
    const { container } = renderInspector(followup, null);
    const prov = container.querySelector(".dn-provenance")!;
    const shown = Array.from(prov.querySelectorAll(":scope > .dn-kv dt")).map((d) => d.textContent);
    expect(shown).toEqual(["repository", "commit"]);
    const more = prov.querySelector("details")!;
    expect(more.open).toBe(false);
    expect(more.querySelector("summary")!.textContent).toBe("2 paths and notes");
    expect(more.querySelectorAll("dt").length).toBeGreaterThanOrEqual(4);
  });
});

describe("a node", () => {
  it("opens with the label, then its kind and id in muted text", () => {
    const { container } = renderInspector(schemaStyle, "aggregate_ext");
    expect(container.querySelector("h2")!.textContent).toBe("aggregate · extensive");
    const line = container.querySelector(".dn-insp-id")!;
    expect(line.textContent).toContain("operation · aggregate_ext");
    expect(line.querySelector(".dn-muted")).not.toBeNull();
  });

  it("reads what it needs, rows, config, checks and notes before the other sections, and its implementation last", () => {
    const { container } = renderInspector(plan, "agg");
    const h = headings(container);
    const at = (t: string) => h.indexOf(t);
    expect(at("Rows")).toBeGreaterThanOrEqual(0);
    expect(at("Config")).toBeGreaterThan(at("Rows"));
    expect(at("Checks")).toBeGreaterThan(at("Config"));
    expect(at("Overview")).toBeGreaterThan(at("Checks"));
    const c = renderInspector(kind, "total").container;
    const h2 = headings(c);
    expect(h2.indexOf("Needs")).toBeGreaterThanOrEqual(0);
    expect(h2.indexOf("Needs")).toBeLessThan(h2.indexOf("Checks"));
    expect(h2.indexOf("Checks")).toBeLessThan(h2.indexOf("Notes"));
    expect(h2.indexOf("Notes")).toBeLessThan(h2.indexOf("Overview"));
    expect(h2[h2.length - 1]).toBe("Implementation");
  });

  it("keeps that order on a concept without checks", () => {
    const h = headings(renderInspector(unchecked(), "total").container);
    expect(h.indexOf("Checks")).toBe(-1);
    expect(h.indexOf("Needs")).toBeGreaterThanOrEqual(0);
    expect(h.indexOf("Needs")).toBeLessThan(h.indexOf("Notes"));
    expect(h.indexOf("Notes")).toBeLessThan(h.indexOf("Overview"));
    expect(h[h.length - 1]).toBe("Implementation");
  });
});
