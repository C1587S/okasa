import { afterEach, beforeAll, describe, expect, it } from "vitest";
import { act, cleanup, fireEvent, waitFor } from "@testing-library/react";
import defaultExport, { mount, type ViewerHandle } from "../src/index";
import { installDomMocks, nestedPayload, samplePayload, to03 } from "./helpers";
import type { ViewPayload } from "../src/payload";

beforeAll(installDomMocks);

let handle: ViewerHandle | null = null;
afterEach(() => {
  handle?.destroy();
  handle = null;
  cleanup();
  document.body.innerHTML = "";
});

function host(): HTMLElement {
  const el = document.createElement("div");
  document.body.appendChild(el);
  return el;
}
const nodes = (el: HTMLElement) => el.querySelectorAll(".react-flow__node");
const key = (target: Element | Document, k: string, init: KeyboardEventInit = {}) =>
  act(() => {
    fireEvent.keyDown(target, { key: k, ...init });
  });

// Every real fixture from Python, found by name.
const fixtures = import.meta.glob("../../tests/fixtures/view/*.payload.json", { eager: true, import: "default" }) as Record<string, ViewPayload>;

describe("every fixture", () => {
  for (const [path, payload] of Object.entries(fixtures)) {
    const name = path.split("/").pop()!;
    it(`mounts ${name} and shows its labels`, async () => {
      const el = host();
      const p = to03(payload);
      handle = mount(el, p);
      const visible = () => nodes(el).length;
      await waitFor(() => expect(visible()).toBeGreaterThan(0), { timeout: 20000 });
      const text = el.querySelector(".react-flow__nodes")!.textContent ?? "";
      const open = new Set(handle.getState().collapsed ?? []);
      const first = (p.nodes ?? []).find((n) => !(n.groups ?? []).some((g) => open.has(g)));
      if (first) expect(text).toContain(first.label);
      expect(el.querySelector(".okasa-error")).toBeNull();
      // Every face style in both directions lays out without error.
      for (const fs of ["compact", "block", "card"] as const) {
        for (const dir of ["TB", "LR"] as const) {
          handle.setState({ face: fs, direction: dir });
          await waitFor(() => expect(visible()).toBeGreaterThan(0));
          if (fs === "compact") await waitFor(() => expect(el.querySelector(".dn-face-compact") ?? el.querySelector(".dn-collapsed")).not.toBeNull());
          expect(el.querySelector(".okasa-error")).toBeNull();
        }
      }
      expect(el.querySelector(".okasa-error")).toBeNull();
    }, 60000);
  }
  it("found the fixtures", () => {
    expect(Object.keys(fixtures).length).toBe(5);
  });
});

describe("tracks", () => {
  it("is set by a chip click, dims the rest and shows the track key", async () => {
    const el = host();
    handle = mount(el, samplePayload(), { state: { collapsed: [] } });
    await waitFor(() => expect(el.querySelector('.react-flow__node[data-id="median"]')).not.toBeNull(), { timeout: 5000 });
    const chip = el.querySelector<HTMLElement>('.react-flow__node[data-id="median"] .dn-chip[data-dim="region"]')!;
    act(() => {
      fireEvent.click(chip);
    });
    expect(handle.getState().tracks).toEqual(["dim:region"]);
    await waitFor(() => expect(el.querySelector(".okasa-trackkey")).not.toBeNull());
    expect(el.querySelector(".okasa-trackkey")!.textContent).toContain("region (spatial)");
    expect(el.querySelector(".okasa-trackkey")!.textContent).toContain("Tracked. Everything else is dimmed.");
    // A node without that dimension is dimmed.
    await waitFor(() => expect(el.querySelectorAll(".react-flow__node.dn-dim").length).toBeGreaterThan(0));
    act(() => {
      fireEvent.click(el.querySelector(".okasa-trackkey .dn-tk-close")!);
    });
    expect(handle.getState().tracks).toBeUndefined();
    expect(el.querySelector(".okasa-trackkey")).toBeNull();
  });

  it("Esc closes the tracks before it clears the selection", async () => {
    const el = host();
    handle = mount(el, samplePayload(), { state: { collapsed: [], tracks: ["dim:region"], selected: "impacts" } });
    await waitFor(() => expect(nodes(el).length).toBeGreaterThan(0), { timeout: 5000 });
    key(el.querySelector(".okasa-root")!, "Escape");
    expect(handle.getState().tracks).toBeUndefined();
    expect(handle.getState().selected).toBe("impacts");
    key(el.querySelector(".okasa-root")!, "Escape");
    expect(handle.getState().selected).toBeNull();
  });

  it("emphasizes a collapsed group that holds the dimension", async () => {
    const el = host();
    handle = mount(el, samplePayload(), { state: { tracks: ["dim:draw"] } });
    await waitFor(() => expect(el.querySelector('.react-flow__node[data-id="reduce"]')).not.toBeNull(), { timeout: 5000 });
    expect(el.querySelector('.react-flow__node[data-id="reduce"]')!.classList.contains("dn-dim")).toBe(false);
    expect(el.querySelector('.react-flow__node[data-id="result"]')!.classList.contains("dn-dim")).toBe(true);
  });
});

