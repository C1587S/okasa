import { readFileSync } from "node:fs";
import { resolve } from "node:path";
import { afterEach, beforeAll, describe, expect, it } from "vitest";
import { act, cleanup, waitFor } from "@testing-library/react";
import { buildFlow } from "../src/flow";
import { visibleGraph } from "../src/graph";
import { mount, type ViewerHandle } from "../src/index";
import { layoutGraph } from "../src/layout";
import { linkWires, offsetPolyline } from "../src/links";
import { normalizePayload } from "../src/normalize";
import type { ViewPayload } from "../src/payload";
import { ViewerStore } from "../src/store";
import { branchPoints, highlight, trackById } from "../src/tracks";
import { installDomMocks } from "./helpers";

const load = (name: string): ViewPayload => normalizePayload(JSON.parse(readFileSync(resolve(process.cwd(), "../tests/fixtures/view-0.3", name), "utf8")));
const p = load("schema_style.payload.json");

beforeAll(installDomMocks);
let handle: ViewerHandle | null = null;
afterEach(() => {
  handle?.destroy();
  handle = null;
  cleanup();
  document.body.replaceChildren();
});

describe("tracks are looked up by id", () => {
  it("highlights exactly the rows, links, edges and nodes of the track", () => {
    const t = trackById(p, "dim:admin")!;
    const h = highlight(p, ["dim:admin"])!;
    expect([...h.rows.keys()].sort()).toEqual([...t.rows!].sort());
    expect([...h.links.keys()].sort()).toEqual([...t.links!].sort());
    expect([...h.edges.keys()].sort()).toEqual([...t.edges!].sort());
    expect([...h.nodes.keys()].sort()).toEqual([...t.nodes!].sort());
  });

  it("gives channels in the order of the state, at most four, and ignores unknown ids", () => {
    const h = highlight(p, ["dim:region", "nope", "dim:admin", "dim:year", "dim:batch", "dim:scenario"])!;
    expect(h.channels.map((c) => [c.n, c.track.id])).toEqual([
      [1, "dim:region"],
      [2, "dim:admin"],
      [3, "dim:year"],
      [4, "dim:batch"],
    ]);
    expect(highlight(p, ["nope"])).toBeNull();
    expect(highlight(p, [])).toBeNull();
    // A row on two tracks lists both channels.
    expect(highlight(p, ["dim:admin", "dim:region"])!.edges.get("weights->aggregate_ext:weights")).toEqual([1, 2]);
  });

  it("puts tags of tracks 1 and 2 at starts and branch points. Alternatives of a one_of are no join", () => {
    const t = trackById(p, "dim:admin")!;
    // weights feeds three members of a one_of: a split. aggregated receives the three alternatives: not a join.
    // stats joins the flow and the names, out splits to the two views, report joins them.
    expect(branchPoints(p, t)).toEqual(["weights", "stats", "out", "report"]);
    const h = highlight(p, ["dim:admin"])!;
    expect([...h.startTags.keys()].sort()).toEqual([...t.starts!].sort());
    expect([...h.branchTags.keys()]).toEqual(["weights", "stats", "out", "report"]);
  });

  it("puts the tag of tracks 3 and 4 at every node they pass", () => {
    const h = highlight(p, ["dim:region", "dim:year", "dim:admin"])!;
    const t = trackById(p, "dim:admin")!;
    const tagged = new Set([...h.startTags].filter(([, c]) => c.includes(3)).map(([id]) => id).concat([...h.branchTags].filter(([, c]) => c.includes(3)).map(([id]) => id)));
    expect([...tagged].sort()).toEqual([...t.nodes!].sort());
  });

  it("switching arrangement, theme or detail keeps the tracks", () => {
    const store = new ViewerStore(load("schema_style.payload.json"), { tracks: ["dim:admin", "dim:region"] });
    store.setState({ arrange: "force" });
    store.setState({ theme: "schema" });
    store.setState({ detail: "minimal" });
    store.setState({ arrange: "radial" });
    expect(store.getSnapshot().tracks).toEqual(["dim:admin", "dim:region"]);
    expect(store.toggleTrack("dim:year")).toBe(true);
    expect(store.toggleTrack("dim:batch")).toBe(true);
    expect(store.toggleTrack("dim:scenario")).toBe(false);
    expect(store.getSnapshot().tracks).toHaveLength(4);
    expect(store.toggleTrack("dim:admin")).toBe(true);
    expect(store.getSnapshot().tracks).toEqual(["dim:region", "dim:year", "dim:batch"]);
  });
});

