/**
 * Canvas part C, item 3 (critic C2): no `ok` mark where nothing was read. A node shows a mark only for `warn` and `fail`
 * unless files were read. The inspector lists checks that pass under a plain heading, without a glyph. A plan's chip
 * says `plan`. The payload says what is a plan (`plan`) and whether its adapter read files (`plan.inspect`).
 */
import { readFileSync } from "node:fs";
import { resolve } from "node:path";
import { afterEach, beforeAll, describe, expect, it } from "vitest";
import { cleanup, render, waitFor } from "@testing-library/react";
import { Inspector, resolveSelection } from "../src/Inspector";
import { mount, type ViewerHandle } from "../src/mount";
import { ViewerContext } from "../src/parts";
import type { ViewPayload } from "../src/payload";
import { canvasStatus, filesRead, isPlan, modeWord } from "../src/rowfacts";
import { installDomMocks, to03 } from "./helpers";

const load = (f: string) => JSON.parse(readFileSync(resolve(process.cwd(), "../tests/fixtures/view-0.3", f), "utf8")) as ViewPayload;
const schemaStyle = load("schema_style.payload.json");
const plan = load("synthetic_plan.payload.json");
/** A flow that states no normalization, so it has no checks. */
const plain = to03(JSON.parse(readFileSync(resolve(process.cwd(), "../tests/fixtures/view/towns.payload.json"), "utf8")));
/** A synthetic concept with one ok and one warn check. */
const kind = load("kind_normalization.synthetic.payload.json");
const copy = (p: ViewPayload): ViewPayload => JSON.parse(JSON.stringify(p)) as ViewPayload;
/** Add a bound file (its `file` section) to the first node. */
const bind = (p: ViewPayload): ViewPayload => {
  p.nodes![0].sections = [...(p.nodes![0].sections ?? []), { id: "file", title: "File", kind: "rows", rows: [{ key: "format", value: "parquet" }] }];
  return p;
};
/** The same document as no plan, with one bound file: an inspect view that read data. */
const read = (): ViewPayload => bind({ ...copy(plan), plan: null });
/** The plan as an adapter writes it with `--inspect`. */
const inspected = (): ViewPayload => {
  const p = copy(plan);
  p.plan = { ...p.plan!, inspect: true };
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

describe("the status rule of the canvas", () => {
  it("shows warn and fail always, ok and unknown only when files were read", () => {
    expect(canvasStatus(schemaStyle, "ok")).toBeNull();
    expect(canvasStatus(schemaStyle, "unknown")).toBeNull();
    expect(canvasStatus(schemaStyle, "warn")).toBe("warn");
    expect(canvasStatus(plan, "fail")).toBe("fail");
    expect(canvasStatus(plan, "ok")).toBeNull();
    expect(canvasStatus(read(), "ok")).toBe("ok");
    expect(canvasStatus(inspected(), "ok")).toBe("ok");
  });

  it("names the mode from the payload: plan when it carries `plan`, else inspect or concept", () => {
    expect(plan.plan).toEqual({ adapter: "synthetic", follows: "synthetic-tool@0000000", entry: "synthetic_tool.run", inspect: false });
    expect(modeWord(schemaStyle)).toBe("concept");
    expect(isPlan(schemaStyle)).toBe(false);
    expect(isPlan(plan)).toBe(true);
    expect(filesRead(plan)).toBe(false);
    expect(modeWord(plan)).toBe("plan");
    expect(modeWord(read())).toBe("inspect");
    expect(modeWord(inspected())).toBe("plan");
  });

  it("guesses nothing: config records make no plan, and a plan read files only when its adapter says so", () => {
    const records = { ...copy(plan), plan: null };
    expect((records.nodes ?? []).some((n) => (n.config ?? []).length > 0)).toBe(true);
    expect(isPlan(records)).toBe(false);
    expect(modeWord(records)).toBe("inspect");
    expect(filesRead(inspected())).toBe(true);
    expect(filesRead(bind(copy(plan)))).toBe(false);
    expect(modeWord(bind(copy(plan)))).toBe("plan");
  });
});

function renderInspector(payload: ViewPayload, id: string | null) {
  const ctx = { payload, themeName: "schema", tokens: payload.themes?.schema, face: "table" as const, vertical: false, detail: "full" as const, icons: null, tracks: [] as string[], toggleTrack() {}, marks: {}, notes: {}, hl: null, rowMarkOf: () => undefined, selected: null, toggleGroup() {}, select() {}, announce() {} };
  return render(
    <ViewerContext.Provider value={ctx}>
      <Inspector payload={payload} selection={resolveSelection(payload, id)} />
    </ViewerContext.Provider>,
  );
}

describe("the inspector lists checks that pass without a glyph", () => {
  it("document: warnings with their mark first, then the plain heading and the passed checks", () => {
    const { container } = renderInspector(kind, null);
    const sec = container.querySelector("[aria-labelledby='dn-sec-checks']")!;
    expect(sec.querySelector(".dn-status-ok")).toBeNull();
    const head = sec.querySelector(".dn-pass-head")!;
    expect(head.textContent).toBe("Config checks that pass");
    const warn = sec.querySelector(".dn-checks .dn-status-warn")!;
    // The warnings come before the heading.
    expect(warn.compareDocumentPosition(head) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy();
    const passed = (kind.checks ?? []).filter((c) => c.status === "ok").length;
    expect(passed).toBeGreaterThan(0);
    expect(sec.querySelectorAll(".dn-checks-pass li").length).toBe(passed);
    expect(sec.querySelector(".dn-check-sum")!.textContent).toContain(`${passed} pass`);
  });

  it("a node with a passed check: no tick in its checks", () => {
    const { container } = renderInspector(kind, "total");
    expect(container.querySelector(".dn-status-ok")).toBeNull();
    expect(container.textContent).toContain("Config checks that pass");
  });

  it("a flow that states no normalization lists no checks in its document", () => {
    expect(plain.checks ?? []).toHaveLength(0);
    const { container } = renderInspector(plain, null);
    expect(container.querySelector("[aria-labelledby='dn-sec-checks']")).toBeNull();
  });
});

describe("on the canvas", () => {
  it("a concept draws no ok mark, and keeps the warn mark", async () => {
    const el = document.createElement("div");
    document.body.appendChild(el);
    handle = mount(el, kind);
    await waitFor(() => expect(el.querySelectorAll(".react-flow__node").length).toBeGreaterThan(3), { timeout: 10000 });
    const canvas = el.querySelector(".okasa-canvas")!;
    expect(canvas.querySelector(".react-flow .dn-status-ok")).toBeNull();
    expect(canvas.querySelector(".react-flow .dn-status-warn")).not.toBeNull();
    expect(el.querySelector(".okasa-chip-mode")!.textContent).toBe("concept");
  }, 20000);

  it("a flow that states no normalization draws no status mark at all", async () => {
    const el = document.createElement("div");
    document.body.appendChild(el);
    handle = mount(el, plain);
    await waitFor(() => expect(el.querySelectorAll(".react-flow__node").length).toBeGreaterThan(5), { timeout: 10000 });
    const canvas = el.querySelector(".okasa-canvas")!;
    expect(canvas.querySelector(".react-flow .dn-status-ok")).toBeNull();
    expect(canvas.querySelector(".react-flow .dn-status-warn")).toBeNull();
    expect(el.querySelector(".okasa-chip-mode")!.textContent).toBe("concept");
  }, 20000);

  it("a plan says plan in its chip and draws no ok chip", async () => {
    const el = document.createElement("div");
    document.body.appendChild(el);
    handle = mount(el, plan);
    await waitFor(() => expect(el.querySelectorAll(".react-flow__node").length).toBeGreaterThan(3), { timeout: 10000 });
    expect(el.querySelector(".okasa-chip-mode")!.textContent).toBe("plan");
    expect(el.querySelector(".react-flow .dn-status-ok")).toBeNull();
  }, 20000);
});