describe("search", () => {
  it("finds a hit, expands the groups that hide it, and selects it", async () => {
    const el = host();
    handle = mount(el, samplePayload());
    await waitFor(() => expect(el.querySelector('.react-flow__node[data-id="reduce"]')).not.toBeNull(), { timeout: 5000 });
    expect(el.querySelector('.react-flow__node[data-id="median"]')).toBeNull();
    const input = el.querySelector<HTMLInputElement>('input[role="combobox"]')!;
    act(() => {
      fireEvent.change(input, { target: { value: "MEDIAN" } });
    });
    const options = el.querySelectorAll('[role="option"]');
    expect(options.length).toBeGreaterThan(0);
    expect(options[0].textContent).toContain("Median over draws");
    act(() => {
      fireEvent.keyDown(input, { key: "ArrowDown" });
      fireEvent.keyDown(input, { key: "ArrowUp" });
      fireEvent.keyDown(input, { key: "Enter" });
    });
    expect(handle.getState().selected).toBe("median");
    expect(handle.getState().collapsed).toEqual([]);
    await waitFor(() => expect(el.querySelector('.react-flow__node[data-id="median"]')).not.toBeNull(), { timeout: 5000 });
  });

  it("says when nothing matches", async () => {
    const el = host();
    handle = mount(el, samplePayload());
    await waitFor(() => expect(nodes(el).length).toBeGreaterThan(0), { timeout: 5000 });
    const input = el.querySelector<HTMLInputElement>('input[role="combobox"]')!;
    act(() => {
      fireEvent.change(input, { target: { value: "qqqq" } });
    });
    expect(el.querySelector(".okasa-search-empty")!.textContent).toContain("No result");
  });

  it("opens with / and with Ctrl+K", async () => {
    const el = host();
    handle = mount(el, samplePayload());
    await waitFor(() => expect(nodes(el).length).toBeGreaterThan(0), { timeout: 5000 });
    const input = el.querySelector<HTMLInputElement>('input[role="combobox"]')!;
    key(document.body, "/");
    expect(document.activeElement).toBe(input);
    input.blur();
    key(document.body, "k", { ctrlKey: true });
    expect(document.activeElement).toBe(input);
  });

  it("picks a dimension hit as a trace", async () => {
    const el = host();
    handle = mount(el, samplePayload());
    await waitFor(() => expect(nodes(el).length).toBeGreaterThan(0), { timeout: 5000 });
    const input = el.querySelector<HTMLInputElement>('input[role="combobox"]')!;
    act(() => {
      fireEvent.change(input, { target: { value: "storm" } });
    });
    const opt = Array.from(el.querySelectorAll('[role="option"]')).find((o) => o.textContent?.startsWith("dim"))!;
    act(() => {
      fireEvent.mouseDown(opt);
    });
    expect(handle.getState().tracks).toEqual(["dim:storm"]);
  });
});

