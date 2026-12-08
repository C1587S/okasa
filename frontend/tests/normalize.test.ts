import { describe, expect, it } from "vitest";
import { normalizePayload } from "../src/normalize";
import { visibleGraph } from "../src/graph";
import { decodeHash, decodeState, encodeHash, encodeState, sanitizeState } from "../src/state";
import { nestedPayload, samplePayload } from "./helpers";

describe("normalizePayload", () => {
  it("keeps a valid payload as it is", () => {
    const raw = samplePayload();
    const p = normalizePayload(raw);
    expect(p.nodes!.map((n) => n.id)).toEqual(raw.nodes!.map((n) => n.id));
    expect(p.edges!.map((e) => e.key)).toEqual(raw.edges!.map((e) => e.key));
    expect(p.groups!.map((g) => g.members)).toEqual(raw.groups!.map((g) => g.members));
    // Fields of the contract pass through untouched.
    expect(p.edges!.map((e) => [e.line, e.tone])).toEqual(raw.edges!.map((e) => [e.line, e.tone]));
    expect(p.nodes![1].changes).toEqual(raw.nodes![1].changes);
    expect(p.themes!.paper.min_size).toBe(raw.themes!.paper.min_size);
  });

  it("does not translate old shapes", () => {
    const raw = samplePayload() as unknown as { options: Record<string, unknown>; edges: Record<string, unknown>[] };
    raw.options = { face: "compact" };
    delete raw.edges[0].line;
    const p = normalizePayload(raw);
    expect((p.options as Record<string, unknown>).face_style).toBeUndefined();
    expect(p.edges![0].line).toBeUndefined();
  });

  it("does not trust references", () => {
    const p = nestedPayload();
    p.edges!.push({ key: "bad", source: "src", target: "ghost" });
    p.groups![0].members!.push("nobody");
    p.groups![1].parent = "missing";
    p.nodes![1].glyph = { name: "g", assets: { paper: "nokey", dark: "nokey" }, width: 10, height: 10 };
    const n = normalizePayload(p);
    expect(n.edges!.map((e) => e.key)).not.toContain("bad");
    expect(n.groups![0].members).not.toContain("nobody");
    expect(n.groups![1].parent).toBeNull();
    expect(() => visibleGraph(n, [])).not.toThrow();
  });

  it("drops duplicate ids and keys", () => {
    const p = nestedPayload();
    p.nodes!.push({ ...p.nodes![0] });
    p.edges!.push({ ...p.edges![0] });
    const n = normalizePayload(p);
    expect(n.nodes!.length).toBe(nestedPayload().nodes!.length);
    expect(n.edges!.length).toBe(nestedPayload().edges!.length);
  });

  it("survives garbage", () => {
    for (const raw of [null, 1, "x", [], {}, { nodes: 5, edges: "no", groups: {}, themes: 3 }] as unknown[]) {
      expect(() => normalizePayload(raw)).not.toThrow();
    }
    const p = normalizePayload({ payload_version: "0.2", nodes: [null, { id: 3 }, { id: "a" }, { id: "a" }] });
    expect(p.nodes!.map((n) => n.id)).toEqual(["a"]);
    expect(p.edges).toEqual([]);
    expect(p.assets).toEqual({});
  });

  it("does not change its input", () => {
    const raw = samplePayload();
    const before = JSON.stringify(raw);
    normalizePayload(raw);
    expect(JSON.stringify(raw)).toBe(before);
  });
});

describe("groups without members", () => {
  it("are kept in the payload and not drawn", () => {
    const p = nestedPayload();
    p.groups!.push({ id: "empty", kind: "stage", label: "Empty", members: [] });
    const n = normalizePayload(p);
    expect(n.groups!.map((g) => g.id)).toContain("empty");
    const vg = visibleGraph(n, []);
    expect(vg.expanded.map((g) => g.id)).not.toContain("empty");
    expect(vg.collapsed.map((g) => g.id)).not.toContain("empty");
  });
});

describe("face_style in the state", () => {
  it("round trips through the hash and migrates the 0.2 key", () => {
    const hash = encodeState({ face: "block", theme: "dark" });
    expect(decodeState(hash)).toEqual({ face: "block", theme: "dark" });
    expect(sanitizeState({ face: "compact" })).toEqual({ face: "compact" });
    expect(sanitizeState({ face: "huge" })).toEqual({});
    expect(sanitizeState({ face: "huge" })).toEqual({});
  });

  it("keeps the interface state beside the view state", () => {
    const hash = encodeHash({ face: "compact", tracks: ["dim:region"] }, { legend: true, inspector: false, view: "figure" });
    const back = decodeHash(hash)!;
    expect(back.state).toEqual({ face: "compact", tracks: ["dim:region"] });
    expect(back.ui).toEqual({ legend: true, inspector: false, view: "figure" });
    expect("ui" in back.state).toBe(false);
  });
});
