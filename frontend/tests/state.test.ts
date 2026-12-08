import { describe, expect, it, vi } from "vitest";
import { HASH_LIMIT, compactState, debounce, decodeHash, decodeState, encodeHashLimited, encodeState, mergeState, sanitizeState } from "../src/state";
import { DEFAULT_FORCE } from "../src/force";
import { ViewerStore } from "../src/store";
import { samplePayload } from "./helpers";
import { FALLBACK_LIGHT, roleColorVar, tokensToCssVars } from "../src/tokens";

describe("view state encoding", () => {
  it("round trips every field", () => {
    const s = {
      collapsed: ["a", "b/c"],
      selected: "node é ü",
      viewport: { x: 12.5, y: -40, zoom: 0.75 },
      direction: "TB" as const,
      arrange: "force" as const,
      force: { seed: 7, charge: -300, link: 120, collide: 1, frozen: true },
      positions: { a: [10.5, -20] as [number, number] },
      hidden: ["x"],
      face: "compact" as const,
      theme: "dark" as const,
      tracks: ["dim:region"],
    };
    const hash = encodeState(s);
    expect(hash.startsWith("#okasa=")).toBe(true);
    expect(hash).toMatch(/^#okasa=[A-Za-z0-9_-]+$/);
    expect(decodeState(hash)).toEqual(s);
    expect(JSON.parse(atob(hash.slice(7).replace(/-/g, "+").replace(/_/g, "/"))).version).toBe("0.3");
  });

  it("drops null fields and gives an empty hash for an empty state", () => {
    expect(encodeState({ selected: null, tracks: null })).toBe("");
    expect(compactState({ selected: null, theme: "dark" })).toEqual({ theme: "dark" });
  });

  it("returns null for foreign or broken hashes", () => {
    expect(decodeState("")).toBeNull();
    expect(decodeState("#other=1")).toBeNull();
    expect(decodeState("#okasa=!!!")).toBeNull();
    expect(decodeState("#okasa=" + btoa("not json"))).toBeNull();
  });

  it("validates decoded values", () => {
    const hostile = { collapsed: [1, 2], selected: 5, viewport: { x: "a", y: 1, zoom: 1 }, direction: "XX", face: "big", theme: "neon theme!", trace: {}, tracks: [1], positions: { a: [1] }, force: { seed: -1 }, arrange: "spiral", extra: 1 };
    expect(sanitizeState(hostile)).toEqual({});
    expect(sanitizeState({ viewport: { x: 0, y: 0, zoom: 0 } })).toEqual({});
    expect(sanitizeState(null)).toEqual({});
  });

  it("merges with null clearing and undefined ignored", () => {
    expect(mergeState({ selected: "a", theme: "dark" }, { selected: null, theme: undefined })).toEqual({ selected: null, theme: "dark" });
  });
});

describe("debounce", () => {
  it("fires once after the delay and can be cancelled", () => {
    vi.useFakeTimers();
    const fn = vi.fn();
    const d = debounce(fn, 100);
    d(1);
    d(2);
    vi.advanceTimersByTime(99);
    expect(fn).not.toHaveBeenCalled();
    vi.advanceTimersByTime(2);
    expect(fn).toHaveBeenCalledTimes(1);
    expect(fn).toHaveBeenCalledWith(2);
    d(3);
    d.cancel();
    vi.advanceTimersByTime(500);
    expect(fn).toHaveBeenCalledTimes(1);
    vi.useRealTimers();
  });
});

describe("ViewerStore", () => {
  it("resolves defaults from the payload", () => {
    const st = new ViewerStore(samplePayload()).getSnapshot();
    expect(st.collapsed).toEqual(["reduce"]);
    expect(st.direction).toBe("LR");
    expect(st.theme).toBe("paper");
    // No face is fixed: the theme decides it.
    expect(st.face).toBeNull();
    expect(st.selected).toBeNull();
  });

  it("applies an override over the payload state", () => {
    const st = new ViewerStore(samplePayload(), { theme: "dark", collapsed: [], selected: "median" }).getSnapshot();
    expect(st.theme).toBe("dark");
    expect(st.collapsed).toEqual([]);
    expect(st.selected).toBe("median");
  });

  it("ignores a selection that is not in the payload", () => {
    expect(new ViewerStore(samplePayload(), { selected: "nope" }).getSnapshot().selected).toBeNull();
  });

  it("notifies on change and not on equal state", () => {
    const store = new ViewerStore(samplePayload());
    const seen: string[] = [];
    store.onChange = (s) => seen.push(String(s.selected));
    expect(store.setState({ selected: "impacts" })).toBe(true);
    expect(store.setState({ selected: "impacts" })).toBe(false);
    expect(store.setState({ selected: null })).toBe(true);
    expect(seen).toEqual(["impacts", "null"]);
  });

  it("null resets a field to the payload default", () => {
    const store = new ViewerStore(samplePayload());
    store.setState({ collapsed: [], direction: "TB" });
    expect(store.getSnapshot().collapsed).toEqual([]);
    store.setState({ collapsed: null, direction: null });
    expect(store.getSnapshot().collapsed).toEqual(["reduce"]);
    expect(store.getSnapshot().direction).toBe("LR");
  });

  it("selects edge keys and group ids", () => {
    const store = new ViewerStore(samplePayload());
    store.setState({ selected: "impacts->mean" });
    expect(store.getSnapshot().selected).toBe("impacts->mean");
    store.setState({ selected: "prepare" });
    expect(store.getSnapshot().selected).toBe("prepare");
  });
});

describe("tokens to CSS variables", () => {
  const light = samplePayload().themes!.paper;

  it("writes colours, status, fonts and roles", () => {
    const v = tokensToCssVars(light);
    expect(v["--d-canvas"]).toBe(light.colors.canvas);
    expect(v["--d-ink"]).toBe(light.colors.ink);
    expect(v["--d-code_bg"]).toBe(light.colors.code_bg);
    expect(v["--d-status-fail"]).toBe(light.status.fail);
    expect(v["--d-font-sans"]).toContain("Inter");
    expect(v["--d-font-min"]).toBe("11px");
    expect(v["--d-role-spatial"]).toBe(light.roles.spatial.color);
    expect(v["--d-role-spatial-1"]).toBe(light.roles.spatial.shades![1]);
    expect(v["--d-dash-target"]).toBe(light.roles.target.dash);
    expect(v["--d-dash-spatial"]).toBe("none");
  });

  it("differs between themes", () => {
    const dark = samplePayload().themes!.dark;
    expect(tokensToCssVars(dark)["--d-canvas"]).not.toBe(tokensToCssVars(light)["--d-canvas"]);
  });

  it("refuses values that could break out of a style", () => {
    const hostile = { ...light, colors: { ...light.colors, ink: "red; background: url(http://evil.example)" }, fonts: { ...light.fonts, sans: "x}</style><script>" } };
    const v = tokensToCssVars(hostile);
    expect(v["--d-ink"]).toBe("#888888");
    expect(v["--d-font-sans"]).toBe("sans-serif");
  });

  it("never lets the minimum text size go below 11 px", () => {
    expect(tokensToCssVars({ ...light, fonts: { ...light.fonts, min_size: "8" } })["--d-font-min"]).toBe("11px");
  });

  it("falls back to light tokens and resolves role variables", () => {
    expect(tokensToCssVars(undefined)["--d-canvas"]).toBe(FALLBACK_LIGHT.colors.canvas);
    expect(roleColorVar(light, "target", 1)).toBe("var(--d-role-target-1)");
    expect(roleColorVar(light, "unheard-of", 0)).toBe("var(--d-role-other)");
    expect(roleColorVar(light, "target", 9)).toBe("var(--d-role-target)");
  });
});

describe("view state 0.3", () => {
  const full = {
    version: "0.3" as const,
    selected: "apply",
    collapsed: ["g"],
    hidden: ["x"],
    viewport: { x: 1, y: 2, zoom: 1.5 },
    arrange: "radial" as const,
    direction: "TB" as const,
    force: { seed: 7, charge: -300, link: 120, collide: 1, frozen: true },
    positions: { wts: [420, 80] as [number, number], apply: [700.5, 300] as [number, number] },
    tracks: ["dim:GID_1", "dim:time"],
    marks: { wts: "m1" as const, apply: "m4" as const },
    notes: { wts: "check this" },
    theme: "dark" as const,
    icons: "math",
    detail: "full" as const,
    face: "compact" as const,
  };

  it("round trips every key through the hash", () => {
    const back = decodeState(encodeState(full));
    expect(back).toEqual({ ...full, version: undefined });
    expect(JSON.parse(atob(encodeState(full).slice(7).replace(/-/g, "+").replace(/_/g, "/"))).version).toBe("0.3");
  });

  it("migrates a 0.2 state", () => {
    const old = { collapsed: ["a"], trace: "region", theme: "light", face_style: "block", direction: "TB", legacy: 1 };
    expect(sanitizeState(old)).toEqual({ collapsed: ["a"], tracks: ["dim:region"], theme: "paper", face: "block", direction: "TB" });
  });

  it("migrates an old hash", () => {
    const hash = "#okasa=" + btoa(JSON.stringify({ trace: "gas", theme: "light", face_style: "compact" })).replace(/\+/g, "-").replace(/\//g, "_").replace(/=+$/, "");
    expect(decodeState(hash)).toEqual({ tracks: ["dim:gas"], theme: "paper", face: "compact" });
  });

  it("drops unknown keys, wrong types and values out of range", () => {
    const hostile = {
      arrange: "spiral",
      force: { seed: -3, charge: 5, link: 0, collide: "x", frozen: "yes" },
      positions: { a: [1, Number.POSITIVE_INFINITY], b: [1], c: "no", ["__proto__"]: [1, 2], d: [3, 4] },
      tracks: [1, 2],
      marks: { a: "m9", b: "red", c: "m2" },
      notes: { a: 7, b: "" },
      icons: "../../etc",
      detail: { x: 1 },
      hidden: "x",
      surprise: true,
    };
    expect(sanitizeState(hostile)).toEqual({ positions: { d: [3, 4] }, marks: { c: "m2" } });
  });

  it("keeps at most four tracks, 500 notes of 1,000 characters and a bounded set of positions", () => {
    expect(sanitizeState({ tracks: ["a", "b", "c", "d", "e"] }).tracks).toEqual(["a", "b", "c", "d"]);
    const notes = Object.fromEntries(Array.from({ length: 600 }, (_, i) => [`n${i}`, "x"]));
    expect(Object.keys(sanitizeState({ notes }).notes!).length).toBe(500);
    expect(sanitizeState({ notes: { a: "y".repeat(1001), b: "y".repeat(1000) } }).notes).toEqual({ b: "y".repeat(1000) });
    const positions = Object.fromEntries(Array.from({ length: 6000 }, (_, i) => [`p${i}`, [i, i]]));
    expect(Object.keys(sanitizeState({ positions }).positions!).length).toBe(5000);
  });

  it("writes positions into the hash while it is shorter than 16 KB", () => {
    const ui = { legend: false, inspector: true, view: "graph" as const };
    const r = encodeHashLimited({ positions: { a: [1, 2] }, notes: { a: "hi" } }, ui);
    expect(r.trimmed).toBe(false);
    expect(decodeHash(r.hash)!.state).toEqual({ positions: { a: [1, 2] }, notes: { a: "hi" } });
  });

  it("drops positions and notes above 16 KB and sets the notice flag", () => {
    const ui = { legend: false, inspector: true, view: "graph" as const };
    const positions = Object.fromEntries(Array.from({ length: 900 }, (_, i) => [`node_number_${i}`, [i * 10.5, i * 3.5] as [number, number]]));
    const r = encodeHashLimited({ arrange: "manual", positions, selected: "a", notes: { a: "n" } }, ui);
    expect(r.trimmed).toBe(true);
    expect(r.hash.length).toBeLessThanOrEqual(HASH_LIMIT);
    const back = decodeHash(r.hash)!.state;
    expect(back.positions).toBeUndefined();
    expect(back.notes).toBeUndefined();
    expect(back.arrange).toBe("manual");
    expect(back.selected).toBe("a");
  });

  it("the store resolves 0.3 keys, drops positions of unknown nodes and reports the 0.3 state", () => {
    const p = samplePayload();
    const id = p.nodes![0].id;
    const store = new ViewerStore(p, { arrange: "force", force: { seed: 9 }, positions: { [id]: [10, 20], ghost: [1, 1] }, tracks: ["dim:region"], marks: { [id]: "m2" }, notes: { [id]: "hello" } });
    const st = store.getSnapshot();
    expect(st.arrange).toBe("force");
    expect(st.force).toEqual({ seed: 9, charge: DEFAULT_FORCE.charge, link: DEFAULT_FORCE.link, collide: DEFAULT_FORCE.collide, frozen: false });
    expect(st.positions).toEqual({ [id]: [10, 20] });
    expect(st.tracks).toEqual(["dim:region"]);
    const out = store.getState();
    expect(out.version).toBe("0.3");
    expect(out.arrange).toBe("force");
    expect(out.positions).toEqual({ [id]: [10, 20] });
    expect(out.tracks).toEqual(["dim:region"]);
    expect(out.force?.seed).toBe(9);
    expect("trace" in out).toBe(false);
    expect("face_style" in out).toBe(false);
    expect(out.theme).toBe("paper");
  });

  it("setState replaces positions and the 0.2 keys still work", () => {
    const p = samplePayload();
    const id = p.nodes![0].id;
    const store = new ViewerStore(p);
    store.setState({ positions: { [id]: [5, 6] } });
    expect(store.getState().positions).toEqual({ [id]: [5, 6] });
    store.setState({ positions: null });
    expect(store.getState().positions).toBeUndefined();
    // A 0.2 patch, as an old widget or hash sends it.
    store.setState({ trace: "region" } as never);
    expect(store.getState().tracks).toEqual(["dim:region"]);
    store.setState({ trace: null } as never);
    expect(store.getState().tracks).toBeUndefined();
    store.setState({ face_style: "block" } as never);
    expect(store.getState().face).toBe("block");
  });
});

describe("the viewer never uses localStorage", () => {
  it("is absent from every source file", async () => {
    const { readdirSync, readFileSync } = await import("node:fs");
    const { resolve } = await import("node:path");
    const dir = resolve(process.cwd(), "src");
    for (const f of readdirSync(dir).filter((x) => /\.(ts|tsx)$/.test(x))) {
      expect(readFileSync(resolve(dir, f), "utf8"), f).not.toMatch(/localStorage|sessionStorage/);
    }
  });
});