describe("keyboard and toolbar", () => {
  it("toggles legend, inspector, direction, theme and help with single keys", async () => {
    const el = host();
    handle = mount(el, samplePayload(), { state: { direction: "LR" } });
    await waitFor(() => expect(nodes(el).length).toBeGreaterThan(0), { timeout: 5000 });
    const root = el.querySelector(".okasa-root")!;
    expect(el.querySelector(".okasa-legend")).toBeNull();
    key(root, "l");
    expect(el.querySelector(".okasa-legend")).not.toBeNull();
    key(root, "l");
    expect(el.querySelector(".okasa-legend")).toBeNull();
    expect(el.querySelector(".okasa-inspector")).not.toBeNull();
    key(root, "i");
    expect(el.querySelector(".okasa-inspector")).toBeNull();
    key(root, "d");
    expect(handle.getState().direction).toBe("TB");
    key(root, "t");
    expect(handle.getState().theme).toBe("dark");
    key(root, "?", { shiftKey: true });
    expect(el.querySelector(".okasa-help")).not.toBeNull();
    key(root, "Escape");
    expect(el.querySelector(".okasa-help")).toBeNull();
    // The interface state is not view state.
    expect("ui" in handle.getState()).toBe(false);
  });

  it("moves focus along edges with the arrow keys and toggles groups with Space", async () => {
    const el = host();
    handle = mount(el, nestedPayload(), { state: { collapsed: [], direction: "LR" } });
    await waitFor(() => expect(el.querySelector('.react-flow__node[data-id="b1"]')).not.toBeNull(), { timeout: 5000 });
    const src = el.querySelector<HTMLElement>('.react-flow__node[data-id="src"]')!;
    src.focus();
    key(src, "ArrowRight");
    expect(document.activeElement?.getAttribute("data-id")).toMatch(/^a[12]$/);
    const inner = el.querySelector<HTMLElement>('.react-flow__node[data-id="inner"]')!;
    key(inner, " ");
    expect(handle.getState().collapsed).toEqual(["inner"]);
    await waitFor(() => expect(el.querySelector('.react-flow__node[data-id="a1"]')).toBeNull(), { timeout: 5000 });
    key(el.querySelector<HTMLElement>('.react-flow__node[data-id="inner"]')!, "Enter");
    expect(handle.getState().collapsed).toEqual([]);
  });

  it("has one Collapse all / Expand all toggle, in the View menu (canvas part C)", async () => {
    const el = host();
    handle = mount(el, nestedPayload(), { state: { collapsed: [] } });
    await waitFor(() => expect(el.querySelector('.react-flow__node[data-id="a1"]')).not.toBeNull(), { timeout: 5000 });
    const open = () => {
      const btn = Array.from(el.querySelectorAll<HTMLButtonElement>(".okasa-menubtn")).find((b) => /^View/.test(b.textContent ?? ""))!;
      act(() => {
        fireEvent.click(btn);
      });
    };
    const toggles = () => Array.from(el.querySelectorAll<HTMLButtonElement>(".okasa-menu button")).filter((b) => /all$/.test((b.textContent ?? "").trim()));
    open();
    expect(toggles()).toHaveLength(1);
    expect(toggles()[0].textContent!.trim()).toBe("Collapse all");
    act(() => {
      fireEvent.click(toggles()[0]);
    });
    expect(handle.getState().collapsed!.sort()).toEqual(["inner", "outer"]);
    await waitFor(() => {
      if (!el.querySelector(".okasa-menu")) open();
      expect(toggles()[0]?.textContent?.trim()).toBe("Expand all");
    });
    act(() => {
      fireEvent.click(toggles()[0]);
    });
    expect(handle.getState().collapsed).toEqual([]);
    expect(Array.from(el.querySelectorAll(".okasa-actions > button")).filter((b) => /all$/.test(b.textContent ?? ""))).toHaveLength(0);
  });

  it("offers no face in the View menu: the theme decides it. A state may still fix one", async () => {
    const el = host();
    handle = mount(el, samplePayload(), { state: { collapsed: [] } });
    await waitFor(() => expect(nodes(el).length).toBeGreaterThan(0), { timeout: 5000 });
    expect(el.querySelector(".okasa-actions .okasa-segment")).toBeNull();
    act(() => {
      fireEvent.click(Array.from(el.querySelectorAll<HTMLButtonElement>(".okasa-menubtn")).find((b) => /^View/.test(b.textContent ?? ""))!);
    });
    const labels = Array.from(el.querySelectorAll<HTMLElement>('.okasa-menu [role="menuitemradio"]')).map((b) => b.textContent ?? "");
    expect(labels.some((t) => /compact|block/.test(t))).toBe(false);
    const item = Array.from(el.querySelectorAll<HTMLElement>('.okasa-menu [role="menuitemradio"]')).find((b) => b.textContent === "minimal")!;
    expect(item.getAttribute("aria-checked")).toBe("false");
    act(() => {
      fireEvent.click(item);
    });
    expect(handle.getState().detail).toBe("minimal");
    expect(el.querySelector(".okasa-menu")).toBeNull();
    act(() => handle!.setState({ face: "compact" }));
    expect(handle.getState().face).toBe("compact");
    await waitFor(() => expect(el.querySelector(".dn-face-compact")).not.toBeNull());
  });

  it("sets direction and theme from the View menu", async () => {
    const el = host();
    handle = mount(el, samplePayload());
    await waitFor(() => expect(nodes(el).length).toBeGreaterThan(0), { timeout: 5000 });
    const open = () =>
      act(() => {
        fireEvent.click(Array.from(el.querySelectorAll<HTMLButtonElement>(".okasa-menubtn")).find((b) => /^View/.test(b.textContent ?? ""))!);
      });
    open();
    act(() => {
      fireEvent.click(Array.from(el.querySelectorAll<HTMLElement>('.okasa-menu [role="menuitemradio"]')).find((b) => b.textContent?.includes("Top to bottom"))!);
    });
    expect(handle.getState().direction).toBe("TB");
    open();
    act(() => {
      fireEvent.click(Array.from(el.querySelectorAll<HTMLElement>('.okasa-menu [role="menuitemradio"]')).find((b) => b.textContent === "dark")!);
    });
    expect(handle.getState().theme).toBe("dark");
  });

  it("every toolbar button has a name", async () => {
    const el = host();
    handle = mount(el, samplePayload());
    await waitFor(() => expect(nodes(el).length).toBeGreaterThan(0), { timeout: 5000 });
    for (const b of el.querySelectorAll(".okasa-actions button")) {
      expect((b.getAttribute("aria-label") ?? b.textContent ?? "").trim().length).toBeGreaterThan(0);
    }
  });
});

