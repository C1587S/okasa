import sampleJson from "../../tests/fixtures/view/sample.payload.json";
import type { ViewPayload } from "../src/payload";

/* eslint-disable @typescript-eslint/no-explicit-any */

/**
 * Bring a 0.2 test payload to the 0.3 shape the viewer reads. Test scaffolding only: the viewer itself refuses 0.2.
 * Art keys `light` and `dark` become `assets.paper` and `assets.dark`, themes `light` becomes `paper`,
 * `face_style` becomes `face`. Each dimension gets a `dim:<name>` track with the nodes and edges that carry it,
 * so the tests of tracking keep their meaning. A 0.3 payload passes unchanged.
 */
export function to03(raw: unknown): ViewPayload {
  const p = JSON.parse(JSON.stringify(raw)) as any;
  if (!p || p.payload_version !== "0.2") return p as ViewPayload;
  p.payload_version = "0.3";
  const art = (a: any) => (a && !a.assets ? { name: a.name, width: a.width, height: a.height, assets: { paper: a.light, dark: a.dark } } : a);
  const sections = (list: any[] | undefined) => (list ?? []).map((s) => ({ ...s, art: art(s.art) }));
  for (const n of p.nodes ?? []) {
    n.glyph = art(n.glyph);
    n.block = art(n.block);
    n.sections = sections(n.sections);
  }
  for (const e of p.edges ?? []) e.sections = sections(e.sections);
  for (const g of p.groups ?? []) g.sections = sections(g.sections);
  p.sections = sections(p.sections);
  if (p.figure) p.figure = art(p.figure);
  const themes: Record<string, any> = {};
  for (const [name, t] of Object.entries<any>(p.themes ?? {})) {
    const fonts = { ...(t.fonts ?? {}) };
    if (fonts.serif && !fonts.math) fonts.math = fonts.serif;
    delete fonts.serif;
    themes[name === "light" ? "paper" : name] = { family: "paper", face: "card", ...t, fonts };
  }
  p.themes = themes;
  const o = p.options ?? {};
  p.options = { ...o, face: o.face ?? o.face_style ?? "card", theme: o.theme === "light" || !o.theme ? "paper" : o.theme };
  delete p.options.face_style;
  const s = p.state ?? {};
  const st: any = { ...s };
  if (s.trace) st.tracks = [`dim:${s.trace}`];
  if (s.face_style) st.face = s.face_style;
  if (s.theme === "light") st.theme = "paper";
  delete st.trace;
  delete st.face_style;
  p.state = st;
  // Tracks: one per dimension name, with the nodes and edges that carry it.
  const names: string[] = [];
  const role = new Map<string, string>();
  for (const n of p.nodes ?? []) {
    for (const d of [...(n.dims ?? []), ...(n.input_dims ?? [])]) {
      if (!names.includes(d.name)) names.push(d.name);
      if (!role.has(d.name) && d.role) role.set(d.name, d.role);
    }
  }
  for (const d of p.dims ?? []) if (!names.includes(d.name)) names.push(d.name);
  p.tracks = names.map((name) => {
    const nodes = (p.nodes ?? []).filter((n: any) => [...(n.dims ?? []), ...(n.input_dims ?? [])].some((d: any) => d.name === name)).map((n: any) => n.id);
    const edges = (p.edges ?? []).filter((e: any) => (e.dims ?? []).includes(name)).map((e: any) => e.key);
    return { id: `dim:${name}`, kind: "dim", name, label: name, role: role.get(name) ?? null, rows: [], links: [], edges, nodes, starts: [], ends: [], summary: `${name} · ${nodes.length} nodes` };
  });
  return p as ViewPayload;
}

/** The shared synthetic fixture, in the 0.3 shape. A fresh deep copy for each test. */
export function samplePayload(): ViewPayload {
  return to03(sampleJson);
}

/** A small payload with nested groups and edges that cross group borders. */
export function nestedPayload(): ViewPayload {
  const node = (id: string, parent: string | null, groups: string[]) => ({
    id,
    kind: "op" as const,
    label: id,
    parent,
    groups,
  });
  return {
    payload_version: "0.3",
    id: "nested",
    title: "Nested",
    nodes: [
      node("src", null, []),
      node("a1", "inner", ["inner", "outer"]),
      node("a2", "inner", ["inner", "outer"]),
      node("b1", "outer", ["outer"]),
      node("sink", null, []),
    ],
    groups: [
      { id: "outer", kind: "stage", label: "Outer", members: ["inner", "b1"], parent: null },
      { id: "inner", kind: "one_of", label: "Inner", members: ["a1", "a2"], parent: "outer" },
    ],
    edges: [
      { key: "src->a1", source: "src", target: "a1", kind: "data" },
      { key: "src->a2", source: "src", target: "a2", kind: "data" },
      { key: "a1->b1", source: "a1", target: "b1", kind: "data" },
      { key: "a2->b1", source: "a2", target: "b1", kind: "data" },
      { key: "b1->sink", source: "b1", target: "sink", kind: "data" },
      { key: "a1->a2", source: "a1", target: "a2", kind: "control" },
    ],
  };
}

/** jsdom has no layout engine. These are the pieces React Flow and the viewer need. */
export function installDomMocks(): void {
  class RO {
    constructor(_cb: ResizeObserverCallback) {}
    observe() {}
    unobserve() {}
    disconnect() {}
  }
  (globalThis as unknown as { ResizeObserver: unknown }).ResizeObserver = RO;
  class Matrix {
    m22: number;
    constructor(t?: string) {
      const m = /scale\(([-\d.]+)\)/.exec(t ?? "");
      this.m22 = m ? Number(m[1]) : 1;
    }
  }
  (globalThis as unknown as { DOMMatrixReadOnly: unknown }).DOMMatrixReadOnly = Matrix;
  Object.defineProperty(HTMLElement.prototype, "offsetWidth", {
    configurable: true,
    get(this: HTMLElement) {
      return this.classList?.contains("okasa-root") ? ((globalThis as unknown as { __rootWidth?: number }).__rootWidth ?? 1400) : 180;
    },
  });
  // A large canvas, so a layout fits and the plain flow is chosen. Tests that want a small canvas change it.
  Object.defineProperty(HTMLElement.prototype, "clientWidth", {
    configurable: true,
    get(this: HTMLElement) {
      return this.classList?.contains("okasa-canvas") ? ((globalThis as unknown as { __canvasW?: number }).__canvasW ?? 3000) : 0;
    },
  });
  Object.defineProperty(HTMLElement.prototype, "clientHeight", {
    configurable: true,
    get(this: HTMLElement) {
      return this.classList?.contains("okasa-canvas") ? 2000 : 0;
    },
  });
  Object.defineProperty(HTMLElement.prototype, "offsetHeight", { configurable: true, get: () => 70 });
}
