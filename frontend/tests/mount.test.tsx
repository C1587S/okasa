import { afterEach, beforeAll, describe, expect, it, vi } from "vitest";
import { act, cleanup, fireEvent, waitFor } from "@testing-library/react";
import defaultExport, { PAYLOAD_VERSION, VERSION, mount, type ViewerHandle } from "../src/index";
import { samplePayload } from "./helpers";

beforeAll(() => {
  // jsdom has no layout engine. These are the pieces React Flow needs.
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
      return this.classList?.contains("okasa-root") ? 1400 : 180;
    },
  });
  Object.defineProperty(HTMLElement.prototype, "offsetHeight", { configurable: true, get: () => 70 });
});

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

describe("public API", () => {
  it("exports the version names and an AnyWidget entry", () => {
    expect(PAYLOAD_VERSION).toBe("0.3");
    expect(typeof VERSION).toBe("string");
    expect(typeof defaultExport.render).toBe("function");
  });
});

describe("mount", () => {
  it("shows a clear message for another payload version", () => {
    const el = host();
    const p = samplePayload();
    p.payload_version = "0.9";
    handle = mount(el, p);
    expect(el.textContent).toContain("0.3");
    expect(el.textContent).toContain("0.9");
    expect(el.querySelector(".react-flow")).toBeNull();
    expect(el.querySelector('[role="alert"]')).not.toBeNull();
  });

  it("renders the sample fixture and shows the node labels", async () => {
    const el = host();
    const selected: (string | null)[] = [];
    handle = mount(el, samplePayload(), { onSelect: (id) => selected.push(id) });
    await waitFor(() => expect(el.querySelectorAll(".react-flow__node").length).toBeGreaterThanOrEqual(5), { timeout: 5000 });
    const text = el.querySelector(".react-flow__nodes")!.textContent ?? "";
    for (const label of ["Impacts", "Reduction", "Regional result", "Run the surge model", "Scratch"]) {
      expect(text).toContain(label);
    }
    // The hostile attribute row is shown as text, never as markup.
    handle.select("impacts");
    await waitFor(() => expect(el.querySelector(".okasa-inspector")?.textContent).toContain("<script>alert(1)</script>"));
    expect(document.querySelector("script[src]")).toBeNull();
    expect(el.querySelector(".okasa-inspector script")).toBeNull();
    expect(selected).toEqual(["impacts"]);
  });

  it("expands and collapses a group and keeps the state", async () => {
    const el = host();
    const changes: unknown[] = [];
    handle = mount(el, samplePayload(), { onStateChange: (s) => changes.push(s) });
    await waitFor(() => expect(el.querySelector('.react-flow__node[data-id="reduce"]')).not.toBeNull(), { timeout: 5000 });
    expect(el.querySelector('.react-flow__node[data-id="mean"]')).toBeNull();
    const caret = el.querySelector('.react-flow__node[data-id="reduce"] button[aria-expanded]')!;
    expect(caret.getAttribute("aria-label")).toContain("Expand");
    act(() => {
      fireEvent.click(caret);
    });
    await waitFor(() => expect(el.querySelector('.react-flow__node[data-id="mean"]')).not.toBeNull(), { timeout: 5000 });
    expect(handle.getState().collapsed).toEqual([]);
    expect(changes.length).toBeGreaterThan(0);
    handle.setState({ collapsed: ["reduce"] });
    await waitFor(() => expect(el.querySelector('.react-flow__node[data-id="mean"]')).toBeNull(), { timeout: 5000 });
  });

  it("shows the summary of a collapsed group and toggles it with Enter", async () => {
    const el = host();
    handle = mount(el, samplePayload());
    await waitFor(() => expect(el.querySelector('.react-flow__node[data-id="reduce"]')).not.toBeNull(), { timeout: 5000 });
    const node = el.querySelector<HTMLElement>('.react-flow__node[data-id="reduce"]')!;
    expect(node.textContent).toContain("Reduction");
    expect(node.textContent).toContain("one of");
    expect(node.textContent).toContain("2 nodes");
    expect(node.querySelectorAll(".dn-chip").length).toBeGreaterThanOrEqual(2);
    act(() => {
      fireEvent.keyDown(node, { key: "Enter" });
    });
    await waitFor(() => expect(el.querySelector('.react-flow__node[data-id="mean"]')).not.toBeNull(), { timeout: 5000 });
    expect(el.querySelector('.react-flow__node[data-id="reduce"] .dn-frame')).not.toBeNull();
    const frame = el.querySelector<HTMLElement>('.react-flow__node[data-id="reduce"]')!;
    act(() => {
      fireEvent.keyDown(frame, { key: "Enter" });
    });
    await waitFor(() => expect(el.querySelector('.react-flow__node[data-id="mean"]')).toBeNull(), { timeout: 5000 });
  });

  it("writes and restores the state in the URL hash", async () => {
    vi.useFakeTimers({ toFake: ["setTimeout", "clearTimeout"] });
    const el = host();
    handle = mount(el, samplePayload(), { urlHash: true });
    handle.setState({ theme: "dark" });
    vi.advanceTimersByTime(400);
    vi.useRealTimers();
    expect(location.hash.startsWith("#okasa=")).toBe(true);
    const el2 = host();
    const h2 = mount(el2, samplePayload(), { urlHash: true });
    expect(h2.getState().theme).toBe("dark");
    h2.destroy();
    history.replaceState(null, "", location.pathname);
  });

  it("destroy removes everything", () => {
    const el = host();
    handle = mount(el, samplePayload());
    handle.destroy();
    expect(el.childNodes.length).toBe(0);
    handle = null;
  });
});

describe("AnyWidget render", () => {
  it("syncs selected and view_state both ways and cleans up", async () => {
    const values: Record<string, unknown> = { payload: samplePayload(), selected: null, view_state: {} };
    const handlers = new Map<string, () => void>();
    const model = {
      get: (k: string) => values[k],
      set: (k: string, v: unknown) => {
        values[k] = v;
      },
      save_changes: () => {},
      on: (e: string, cb: () => void) => handlers.set(e, cb),
      off: (e: string) => handlers.delete(e),
    };
    const el = host();
    const cleanupFn = defaultExport.render({ model, el });
    await waitFor(() => expect(el.querySelectorAll(".react-flow__node").length).toBeGreaterThan(0), { timeout: 5000 });
    // Python sets selected.
    values.selected = "result";
    act(() => handlers.get("change:selected")!());
    await waitFor(() => expect(el.querySelector(".okasa-inspector")?.textContent).toContain("Regional result"));
    // The viewer sets selected.
    act(() => {
      fireEvent.keyDown(el.querySelector(".okasa-root")!, { key: "Escape" });
    });
    await waitFor(() => expect(values.selected).toBeNull());
    expect((values.view_state as { theme?: string }).theme).toBe("paper");
    expect(handlers.size).toBe(3);
    cleanupFn();
    expect(handlers.size).toBe(0);
  });
});
