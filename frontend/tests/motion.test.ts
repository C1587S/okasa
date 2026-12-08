/** Trace motion: the stops of a track, their text, the tween maths and the equal time of every step. */
import { readFileSync } from "node:fs";
import { resolve } from "node:path";
import { describe, expect, it } from "vitest";
import { normalizePayload } from "../src/normalize";
import type { ViewPayload } from "../src/payload";
import { ease, MOTION_LINE, motionLines, ORDER_LINE, pathOf, place, pointAt, positionAt, schedule, SPEEDS, stageLine, stagesOf, TRAVEL, wirePoints, type Stop } from "../src/motion";
import type { Wire } from "../src/links";
import { trackById } from "../src/tracks";

const load = (name: string): ViewPayload => normalizePayload(JSON.parse(readFileSync(resolve(process.cwd(), "../tests/fixtures/view-0.3", name), "utf8")));
const schemaStyle = load("schema_style.payload.json");
const stagesFor = (id: string) => stagesOf(schemaStyle, trackById(schemaStyle, id)!)!;

describe("the stages of a track", () => {
  it("reads the stages Python gives and never walks the links itself", () => {
    const t = trackById(schemaStyle, "dim:year")!;
    const a = stagesOf(schemaStyle, t)!;
    const moved = { ...t, motion: [...(t.motion ?? [])].reverse() };
    const b = stagesOf(schemaStyle, moved)!;
    expect(a.map((s) => s.stops.map((p) => p.node))).toEqual((t.motion ?? []).map((st) => st.map((p) => p.node)));
    expect(b.map((s) => s.stops.map((p) => p.node))).toEqual([...(t.motion ?? [])].reverse().map((st) => st.map((p) => p.node)));
    expect(a[0].stops[0].node).toBe("raw");
  });

  it("starts with every source of the track in one stage and ends where the dimension is removed or written out", () => {
    const stages = stagesFor("dim:region");
    expect(stages[0].stops.map((s) => s.node)).toEqual(["raw", "weights", "lookup"]);
    expect(stages[0].text).toBe("At the same step: region starts at Synthetic projections; Synthetic weights; Synthetic lookup service.");
    expect(stages[0].travels).toBe(false);
    const last = stages[stages.length - 1];
    expect(last.stops.every((s) => s.end)).toBe(true);
    expect(last.text).toContain("The track ends here.");
  });

  it("makes the members of a one_of group one stop, names the group and marks every member", () => {
    const stages = stagesFor("dim:region");
    const stop = stages.flatMap((s) => s.stops).find((s) => s.group?.endsWith("kind"))!;
    expect(stop.marks).toHaveLength(3);
    expect(stop.name).toMatch(/^one of: /);
    expect(stop.name).toContain("(chosen)"); // the payload names the default member
    expect(stages.flatMap((s) => s.stops).filter((s) => s.marks.some((m) => stop.marks.includes(m)))).toHaveLength(1);
    expect(stop.text).toContain("at one of: ");
    // A group without a default names no member as chosen.
    const t = trackById(schemaStyle, "dim:region")!;
    const motion = (t.motion ?? []).map((st) => st.map((s) => (s.group?.endsWith("kind") ? { ...s, chosen: null } : s)));
    const open = stagesOf(schemaStyle, { ...t, motion })!.flatMap((s) => s.stops).find((s) => s.group?.endsWith("kind"))!;
    expect(open.name).not.toContain("chosen");
  });

  it("names the chosen member first and says chosen in words", () => {
    const t = trackById(schemaStyle, "dim:region")!;
    const motion = (t.motion ?? []).map((st) => st.map((s) => (s.group?.endsWith("kind") ? { ...s, chosen: s.members![1], node: s.members![1] } : s)));
    const stop = stagesOf(schemaStyle, { ...t, motion })!.flatMap((s) => s.stops).find((s) => s.group?.endsWith("kind"))!;
    const titles = stop.name.replace(/^one of: /, "").split(", ");
    expect(titles[0]).toMatch(/\(chosen\)$/);
    expect(titles.filter((x) => x.includes("(chosen)"))).toHaveLength(1);
    expect(stop.marks).toHaveLength(3);
  });

  it("says every stop of a stage in one line, with the words for several", () => {
    const t = trackById(schemaStyle, "dim:region")!;
    const stages = stagesOf(schemaStyle, t)!;
    const many = stages.find((s, i) => i > 0 && s.stops.length > 1)!;
    expect(many.text.startsWith("At the same step: ")).toBe(true);
    for (const stop of many.stops) expect(many.text).toContain(stop.text);
    expect(many.travel).toBe(`Moving to ${many.stops.map((s) => s.name).join("; ")}.`);
    const one = stages.find((s) => s.stops.length === 1 && s.index > 0)!;
    expect(one.text.startsWith("At the same step")).toBe(false);
  });

  it("says the text on arrival and `Moving to` while the markers travel", () => {
    const stage = stagesFor("dim:region")[1];
    expect(stageLine(stage, 0)).toBe(stage.travel);
    expect(stageLine(stage, 0.99)).toBe(stage.travel);
    expect(stageLine(stage, 1)).toBe(stage.text);
    expect(stageLine(undefined, 1)).toBe("");
  });

  it("stops where the dimension changes and says the change in the words of the payload", () => {
    const stop = stagesFor("dim:batch").flatMap((s) => s.stops).find((s) => s.node === "stats")!;
    expect(stop.kind).toBe("reduce");
    expect(stop.text).toMatch(/^batch at .+\. Reduced\. The track ends here\.$/);
    expect(stop.legs.length).toBe(1);
  });

  it("gives every stop a node of the payload and every stage a text", () => {
    const ids = new Set((schemaStyle.nodes ?? []).map((n) => n.id));
    let seen = 0;
    for (const t of schemaStyle.tracks ?? []) {
      for (const g of stagesOf(schemaStyle, t) ?? []) {
        expect(g.text.length).toBeGreaterThan(5);
        for (const s of g.stops) {
          seen++;
          expect(ids.has(s.node)).toBe(true);
          expect(g.text).toContain(s.name);
        }
      }
    }
    expect(seen).toBeGreaterThan(20);
  });

  it("adds the order line when a stage holds several stops or a group, and not else", () => {
    expect(motionLines(stagesFor("dim:region"))).toEqual([MOTION_LINE, ORDER_LINE]);
    const t = trackById(schemaStyle, "dim:year")!;
    const single = stagesOf(schemaStyle, { ...t, motion: [[t.motion![0][0]], [t.motion![1][0]]] })!;
    expect(motionLines(single)).toEqual([MOTION_LINE]);
    expect(ORDER_LINE).toBe("Stops shown together have no order between them.");
  });

  it("offers nothing for a track without stages", () => {
    const t = trackById(schemaStyle, "dim:year")!;
    expect(stagesOf(schemaStyle, { ...t, motion: [] })).toBeNull();
    expect(stagesOf(schemaStyle, { ...t, motion: undefined })).toBeNull();
  });

  it("ignores a link id the payload does not hold", () => {
    const t = trackById(schemaStyle, "dim:year")!;
    const stages = stagesOf(schemaStyle, { ...t, motion: [[{ node: "stats", kind: "contract", links: ["nope"], end: true }]] })!;
    expect(stages[0].stops[0].legs).toEqual([]);
    expect(stages[0].text).toContain("at ");
  });
});

