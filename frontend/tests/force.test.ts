import { describe, expect, it } from "vitest";
import { DEFAULT_FORCE, FORCE_TICKS, ForceSim, flowRanks, forceLayout, seededRandom, type ForceInput } from "../src/force";

/** A small synthetic graph: a chain with a fork and a join. */
const nodes = ["a", "b", "c", "d", "e", "f"].map((id) => ({ id, w: 200, h: 80 }));
const links = [
  { source: "a", target: "b" },
  { source: "b", target: "c" },
  { source: "b", target: "d" },
  { source: "c", target: "e" },
  { source: "d", target: "e" },
  { source: "e", target: "f" },
];
const input = (seed: number, extra: Partial<ForceInput> = {}): ForceInput => ({ nodes, links, params: { ...DEFAULT_FORCE, seed }, direction: "LR", ...extra });
const run = (seed: number, ticks: number, extra: Partial<ForceInput> = {}) => {
  const s = new ForceSim(input(seed, extra));
  s.tick(ticks);
  return [...s.centers()].map(([id, c]) => `${id}:${c.x.toFixed(6)},${c.y.toFixed(6)}`).join("|");
};

describe("the seeded random source", () => {
  it("gives the same numbers for the same seed and others for another", () => {
    const a = seededRandom(5);
    const b = seededRandom(5);
    const c = seededRandom(6);
    const xs = [a(), a(), a()];
    expect(xs).toEqual([b(), b(), b()]);
    expect(xs).not.toEqual([c(), c(), c()]);
    for (const x of xs) expect(x).toBeGreaterThanOrEqual(0);
    for (const x of xs) expect(x).toBeLessThan(1);
  });
});

describe("force layout", () => {
  it("one seed gives one layout after a fixed number of ticks", () => {
    expect(run(7, 40)).toBe(run(7, 40));
    expect(run(7, FORCE_TICKS)).toBe(run(7, FORCE_TICKS));
  });

  it("another seed gives another layout", () => {
    expect(run(7, 40)).not.toBe(run(8, 40));
    expect(run(7, FORCE_TICKS)).not.toBe(run(8, FORCE_TICKS));
  });

  it("a pinned node stays where it was put", () => {
    const pins = new Map([["c", { x: 1234, y: -567 }]]);
    const s = new ForceSim(input(3, { pins }));
    s.settle();
    const c = s.centers().get("c")!;
    expect(c.x).toBe(1234);
    expect(c.y).toBe(-567);
    // The others are placed around it.
    const near = Math.hypot(s.centers().get("e")!.x - 1234, s.centers().get("e")!.y + 567);
    expect(near).toBeLessThan(2000);
  });

  it("pin and unpin work on a running simulation", () => {
    const s = new ForceSim(input(3));
    s.settle();
    s.pin("a", 10, 20);
    s.reheat(0.3);
    s.tick(30);
    expect(s.centers().get("a")).toEqual({ x: 10, y: 20 });
    s.unpin("a");
    s.reheat(0.3);
    s.tick(30);
    expect(s.centers().get("a")).not.toEqual({ x: 10, y: 20 });
  });

  it("runs to rest in a fixed number of ticks and every centre is finite", () => {
    const s = new ForceSim(input(1));
    expect(s.rested).toBe(false);
    s.settle();
    expect(s.rested).toBe(true);
    expect(s.ticks).toBeLessThanOrEqual(FORCE_TICKS + 2);
    for (const c of s.centers().values()) {
      expect(Number.isFinite(c.x)).toBe(true);
      expect(Number.isFinite(c.y)).toBe(true);
    }
  });

  it("keeps boxes apart at rest", () => {
    const at = forceLayout(input(2));
    const ids = [...at.keys()];
    for (let i = 0; i < ids.length; i++) {
      for (let j = i + 1; j < ids.length; j++) {
        const a = at.get(ids[i])!;
        const b = at.get(ids[j])!;
        const apart = Math.abs(a.x - b.x) >= 200 - 1 || Math.abs(a.y - b.y) >= 80 - 1;
        expect(apart, `${ids[i]} and ${ids[j]}`).toBe(true);
      }
    }
  });

  it("reads in the direction of the flow: the first node lies before the last", () => {
    const lr = forceLayout(input(1, { direction: "LR" }));
    expect(lr.get("a")!.x).toBeLessThan(lr.get("f")!.x);
    const tb = forceLayout(input(1, { direction: "TB" }));
    expect(tb.get("a")!.y).toBeLessThan(tb.get("f")!.y);
  });

  it("starts from given centres when asked, so a warm start continues where the screen is", () => {
    const first = forceLayout(input(1));
    const s = new ForceSim(input(1, { start: first }));
    s.tick(1);
    for (const [id, c] of s.centers()) {
      expect(Math.hypot(c.x - first.get(id)!.x, c.y - first.get(id)!.y)).toBeLessThan(60);
    }
  });

  it("a link to an unknown node or to itself is ignored", () => {
    const s = new ForceSim({ ...input(1), links: [...links, { source: "a", target: "zzz" }, { source: "a", target: "a" }] });
    s.settle();
    expect(s.centers().size).toBe(6);
  });
});

describe("flow ranks", () => {
  it("gives the longest path depth and survives a cycle", () => {
    const r = flowRanks(["a", "b", "c", "d"], [{ source: "a", target: "b" }, { source: "b", target: "c" }, { source: "a", target: "c" }]);
    expect([r.get("a"), r.get("b"), r.get("c"), r.get("d")]).toEqual([0, 1, 2, 0]);
    const cyc = flowRanks(["a", "b"], [{ source: "a", target: "b" }, { source: "b", target: "a" }]);
    expect(cyc.size).toBe(2);
  });
});