describe("legend", () => {
  it("lists roles, edge lines, group kinds and node types from the payload", async () => {
    const el = host();
    handle = mount(el, samplePayload());
    await waitFor(() => expect(nodes(el).length).toBeGreaterThan(0), { timeout: 5000 });
    key(el.querySelector(".okasa-root")!, "l");
    const legend = el.querySelector(".okasa-legend")!;
    const text = legend.textContent ?? "";
    for (const t of ["spatial", "time", "ensemble", "data, solid", "dependency", "afterok", "afternotok", "reference, dotted", "double", "stage", "one of", "Slurm array job", "Storage", "dashed chip"]) {
      expect(text.toLowerCase()).toContain(t.toLowerCase());
    }
    // A dimension chip in the legend traces.
    act(() => {
      fireEvent.click(legend.querySelector('.dn-chip[data-dim="region"]')!);
    });
    expect(handle.getState().tracks).toEqual(["dim:region"]);
  });
});

describe("inspector", () => {
  it("shows one block per edge for a merged edge", async () => {
    const p = samplePayload();
    p.edges![0].label = "first edge";
    p.edges![1].label = "second edge";
    p.edges![0].sections = [{ id: "overview", title: "Overview", rows: [{ key: "k1", value: "v1" }] }];
    p.edges![1].sections = [{ id: "overview", title: "Overview", rows: [{ key: "k2", value: "v2" }] }];
    const el = host();
    handle = mount(el, p); // `reduce` is collapsed, so impacts->mean and impacts->median merge
    await waitFor(() => expect(el.querySelector('.react-flow__node[data-id="reduce"]')).not.toBeNull(), { timeout: 5000 });
    handle.select("impacts->mean");
    await waitFor(() => expect(el.querySelectorAll(".dn-merged").length).toBe(2), { timeout: 5000 });
    const heads = Array.from(el.querySelectorAll(".dn-merged .dn-sub")).map((h) => h.textContent);
    expect(heads).toEqual(["first edge", "second edge"]);
    expect(el.querySelector(".okasa-inspector")!.textContent).toContain("v1");
    expect(el.querySelector(".okasa-inspector")!.textContent).toContain("v2");
  });

  it("renders unknown section ids by kind and announces a copy", async () => {
    const p = samplePayload();
    p.sections = [
      { id: "my-own-id", title: "Mine", kind: "rows", rows: [{ key: "a", value: "b", copyable: true }] },
      { id: "runs", title: "Runs", kind: "rows", rows: [{ key: "elapsed", value: "1h" }] },
      { id: "execution", title: "Execution", kind: "rows", rows: [{ key: "engine", value: "slurm" }] },
    ];
    const el = host();
    handle = mount(el, p);
    await waitFor(() => expect(el.querySelector(".okasa-inspector")).not.toBeNull());
    const insp = el.querySelector(".okasa-inspector")!;
    expect(insp.textContent).toContain("Mine");
    expect(insp.textContent).toContain("slurm");
    expect(insp.querySelector(".dn-kv")).not.toBeNull();
    Object.defineProperty(navigator, "clipboard", { configurable: true, value: { writeText: () => Promise.resolve() } });
    act(() => {
      fireEvent.click(insp.querySelector("button.dn-copy")!);
    });
    await waitFor(() => expect(el.querySelector('[aria-live="polite"]')!.textContent).toContain("Copied"));
  });
});