const wire = (links: string[], points: { x: number; y: number }[], cubic = false): Wire =>
  ({ id: links.join(), channel: 1, edgeKey: "e", payloadEdge: "e", links, source: "a", target: "b", sourceHandle: "", targetHandle: "", fromRow: false, toRow: false, points, cubic }) as Wire;

describe("tween maths", () => {
  const line = [
    { x: 0, y: 0 },
    { x: 10, y: 0 },
    { x: 10, y: 10 },
  ];
  it("finds the point at a fraction of the length", () => {
    expect(pointAt(line, 0)).toEqual({ x: 0, y: 0 });
    expect(pointAt(line, 0.5)).toEqual({ x: 10, y: 0 });
    expect(pointAt(line, 0.75)).toEqual({ x: 10, y: 5 });
    expect(pointAt(line, 1)).toEqual({ x: 10, y: 10 });
    expect(pointAt([], 0.5)).toBeUndefined();
  });
  it("samples a cubic wire and keeps its ends", () => {
    const p = wirePoints(wire(["l"], [{ x: 0, y: 0 }, { x: 10, y: 0 }, { x: 20, y: 10 }, { x: 30, y: 10 }], true));
    expect(p.length).toBeGreaterThan(4);
    expect(p[0]).toEqual({ x: 0, y: 0 });
    expect(p[p.length - 1]).toEqual({ x: 30, y: 10 });
  });
  it("eases with fixed ends", () => {
    expect(ease(0)).toBe(0);
    expect(ease(1)).toBe(1);
    expect(ease(0.5)).toBe(0.5);
    expect(ease(0.25)).toBeLessThan(0.25);
  });
  it("joins the wires of the legs of a stop, in order, and skips a leg without a wire", () => {
    const stop = { legs: ["l1", "l0", "ghost"] } as Stop;
    const path = pathOf(stop, [wire(["l0"], [{ x: 5, y: 0 }, { x: 9, y: 0 }]), wire(["l1"], [{ x: 0, y: 0 }, { x: 5, y: 0 }])]);
    expect(path).toEqual([{ x: 0, y: 0 }, { x: 5, y: 0 }, { x: 9, y: 0 }]);
  });
  it("places one marker for each stop of a stage, on the node anchor when no wire arrives", () => {
    const mk = (node: string, legs: string[] = []) => ({ node, kind: "carried", name: node, text: "", legs, end: false, marks: [node] }) as Stop;
    const stage = { index: 0, stops: [mk("a"), mk("b", ["l0"])], text: "", travel: "", travels: true };
    const anchor = (n: string) => (n === "a" ? { x: 3, y: 4 } : n === "b" ? { x: 50, y: 4 } : undefined);
    const placed = place([stage], { stage: 0, f: 1 }, [wire(["l0"], [{ x: 0, y: 0 }, { x: 20, y: 0 }])], anchor);
    expect(placed).toEqual([{ x: 3, y: 4, node: "a" }, { x: 20, y: 0, node: "b" }]);
    expect(place([stage], { stage: 0, f: 1 }, [], () => undefined)).toEqual([]);
  });
});

