/**
 * Canvas part C, item 6 (critic C8): a size that comes from documentation prints `1,200 *` wherever it prints, with the
 * sentence of the mark once in the inspector. Payload 0.3 carries `size_source` on each row and dimension. The viewer
 * reads that field only and never guesses it from the flow dimension.
 */
import { readFileSync } from "node:fs";
import { resolve } from "node:path";
import { afterEach, beforeAll, describe, expect, it } from "vitest";
import { cleanup, render, waitFor } from "@testing-library/react";
import { Inspector, resolveSelection } from "../src/Inspector";
import { mount, type ViewerHandle } from "../src/mount";
import { ViewerContext, markedSize, sizeSource } from "../src/parts";
import type { ViewPayload } from "../src/payload";
import { installDomMocks } from "./helpers";

const raw = readFileSync(resolve(process.cwd(), "../tests/fixtures/view-0.3/schema_style.payload.json"), "utf8");
const SRC = "benchmarks/README.md:4";
/** The fixture with every `size_source` cleared: a size that no documentation states. */
const plain = (): ViewPayload => JSON.parse(raw.replace(/"size_source": "[^"]*"/g, '"size_source": null')) as ViewPayload;
/** The payload as Python writes it for a dimension with a stated source: on the rows, the node dimensions and the flow dimension. */
const sourced = (): ViewPayload => {
  const p = plain();
  for (const n of p.nodes ?? []) {
    for (const r of n.rows ?? []) if (r.name === "region") r.size_source = SRC;
    for (const d of n.dims ?? []) if (d.name === "region") d.size_source = SRC;
  }
  p.dims!.find((d) => d.name === "region")!.size_source = SRC;
  for (const owner of [...(p.nodes ?? []), ...(p.edges ?? []), ...(p.groups ?? []), p]) {
    for (const sec of owner.sections ?? []) for (const d of sec.dims ?? []) if (d.name === "region") d.size_source = SRC;
  }
  return p;
};
const schemaStyle = sourced();
/** The fixture with the source on the flow dimension only. The rows and node dimensions say nothing. */
const flowOnly = (): ViewPayload => {
  const p = plain();
  p.dims!.find((d) => d.name === "region")!.size_source = SRC;
  return p;
};

beforeAll(installDomMocks);
let handle: ViewerHandle | null = null;
afterEach(() => {
  handle?.destroy();
  handle = null;
  cleanup();
  document.body.replaceChildren();
});

describe("where a size comes from", () => {
  it("reads size_source on the item itself, and only for a known size", () => {
    expect(sizeSource(schemaStyle, { size: 24378, size_source: "README.md:110" })).toBe("README.md:110");
    expect(sizeSource(schemaStyle, { size: null, size_source: "README.md:110" })).toBeNull();
    expect(sizeSource(schemaStyle, { size: 3, size_source: null })).toBeNull();
    expect(sizeSource(schemaStyle, { size: 3, size_source: " " })).toBeNull();
    expect(markedSize(24378, "README.md:110")).toBe("24,378 *");
    expect(markedSize(null, "README.md:110")).toBe("?");
  });

  it("no fallback through the flow dimension of the same name", () => {
    const p = flowOnly();
    const row = p.nodes!.find((n) => n.id === "raw")!.rows!.find((r) => r.name === "region")!;
    expect(row.size).toBe(1200);
    expect(sizeSource(p, row)).toBeNull();
  });

  it("on the sourced fixture every region row carries the source, and no year row does", () => {
    const rows = (schemaStyle.nodes ?? []).flatMap((n) => n.rows ?? []).filter((r) => r.kind === "dim");
    const region = rows.filter((r) => r.name === "region");
    const year = rows.filter((r) => r.name === "year");
    expect(region.length).toBeGreaterThan(3);
    expect(year.length).toBeGreaterThan(3);
    for (const r of region) expect(sizeSource(schemaStyle, r), r.id).toBe(SRC);
    for (const r of year) expect(sizeSource(schemaStyle, r), r.id).toBeNull();
    expect(sizeSource(schemaStyle, schemaStyle.dims!.find((d) => d.name === "region")!)).toBe(SRC);
    expect(sizeSource(schemaStyle, schemaStyle.dims!.find((d) => d.name === "year")!)).toBeNull();
  });
});

function renderInspector(payload: ViewPayload, id: string) {
  const ctx = { payload, themeName: "schema", tokens: payload.themes?.schema, face: "table" as const, vertical: false, detail: "full" as const, icons: null, tracks: [] as string[], toggleTrack() {}, marks: {}, notes: {}, hl: null, rowMarkOf: () => undefined, selected: null, toggleGroup() {}, select() {}, announce() {} };
  return render(
    <ViewerContext.Provider value={ctx}>
      <Inspector payload={payload} selection={resolveSelection(payload, id)} />
    </ViewerContext.Provider>,
  );
}

describe("the mark prints wherever the size prints", () => {
  it("the edge inspector: 1,200 * and 'stated in', and the sentence once", () => {
    const { container } = renderInspector(schemaStyle, "weights->aggregate_ext:weights");
    expect(container.textContent).toContain("1,200 *");
    expect(container.textContent).toContain("stated in benchmarks/README.md:4");
    expect(container.textContent).not.toContain("from the input");
    expect(container.querySelectorAll(".dn-source-note").length).toBe(1);
    expect(container.querySelector(".dn-source-note")!.textContent).toBe("* stated in benchmarks/README.md:4, not read from the data or the config.");
  });

  it("the node inspector: the rows carry the mark, and the sentence follows once", () => {
    const { container } = renderInspector(schemaStyle, "raw");
    const rows = container.querySelector(".dn-rows-table")!;
    expect(rows.textContent).toContain("1,200 *");
    expect(container.querySelectorAll(".dn-rows-table + .dn-source-note").length).toBe(1);
  });

  it("without a source no mark prints", () => {
    const { container } = renderInspector(plain(), "weights->aggregate_ext:weights");
    expect(container.textContent).toContain("1,200");
    expect(container.textContent).not.toContain("1,200 *");
  });

  it("the table face: the size cell of the region row, and none on year", async () => {
    const el = document.createElement("div");
    document.body.appendChild(el);
    handle = mount(el, sourced(), { state: { collapsed: [] } });
    await waitFor(() => expect(el.querySelectorAll(".react-flow__node").length).toBeGreaterThan(5), { timeout: 15000 });
    const cell = el.querySelector<HTMLElement>('.react-flow__node [data-row="raw#region"] .dn-c-size')!;
    expect(cell.textContent).toBe("1,200 *");
    expect(cell.title).toBe("* stated in benchmarks/README.md:4, not read from the data or the config.");
    const gid = el.querySelector<HTMLElement>('.react-flow__node [data-row="raw#year"] .dn-c-size')!;
    expect(gid.textContent).not.toContain("*");
    expect(gid.title).toBe("");
  }, 30000);
});