describe("height", () => {
  it("falls back to a default height when the container has none, and takes an option", () => {
    const el = host();
    Object.defineProperty(el, "clientHeight", { configurable: true, get: () => 0 });
    handle = mount(el, samplePayload());
    expect(el.classList.contains("okasa-host-auto")).toBe(true);
    handle.destroy();
    const el2 = host();
    handle = mount(el2, samplePayload(), { height: 420 });
    expect(el2.style.height).toBe("420px");
    expect(el2.classList.contains("okasa-host-auto")).toBe(false);
  });

  it("keeps a container that has its own height", () => {
    const el = host();
    Object.defineProperty(el, "clientHeight", { configurable: true, get: () => 800 });
    handle = mount(el, samplePayload());
    expect(el.classList.contains("okasa-host-auto")).toBe(false);
  });
});

describe("AnyWidget without echo", () => {
  it("does not write back a value equal to the incoming one, and reacts to change:payload", async () => {
    const values: Record<string, unknown> = { payload: samplePayload(), selected: null, view_state: {} };
    const writes: string[] = [];
    const handlers = new Map<string, () => void>();
    const model = {
      get: (k: string) => values[k],
      set: (k: string, v: unknown) => {
        writes.push(k);
        values[k] = v;
      },
      save_changes: () => {},
      on: (e: string, cb: () => void) => handlers.set(e, cb),
      off: (e: string) => handlers.delete(e),
    };
    const el = host();
    const cleanupFn = defaultExport.render({ model, el });
    await waitFor(() => expect(nodes(el).length).toBeGreaterThan(0), { timeout: 5000 });
    writes.length = 0;
    // Python sends the state it already holds. Nothing must come back.
    values.view_state = { ...(values.view_state as object), theme: "dark", face: "compact" };
    act(() => handlers.get("change:view_state")!());
    await waitFor(() => expect(el.querySelector(".okasa-root")!.getAttribute("data-theme")).toBe("dark"));
    expect(writes.filter((w) => w === "view_state")).toEqual([]);
    expect(writes).not.toContain("selected");
    // Python selects. The viewer does not write `selected` back.
    values.selected = "result";
    act(() => handlers.get("change:selected")!());
    await waitFor(() => expect(el.querySelector(".okasa-inspector")?.textContent).toContain("Regional result"));
    expect(writes).not.toContain("selected");
    // A new payload updates the figure.
    const next = samplePayload();
    next.nodes![0].label = "Renamed node";
    values.payload = next;
    act(() => handlers.get("change:payload")!());
    await waitFor(() => expect(el.textContent).toContain("Renamed node"), { timeout: 5000 });
    // The viewer clears the selection. That goes out once.
    key(el.querySelector(".okasa-root")!, "Escape");
    await waitFor(() => expect(values.selected).toBeNull());
    expect(writes.filter((w) => w === "selected").length).toBe(1);
    // The widget view_state is the 0.3 state: it uses `face` (0.2 said `face_style`) and has no interface state.
    const vs = values.view_state as Record<string, unknown>;
    expect(vs.face).toBe("compact");
    expect(vs.version).toBe("0.3");
    expect("face_style" in vs).toBe(false);
    expect("ui" in vs).toBe(false);
    cleanupFn();
    expect(handlers.size).toBe(0);
    expect(el.childNodes.length).toBe(0);
  });

  it("fills a notebook cell with the default height", () => {
    const values: Record<string, unknown> = { payload: samplePayload(), selected: null, view_state: {} };
    const model = { get: (k: string) => values[k], set() {}, on() {}, off() {} };
    const el = host();
    Object.defineProperty(el, "clientHeight", { configurable: true, get: () => 0 });
    const off = defaultExport.render({ model, el });
    expect(el.classList.contains("okasa-host-auto")).toBe(true);
    off();
  });
});