describe("wires of tracked links", () => {
  it("run row, operation, row: row handles where the face draws the row, the node handle on an operation", async () => {
    const vg = visibleGraph(p, []);
    const sizes = new Map(vg.nodes.map((n) => [n.id, { w: 200, h: 120 }]));
    const layout = await layoutGraph(vg, sizes, "LR", "flow");
    const hl = highlight(p, ["dim:admin"]);
    const wires = linkWires({ payload: p, vg, layout, hl, face: "table", detail: "full", vertical: false });
    const t = trackById(p, "dim:admin")!;
    // Every link of the track is on exactly one wire, and no other link is.
    const carried = wires.flatMap((w) => w.links).sort();
    expect(carried).toEqual([...t.links!].sort());
    const into = wires.find((w) => w.links.includes("weights->aggregate_ext:weights#admin"))!;
    expect(into.sourceHandle).toBe("out:weights#admin");
    expect(into.targetHandle).toBe("in:aggregate_ext");
    const outOf = wires.find((w) => w.links.includes("aggregate_ext->aggregated#admin"))!;
    expect(outOf.sourceHandle).toBe("out:aggregate_ext");
    expect(outOf.targetHandle).toBe("in:aggregated#admin");
    // In the card face no row is drawn, so every wire uses node handles.
    const card = linkWires({ payload: p, vg, layout, hl, face: "card", detail: "full", vertical: false });
    expect(card.every((w) => !w.sourceHandle.includes("#") && !w.targetHandle.includes("#"))).toBe(true);
    // A wire replaces the quiet edge it rides on, and lists its links on the drawn line.
    const flow = buildFlow(vg, layout, null, false, null, false, undefined, { hl, wires });
    const keys = new Set(flow.edges.map((e) => e.id));
    expect(keys.has("aggregate_ext->aggregated")).toBe(false);
    expect(keys.has("raw->mean_batch")).toBe(true);
    const drawn = flow.edges.find((e) => e.type === "link" && (e.data as { links: string[] }).links.includes("aggregate_ext->aggregated#admin"))!;
    expect((drawn.domAttributes as Record<string, string>)["data-link"]).toBe("aggregate_ext->aggregated#admin");
    // Everything off the track is dimmed.
    const dimmed = flow.nodes.filter((n) => n.className?.includes("dn-dim")).map((n) => n.id).sort();
    expect(dimmed).toEqual(["mean_batch", "raw", "reduced"]);
  }, 20000);

  it("a second track on the same edge runs 3.5 px to the right of the first", () => {
    const line = [
      { x: 0, y: 0 },
      { x: 100, y: 0 },
    ];
    expect(offsetPolyline(line, 3.5)).toEqual([
      { x: 0, y: 3.5 },
      { x: 100, y: 3.5 },
    ]);
  });

  it("draws the tracked rows of the open tracks and nothing else in the page", async () => {
    const el = document.createElement("div");
    document.body.appendChild(el);
    handle = mount(el, load("schema_style.payload.json"), { state: { collapsed: [], tracks: ["dim:admin", "dim:region"] } });
    await waitFor(() => expect(el.querySelectorAll(".dn-row-tracked").length).toBeGreaterThan(0), { timeout: 15000 });
    const t1 = trackById(p, "dim:admin")!;
    const t2 = trackById(p, "dim:region")!;
    const drawnRows = new Set(Array.from(el.querySelectorAll<HTMLElement>(".react-flow__node [data-row]")).map((r) => r.dataset.row!));
    const tracked = Array.from(el.querySelectorAll<HTMLElement>(".react-flow__node .dn-row-tracked")).map((r) => r.dataset.row!).sort();
    expect(tracked).toEqual([...t1.rows!, ...t2.rows!].filter((r) => drawnRows.has(r)).sort());
    expect(el.querySelector(".okasa-trackkey")!.textContent).toContain("admin (target)");
    act(() => handle!.setState({ tracks: null }));
    await waitFor(() => expect(el.querySelectorAll(".dn-row-tracked").length).toBe(0));
  }, 30000);
});
