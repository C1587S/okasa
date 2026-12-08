import { afterEach, beforeAll, describe, expect, it } from "vitest";
import { act, cleanup, fireEvent, waitFor } from "@testing-library/react";
import { mount, type ViewerHandle } from "../src/index";
import { figureFitZoom, nodeIdAt, figureText } from "../src/FigureView";
import { sanitizeSvg } from "../src/sanitize";
import { installDomMocks, samplePayload } from "./helpers";
import type { ViewPayload } from "../src/payload";

beforeAll(installDomMocks);
let handle: ViewerHandle | null = null;
afterEach(() => {
  handle?.destroy();
  handle = null;
  cleanup();
  document.body.innerHTML = "";
  history.replaceState(null, "", location.pathname);
});

const FIG = (extra = "") =>
  `<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 400 200" width="400" height="200"><rect width="400" height="200" fill="#F7F5F0"/>` +
  `<g data-node="impacts" data-role="data"><rect x="10" y="10" width="100" height="50" fill="#fff" stroke="#000"/><text x="20" y="40">Impacts</text></g>` +
  `<g data-node="mean"><rect x="150" y="10" width="100" height="50" fill="#fff" stroke="#000"/><text x="160" y="40">Mean</text></g>${extra}</svg>`;

function withFigure(extra = ""): ViewPayload {
  const p = samplePayload();
  p.assets = { ...p.assets, f1: FIG(extra), f2: FIG(extra) };
  p.figure = { name: "hpc-plan", assets: { paper: "f1", dark: "f2" }, width: 400, height: 200 };
  p.figure_layout = "hpc-plan";
  return p;
}
const host = () => {
  const el = document.createElement("div");
  document.body.appendChild(el);
  return el;
};
const figHash = (ui: object) => "#okasa=" + btoa(JSON.stringify({ ui })).replace(/\+/g, "-").replace(/\//g, "_").replace(/=+$/, "");

describe("sanitizer and data attributes", () => {
  const wrap = (inner: string) => `<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 10 10">${inner}</svg>`;
  it("keeps data-node and data-role with plain text values", () => {
    const out = new XMLSerializer().serializeToString(sanitizeSvg(wrap('<g data-node="variant/impacts_1" data-role="spatial"><rect width="1" height="1"/></g>'))!);
    expect(out).toContain('data-node="variant/impacts_1"');
    expect(out).toContain('data-role="spatial"');
  });
  it("drops a data attribute that holds markup, a script URL or something too long", () => {
    const out = new XMLSerializer().serializeToString(
      sanitizeSvg(wrap(`<g data-a="&lt;img src=x onerror=alert(1)&gt;" data-b="javascript:alert(1)" data-c="${"x".repeat(300)}" data-d="url(https://evil.example)" data-ok="fine"><rect width="1" height="1"/></g>`))!,
    );
    expect(out).not.toContain("data-a");
    expect(out).not.toContain("data-b");
    expect(out).not.toContain("data-c");
    expect(out).not.toContain("data-d");
    expect(out).toContain('data-ok="fine"');
  });
  it("still drops handlers and non data attributes", () => {
    const out = new XMLSerializer().serializeToString(sanitizeSvg(wrap('<g onclick="x()" dataset="a" data-="b" data-node="n"><rect width="1" height="1"/></g>'))!);
    expect(out).not.toContain("onclick");
    expect(out).not.toContain("dataset");
    expect(out).not.toContain('data-="b"');
    expect(out).toContain('data-node="n"');
  });
});

describe("figure helpers", () => {
  it("fits to the canvas and never above 100 percent", () => {
    expect(figureFitZoom({ width: 2000, height: 1000 }, { w: 1048, h: 700 }, "width")).toBeCloseTo(1000 / 2000, 5);
    expect(figureFitZoom({ width: 100, height: 100 }, { w: 2000, h: 2000 })).toBe(1);
    expect(figureFitZoom({ width: 2000, height: 4000 }, { w: 1048, h: 700 }, "all")).toBeLessThan(figureFitZoom({ width: 2000, height: 4000 }, { w: 1048, h: 700 }, "width"));
  });
  it("finds the data-node group around an element", () => {
    document.body.innerHTML = '<div id="root"><g data-node="a"><span id="x"></span></g><i id="y"></i></div>';
    const root = document.getElementById("root")!;
    expect(nodeIdAt(document.getElementById("x"), root)).toBe("a");
    expect(nodeIdAt(document.getElementById("y"), root)).toBeNull();
  });
  it("reads the figure of the active theme", () => {
    const p = withFigure();
    expect(figureText(p, "paper")).toContain("Impacts");
    expect(figureText({ ...p, figure: null }, "paper")).toBeUndefined();
  });
});

describe("figure view", () => {
  it("offers the switch only when the payload has a figure", async () => {
    const el = host();
    handle = mount(el, { ...samplePayload(), figure: null });
    await waitFor(() => expect(el.querySelectorAll(".react-flow__node").length).toBeGreaterThan(0), { timeout: 5000 });
    expect(el.querySelector(".okasa-viewswitch")).toBeNull();
  });

  it("shows Graph by default, with the switch and the layout name, and its help in a tooltip (canvas part C)", async () => {
    const el = host();
    handle = mount(el, withFigure());
    await waitFor(() => expect(el.querySelectorAll(".react-flow__node").length).toBeGreaterThan(0), { timeout: 5000 });
    const sw = el.querySelector(".okasa-viewswitch")!;
    const buttons = Array.from(sw.querySelectorAll("button"));
    expect(buttons.map((b) => b.textContent)).toEqual(["Graph", "Figure · hpc-plan"]);
    expect(buttons[0].getAttribute("aria-pressed")).toBe("true");
    expect(sw.getAttribute("title")).toBe("Graph: interactive, laid out in the browser. Figure: the static figure of this layout, as in a paper.");
    expect(sw.querySelector(".okasa-viewhelp")).toBeNull();
    expect(el.querySelector(".okasa-figure")).toBeNull();
  });

  it("shows the sanitized figure with pan and zoom controls, and keeps the inspector", async () => {
    const el = host();
    handle = mount(el, withFigure());
    await waitFor(() => expect(el.querySelectorAll(".react-flow__node").length).toBeGreaterThan(0), { timeout: 5000 });
    act(() => {
      fireEvent.click(el.querySelectorAll(".okasa-viewswitch button")[1]);
    });
    const fig = el.querySelector(".okasa-figure")!;
    expect(fig.querySelector("svg")).not.toBeNull();
    expect(fig.textContent).toContain("Impacts");
    expect(fig.querySelector("script")).toBeNull();
    const bar = el.querySelector(".okasa-figure + .okasa-statusbar")!;
    for (const n of ["Zoom out", "Zoom in", "Fit the figure"]) expect(bar.querySelector(`[aria-label="${n}"]`)).not.toBeNull();
    expect(bar.querySelector(".okasa-zoom")!.textContent).toMatch(/^\d+%$/);
    // The first view fits the width and is never above 100 percent. A 400 px figure fits at 100 percent.
    expect(bar.querySelector(".okasa-zoom")!.textContent).toBe("100%");
    expect(el.querySelector(".okasa-inspector")?.textContent).toContain(samplePayload().title);
    // Zoom in changes the percent.
    act(() => {
      fireEvent.click(bar.querySelector('[aria-label="Zoom in"]')!);
    });
    expect(bar.querySelector(".okasa-zoom")!.textContent).toBe("125%");
  });

  it("disables search, collapse, detail and direction in the figure view, with the reason", async () => {
    const el = host();
    handle = mount(el, withFigure());
    await waitFor(() => expect(el.querySelectorAll(".react-flow__node").length).toBeGreaterThan(0), { timeout: 5000 });
    act(() => {
      fireEvent.click(el.querySelectorAll(".okasa-viewswitch button")[1]);
    });
    const search = el.querySelector<HTMLInputElement>('input[role="combobox"]')!;
    expect(search.disabled).toBe(true);
    expect(search.title).toBe("Only in the graph view");
    act(() => {
      fireEvent.click(Array.from(el.querySelectorAll<HTMLButtonElement>(".okasa-menubtn")).find((b) => /^View/.test(b.textContent ?? ""))!);
    });
    // Canvas part C (critic C6): the collapse toggle is in the View menu. It is disabled with the reason.
    const collapse = Array.from(el.querySelectorAll<HTMLButtonElement>(".okasa-menu button")).find((b) => /all$/.test((b.textContent ?? "").trim()))!;
    expect(collapse.disabled).toBe(true);
    expect(collapse.title).toBe("Only in the graph view");
    const items = Array.from(el.querySelectorAll<HTMLButtonElement>(".okasa-menu [role='menuitemradio']"));
    for (const it of items) {
      // The theme and canvas mode serve the figure too.
      const both = /(^|\u2713)(paper|dark)$/.test(it.textContent ?? "") || /Canvas mode/.test(it.textContent ?? "");
      expect(it.disabled, it.textContent ?? "").toBe(!both);
      if (!both) expect(it.title).toBe("Only in the graph view");
    }
  });

  it("selects a node by a click on its data-node group, and outlines it with an overlay", async () => {
    const el = host();
    handle = mount(el, withFigure());
    await waitFor(() => expect(el.querySelectorAll(".react-flow__node").length).toBeGreaterThan(0), { timeout: 5000 });
    act(() => {
      fireEvent.click(el.querySelectorAll(".okasa-viewswitch button")[1]);
    });
    const text = Array.from(el.querySelectorAll(".okasa-figure text")).find((t) => t.textContent === "Mean")!;
    act(() => {
      fireEvent.click(text);
    });
    expect(handle.getState().selected).toBe("mean");
    await waitFor(() => expect(el.querySelector(".okasa-fig-sel")).not.toBeNull());
    await waitFor(() => expect(el.querySelector(".okasa-inspector")?.textContent).toContain("Mean over draws"));
    // The figure is not restyled: no style or class was added to its elements.
    expect(el.querySelector('.okasa-figure [data-node="mean"]')!.getAttribute("class")).toBeNull();
    // A click on the background clears the selection.
    act(() => {
      fireEvent.click(el.querySelector(".okasa-figure")!);
    });
    expect(handle.getState().selected).toBeNull();
  });

  it("ignores a data-node that is not a node of the payload", async () => {
    const el = host();
    handle = mount(el, withFigure('<g data-node="ghost"><rect x="300" y="10" width="10" height="10"/><text>Ghost</text></g>'));
    await waitFor(() => expect(el.querySelectorAll(".react-flow__node").length).toBeGreaterThan(0), { timeout: 5000 });
    act(() => {
      fireEvent.click(el.querySelectorAll(".okasa-viewswitch button")[1]);
    });
    act(() => {
      fireEvent.click(Array.from(el.querySelectorAll(".okasa-figure text")).find((t) => t.textContent === "Ghost")!);
    });
    expect(el.querySelector(".okasa-fig-sel")).toBeNull();
  });

  it("switches with the g key, writes the view in the hash beside ui, and not in the view state", async () => {
    const el = host();
    handle = mount(el, withFigure(), { urlHash: true });
    await waitFor(() => expect(el.querySelectorAll(".react-flow__node").length).toBeGreaterThan(0), { timeout: 5000 });
    const root = el.querySelector(".okasa-root")!;
    act(() => {
      fireEvent.keyDown(root, { key: "g" });
    });
    expect(el.querySelector(".okasa-figure")).not.toBeNull();
    expect("ui" in handle.getState()).toBe(false);
    expect("view" in handle.getState()).toBe(false);
    await waitFor(() => expect(location.hash.startsWith("#okasa=")).toBe(true), { timeout: 2000 });
    const json = JSON.parse(atob(location.hash.slice(7).replace(/-/g, "+").replace(/_/g, "/")));
    expect(json.ui.v).toBe("f");
    expect(json.view).toBeUndefined();
    act(() => {
      fireEvent.keyDown(root, { key: "g" });
    });
    expect(el.querySelector(".okasa-figure")).toBeNull();
    // The help list names the key.
    act(() => {
      fireEvent.keyDown(root, { key: "?", shiftKey: true });
    });
    expect(el.querySelector(".okasa-help")!.textContent).toContain("static figure");
  });

  it("restores the figure view from the hash", async () => {
    location.hash = figHash({ l: 0, i: 1, v: "f" });
    const el = host();
    handle = mount(el, withFigure(), { urlHash: true });
    await waitFor(() => expect(el.querySelector(".okasa-figure")).not.toBeNull(), { timeout: 5000 });
    expect(el.querySelector(".okasa-viewswitch button[aria-pressed='true']")!.textContent).toContain("Figure");
  });

  it("exports the figure itself and a PNG of it from the Export menu", async () => {
    const el = host();
    handle = mount(el, withFigure());
    await waitFor(() => expect(el.querySelectorAll(".react-flow__node").length).toBeGreaterThan(0), { timeout: 5000 });
    act(() => {
      fireEvent.click(el.querySelectorAll(".okasa-viewswitch button")[1]);
    });
    act(() => {
      fireEvent.click(Array.from(el.querySelectorAll<HTMLButtonElement>(".okasa-menubtn")).find((b) => /^Export/.test(b.textContent ?? ""))!);
    });
    expect(Array.from(el.querySelectorAll(".okasa-menu [role='menuitem']")).map((b) => b.textContent!.replace(/\s+/g, ""))).toEqual(["FigureSVG", "FigurePNG"]);
    // The SVG item downloads the figure text.
    const blobs: Blob[] = [];
    const orig = URL.createObjectURL;
    URL.createObjectURL = (b: Blob | MediaSource) => {
      blobs.push(b as Blob);
      return "blob:x";
    };
    try {
      act(() => {
        fireEvent.click(Array.from(el.querySelectorAll<HTMLButtonElement>(".okasa-menu [role='menuitem']")).find((b) => /SVG/.test(b.textContent ?? ""))!);
      });
      await waitFor(() => expect(blobs.length).toBe(1));
      const text = await new Promise<string>((ok) => {
        const fr = new FileReader();
        fr.onload = () => ok(String(fr.result));
        fr.readAsText(blobs[0]);
      });
      expect(text).toContain('data-node="impacts"');
    } finally {
      URL.createObjectURL = orig;
    }
  });
});

describe("figure view in the sample fixture", () => {
  it("mounts the sample fixture, with its tiny figure, in the figure view", async () => {
    location.hash = figHash({ v: "f" });
    const el = host();
    handle = mount(el, samplePayload(), { urlHash: true });
    await waitFor(() => expect(el.querySelector(".okasa-figure svg")).not.toBeNull(), { timeout: 5000 });
    expect(el.querySelector(".okasa-figure")!.textContent).toContain("static figure, light");
    expect(el.querySelector(".okasa-viewswitch")!.textContent).toContain("Figure · lanes");
  });
});
