import { readFileSync } from "node:fs";
import { resolve } from "node:path";
import { describe, expect, it } from "vitest";
import type { ViewPayload } from "../src/payload";
import { changeLine, hasDisc, headerBadge, recordText, rowMarks, stepLines } from "../src/rowfacts";

const load = (name: string): ViewPayload => JSON.parse(readFileSync(resolve(process.cwd(), "../tests/fixtures/view-0.3", name), "utf8")) as ViewPayload;
const p = load("schema_style.payload.json");
const node = (id: string) => p.nodes!.find((n) => n.id === id)!;

describe("change marks of a row, as the static figure prints them", () => {
  const marks = rowMarks(p);

  it("a contracted row gets Σ and the name it came from", () => {
    expect(marks.get("aggregated#admin")).toEqual({ entry: "Σ", from: "region", leaves: false });
  });

  it("a row that no link carries on gets − on a data node, and a sink gets none", () => {
    expect(marks.get("weights#region")?.leaves).toBe(true);
    expect(marks.get("lookup#admin")?.leaves).toBe(true);
    expect(marks.get("renamed#batch")?.leaves).toBe(true);
    expect(marks.get("aggregated#year")).toBeUndefined();
    expect([...marks.keys()].some((k) => k.startsWith("report#"))).toBe(false);
  });

  it("a new row gets +, a contraction into a new row gets Σ, and source and pass rows get nothing", () => {
    expect(marks.get("out#quantile")?.entry).toBe("+");
    // The stats step selects two years of the year dimension.
    expect(marks.get("stats#year")).toEqual({ entry: "⊂", from: null, leaves: false });
    expect(marks.get("renamed#pathway")).toEqual({ entry: "↦", from: "scenario", leaves: false });
    expect(marks.get("raw#region")).toBeUndefined();
  });
});

describe("text of a row face", () => {
  it("prints the format, and external with its system, in the header at full detail", () => {
    expect(headerBadge(node("weights"), "full")).toBe("parquet");
    expect(headerBadge(node("weights"), "minimal")).toBeNull();
    expect(headerBadge(node("lookup"), "full")).toBe("external · Synthetic archive");
    expect(headerBadge(node("lookup"), "minimal")).toBe("external");
  });

  it("prints op, needs and the warn line broken after its colon, under an operation", () => {
    // The weights are per_source, as the extensive step needs, so it prints no warn line.
    expect(stepLines(p, node("aggregate_ext"), "full").map((l) => l.kind)).toEqual(["op", "needs"]);
    expect(stepLines(p, node("aggregate_ext"), "minimal").map((l) => l.kind)).toEqual(["needs"]);
    // The intensive step needs per_destination weights: the warn line breaks after its colon.
    const warned = stepLines(p, node("aggregate_int"), "full");
    expect(warned.map((l) => l.kind)).toEqual(["op", "needs", "warn", "warn_more", "record"]);
    expect(warned[2].text).toBe("W here is per_source:");
    // The synthetic plan declares per_destination weights under an extensive sum.
    const s = load("synthetic_plan.payload.json");
    const agg = s.nodes!.find((n) => n.id === "agg")!;
    const lines = stepLines(s, agg, "full");
    const warn = lines.findIndex((l) => l.kind === "warn");
    expect(lines[warn].text).toBe("W here is per_destination:");
    expect(lines[warn + 1]).toEqual(expect.objectContaining({ kind: "warn_more", text: "aggregate raises" }));
    expect(stepLines(s, agg, "minimal").map((l) => l.kind)).toContain("warn_more");
  });

  it("writes the change line of a tui operation box: entry marks, new names, removed names", () => {
    expect(changeLine(p, node("aggregate_ext"))).toBe("Σ admin ← region");
    expect(changeLine(p, node("stats"))).toBe("⊂ year  +quantile  −batch");
  });

  it("puts the disc on the member a spec names as the default, and on no other", () => {
    // The one_of group `kind` names aggregate_ext as the default.
    expect(hasDisc(p, node("aggregate_ext"))).toBe(true);
    expect(hasDisc(p, node("aggregate_int"))).toBe(false);
    expect(hasDisc(p, node("aggregate_ratio"))).toBe(false);
    // A node outside a group has none.
    expect(hasDisc(p, node("stats"))).toBe(false);
  });

  it("prints a config record as the figures do", () => {
    expect(recordText({ file: "run.toml", key: "data.kind", value: "extensive" })).toBe("[data] kind = extensive");
    expect(recordText({ file: "run.yaml", key: "menu_discs", value: "risk_aversion", argument: true })).toBe("call: menu_discs = risk_aversion");
  });
});