describe("motion states order, never time", () => {
  const stops = stagesFor("dim:region");
  it("gives every step the same time, whatever its length on the canvas", () => {
    const run = schedule(stops, 8, 1000);
    const perStop = new Map<number, number>();
    for (const t of run) perStop.set(t.pos.stage, (perStop.get(t.pos.stage) ?? 0) + t.ms);
    expect(perStop.size).toBe(stops.length);
    for (const ms of perStop.values()) expect(Math.round(ms)).toBe(1000);
  });
  it("has one frame per tween position and one rest frame for each travelling stop", () => {
    const travelling = stops.filter((s) => s.travels).length;
    const still = stops.length - travelling;
    expect(schedule(stops, 8, 1000)).toHaveLength(travelling * 9 + still);
  });
  it("has no tween under reduced motion: one frame for each stage", () => {
    const run = schedule(stops, 0, 1000);
    expect(run).toHaveLength(stops.length);
    expect(run.every((t) => t.pos.f === 1)).toBe(true);
  });
  it("reads the position at a time of the run from equal steps", () => {
    expect(positionAt(stops, 0, 1000)).toEqual({ stage: 0, f: 1 });
    const second = stops.findIndex((s) => s.travels);
    const at = positionAt(stops, second * 1000 + 300, 1000)!;
    expect(at.stage).toBe(second);
    expect(at.f).toBeCloseTo(0.3 / TRAVEL);
    expect(positionAt(stops, stops.length * 1000, 1000)).toBeNull();
  });
  it("offers three speeds that change the time of a step only", () => {
    expect(SPEEDS.map((s) => s.id)).toEqual(["slow", "normal", "fast"]);
    expect(SPEEDS[0].ms).toBeGreaterThan(SPEEDS[1].ms);
    expect(SPEEDS[1].ms).toBeGreaterThan(SPEEDS[2].ms);
  });
  it("keeps the fixed line", () => {
    expect(MOTION_LINE).toBe("Motion shows the order of steps, not time.");
  });
});