describe("toolbar and panels by width", () => {
  const setWidth = (w: number) => ((globalThis as unknown as { __rootWidth?: number }).__rootWidth = w);
  afterEach(() => setWidth(1400));

  it("has search, Fit, one collapse toggle, View, Legend, Inspector, Export and help", async () => {
    setWidth(1400);
    const el = host();
    handle = mount(el, samplePayload());
    await waitFor(() => expect(nodes(el).length).toBeGreaterThan(0), { timeout: 5000 });
    const names = Array.from(el.querySelectorAll(".okasa-actions > button, .okasa-actions .okasa-menubtn")).map((b) => (b.textContent ?? "").replace(/\s*\u25BE/, "").trim());
    // Canvas part C (critic C6): Canvas and Collapse all moved into View.
    expect(names).toEqual(["Fit", "Arrange", "Tracks", "View", "Legend", "Inspector", "Export", "?"]);
    expect(el.querySelector('input[role="combobox"]')).not.toBeNull();
    // The mode appears once: in the header. The document inspector does not repeat it.
    expect(el.querySelectorAll(".okasa-chip-mode").length).toBeGreaterThan(0);
    expect(el.querySelector(".okasa-inspector .dn-tags")).toBeNull();
  });

  it("exports from one Export menu", async () => {
    const el = host();
    handle = mount(el, samplePayload());
    await waitFor(() => expect(nodes(el).length).toBeGreaterThan(0), { timeout: 5000 });
    await waitFor(() => expect(el.querySelector(".okasa-menubtn:not(:disabled)")).not.toBeNull());
    const btn = Array.from(el.querySelectorAll<HTMLButtonElement>(".okasa-menubtn")).find((b) => /^Export/.test(b.textContent ?? ""))!;
    act(() => {
      fireEvent.click(btn);
    });
    const items = Array.from(el.querySelectorAll('.okasa-menu [role="menuitem"]')).map((b) => b.textContent);
    expect(items.join("|")).toContain("SVG");
    expect(items.join("|")).toContain("PNG");
    key(el.querySelector(".okasa-menu")!, "Escape");
    expect(el.querySelector(".okasa-menu")).toBeNull();
  });

  it("shows the document badges in the header, before the mode badges", async () => {
    const p = samplePayload();
    p.badges = [{ text: "synthetic run records", tone: "warn", title: "examples/x/runs.py" }];
    const el = host();
    handle = mount(el, p);
    await waitFor(() => expect(nodes(el).length).toBeGreaterThan(0), { timeout: 5000 });
    const titles = el.querySelector(".okasa-titles")!;
    const kids = Array.from(titles.children).map((c) => c.className.split(" ")[0]);
    expect(titles.textContent).toContain("synthetic run records");
    expect(kids.indexOf("dn-badge")).toBeGreaterThan(-1);
    expect(kids.indexOf("dn-badge")).toBeLessThan(kids.indexOf("okasa-chip-mode"));
    const badge = titles.querySelector(".dn-badge")!;
    expect(badge.getAttribute("title")).toBe("examples/x/runs.py");
    // A tone has a word for screen readers and a mark, not only a colour.
    expect(badge.querySelector(".dn-visually-hidden")?.textContent).toBe("warning: ");
    expect(badge.className).toContain("dn-tone-warn");
  });

  it("opens the inspector as a drawer in a narrow container, closed at first, open after a selection", async () => {
    setWidth(600);
    const el = host();
    handle = mount(el, samplePayload());
    await waitFor(() => expect(nodes(el).length).toBeGreaterThan(0), { timeout: 5000 });
    expect(el.querySelector(".okasa-root")!.classList.contains("okasa-narrow")).toBe(true);
    await waitFor(() => expect(el.querySelector(".okasa-inspector")).toBeNull());
    handle.select("impacts");
    await waitFor(() => expect(el.querySelector(".okasa-inspector")?.textContent).toContain("Impacts"));
  });

  it("keeps a saved interface state in a narrow container", async () => {
    setWidth(600);
    location.hash = "#okasa=" + btoa(JSON.stringify({ ui: { l: 0, i: 1 } })).replace(/\+/g, "-").replace(/\//g, "_").replace(/=+$/, "");
    const el = host();
    handle = mount(el, samplePayload(), { urlHash: true });
    await waitFor(() => expect(nodes(el).length).toBeGreaterThan(0), { timeout: 5000 });
    expect(el.querySelector(".okasa-inspector")).not.toBeNull();
    history.replaceState(null, "", location.pathname);
  });

  it("docks the legend in a column before the canvas", async () => {
    const el = host();
    handle = mount(el, samplePayload());
    await waitFor(() => expect(nodes(el).length).toBeGreaterThan(0), { timeout: 5000 });
    key(el.querySelector(".okasa-root")!, "l");
    const main = el.querySelector(".okasa-main")!;
    const kids = Array.from(main.children).map((c) => c.className.split(" ")[0]);
    expect(kids.indexOf("okasa-legend")).toBeGreaterThanOrEqual(0);
    expect(kids.indexOf("okasa-legend")).toBeLessThan(kids.indexOf("okasa-canvascol"));
    expect(el.querySelector(".okasa-canvas .okasa-legend")).toBeNull();
  });

  it("puts the zoom controls and the map button below the canvas, and the hint in the header", async () => {
    const el = host();
    handle = mount(el, samplePayload());
    await waitFor(() => expect(nodes(el).length).toBeGreaterThan(0), { timeout: 5000 });
    const col = el.querySelector(".okasa-canvascol")!;
    expect(col.querySelector(".okasa-canvas .react-flow__controls")).toBeNull();
    expect(col.querySelector(".okasa-statusbar button[aria-label='Zoom in']")).not.toBeNull();
    expect(col.querySelector(".okasa-canvas .okasa-hint")).toBeNull();
    // The map starts closed. A button opens it.
    expect(el.querySelector(".react-flow__minimap")).toBeNull();
    act(() => {
      fireEvent.click(col.querySelector(".okasa-statusbar button[aria-label='Show the overview map']")!);
    });
    expect(el.querySelector(".react-flow__minimap")).not.toBeNull();
  });
});
