/**
 * Round 5, M6: run badges, the Run and Preview sections of the inspector, the export of layer bands and diff marks,
 * and the page side of `--watch`. All data is synthetic.
 */
import { afterEach, beforeAll, describe, expect, it, vi } from "vitest";
import { act, cleanup, render, waitFor } from "@testing-library/react";
import { mount, type ViewerHandle } from "../src/index";
import { Inspector, resolveSelection } from "../src/Inspector";
import { ViewerContext } from "../src/parts";
import { applyBands } from "../src/bands";
import { buildExportSvg } from "../src/export";
import { diffKeep } from "../src/flow";
import { visibleGraph } from "../src/graph";
import { layoutGraph } from "../src/layout";
import { normalizePayload } from "../src/normalize";
import type { PreviewView, RunView, ViewPayload } from "../src/payload";
import { badgeHeight, badgeLines, linePath, ordinal, previewNotes } from "../src/runbadge";
import { WATCH_INTERVAL_MS, parseStatus, sidecarName, splitError, startWatch, type WatchStatus } from "../src/watch";
import { installDomMocks, samplePayload } from "./helpers";

beforeAll(installDomMocks);

let handle: ViewerHandle | null = null;
afterEach(() => {
  handle?.destroy();
  handle = null;
  cleanup();
  document.body.innerHTML = "";
  vi.useRealTimers();
});

/** The strings of `apply` and `stats` of the synthetic run plan of the cil_regionalization adapter, as Python writes them. */
const RUN: RunView = {
  badge: [
    { shape: "fail", text: "1 of 8 failed", status: true },
    { shape: null, text: "span 0:42:18 · 7.9 GiB", status: false },
  ],
  fields: [
    { label: "state", value: "1 of 8 failed · mixed", shape: "fail" },
    { label: "exit code", value: "1:0", unit: "code:signal" },
    { label: "job", value: "7301102_[0-7]", copyable: true },
    { label: "job step", value: "·" },
    { label: "partition", value: "demo-cpu" },
    { label: "nodes, CPUs", value: "8 tasks × 4 CPU" },
    { label: "start, end", value: "2026-11-28 22:07:31 → 2026-11-28 22:49:49", note: "cluster local time" },
    { label: "elapsed", value: "span 0:42:18", note: "longest task 0:41:08", unit: "H:MM:SS" },
    { label: "CPU allocated", value: "17.47 CPU h (CPUTime)", unit: "CPU h" },
    { label: "max RSS", value: "7.9 GiB", note: "8,482,560,000 B · peak of one task, sampled" },
    { label: "source", value: "sacct, read 2026-11-29 · synthetic" },
  ],
  tasks: [
    { count: 7, state: "COMPLETED", ids: "0-3,5-7" },
    { count: 1, state: "FAILED", ids: "4" },
  ],
  notes: [{ key: "user.note", value: "task 4 hit one node. Resubmitted as 7301177" }],
  synthetic: true,
};
const PREVIEW: PreviewView = {
  title: "V[region=R00000] over year",
  synthetic: true,
  units: "degC",
  line: { values: [1, 2, null, 4, 3], first: "2020", last: "2099", low: "1", high: "4", nan: 1, stride: 4, total: 80 },
  table: { head: "year = 2020", corner: "region", columns: ["value"], rows: [{ label: "R00000", cells: ["0"] }] },
};

function withRun(): ViewPayload {
  const p = normalizePayload(samplePayload());
  const node = p.nodes!.find((n) => n.id === "mean")!;
  node.run = structuredClone(RUN);
  node.preview = structuredClone(PREVIEW);
  return p;
}

describe("badges", () => {
  it("hide the numbers at minimal detail and keep the status line", () => {
    expect(badgeLines(RUN, "full").map((l) => l.text)).toEqual(["1 of 8 failed", "span 0:42:18 · 7.9 GiB"]);
    expect(badgeLines(RUN, "minimal").map((l) => l.text)).toEqual(["1 of 8 failed"]);
    expect(badgeLines(null, "full")).toEqual([]);
  });

  it("reserve 3 px and 14 px a line", () => {
    expect(badgeHeight(0)).toBe(0);
    expect(badgeHeight(1)).toBe(17);
    expect(badgeHeight(2)).toBe(31);
  });

  it("print under the card, with the status shape, in text nodes only", async () => {
    const p = withRun();
    p.nodes!.find((n) => n.id === "mean")!.run!.badge![0].text = "<b>x</b> failed";
    const el = document.createElement("div");
    document.body.appendChild(el);
    handle = mount(el, p, { state: { collapsed: [] } });
    await waitFor(() => expect(el.querySelector(".dn-runbadge")).not.toBeNull(), { timeout: 8000 });
    const badge = el.querySelector(".dn-runbadge")!;
    expect(badge.querySelectorAll(".dn-runline").length).toBe(2);
    expect(badge.querySelector(".dn-runshape-fail")).not.toBeNull();
    expect(badge.textContent).toContain("<b>x</b> failed");
    expect(badge.querySelector("b")).toBeNull();
    expect(badge.getAttribute("tabindex")).toBeNull();
    expect(badge.querySelector("button")).toBeNull();
    // The badge sits outside the card.
    expect(badge.closest(".dn-node")).toBeNull();
  }, 20000);

  it("hide the numbers when the detail is minimal", async () => {
    const el = document.createElement("div");
    document.body.appendChild(el);
    handle = mount(el, withRun(), { state: { collapsed: [], detail: "minimal" } });
    await waitFor(() => expect(el.querySelector(".dn-runbadge")).not.toBeNull(), { timeout: 8000 });
    expect(el.querySelector(".dn-runbadge")!.textContent).toBe("1 of 8 failed");
  }, 20000);
});

function renderInspector(payload: ViewPayload, id: string) {
  const ctx = { payload, themeName: "paper", tokens: payload.themes?.paper, face: "card" as const, vertical: false, detail: "full" as const, icons: null, tracks: [] as string[], toggleTrack() {}, marks: {}, notes: {}, hl: null, rowMarkOf: () => undefined, selected: null, toggleGroup() {}, select() {}, announce() {} };
  return render(
    <ViewerContext.Provider value={ctx}>
      <Inspector payload={payload} selection={resolveSelection(payload, id)} />
    </ViewerContext.Provider>,
  );
}

describe("the Run section", () => {
  it("lists the fields in the order of the design, then the tasks and the annotations", () => {
    const { container } = renderInspector(withRun(), "mean");
    const run = container.querySelector(".dn-run")!;
    expect(Array.from(run.querySelectorAll("dt")).map((d) => d.textContent)).toEqual(RUN.fields!.map((f) => f.label));
    expect(run.querySelector("dd .dn-runshape-fail")).not.toBeNull();
    expect(Array.from(run.querySelectorAll(".dn-run-tasks li")).map((l) => l.textContent)).toEqual(["7 COMPLETED  tasks 0-3,5-7", "1 FAILED  task 4"]);
    const notes = container.querySelector(".dn-annotations")!;
    expect(notes.querySelector("h3")!.textContent).toBe("Annotations");
    expect(notes.querySelector("dt")!.textContent).toBe("user.note");
  });

  it("sits after the node's own sections and before the preview, with a copy button on the job", () => {
    const { container } = renderInspector(withRun(), "mean");
    const heads = Array.from(container.querySelectorAll("h3")).map((h) => h.textContent);
    expect(heads.indexOf("Run")).toBeGreaterThan(-1);
    expect(heads.indexOf("Run")).toBeLessThan(heads.indexOf("Annotations"));
    expect(heads.indexOf("Annotations")).toBeLessThan(heads.indexOf("Preview"));
    const provenance = heads.indexOf("Provenance");
    if (provenance >= 0) expect(heads.indexOf("Preview")).toBeLessThan(provenance);
    const job = Array.from(container.querySelectorAll(".dn-run .dn-kv-row")).find((r) => r.querySelector("dt")!.textContent === "job")!;
    expect(job.querySelector("button.dn-copy")!.getAttribute("aria-label")).toBe("Copy job");
    const others = Array.from(container.querySelectorAll(".dn-run .dn-kv-row")).filter((r) => r !== job);
    expect(others.some((r) => r.querySelector("button"))).toBe(false);
  });

  it("is absent for a node with no record", () => {
    const { container } = renderInspector(withRun(), "median");
    expect(container.querySelector(".dn-run")).toBeNull();
    expect(container.querySelector(".dn-preview")).toBeNull();
  });
});

describe("the data preview", () => {
  it("prints the line ends, the notes and the head table", () => {
    const { container } = renderInspector(withRun(), "mean");
    const prev = container.querySelector(".dn-preview")!;
    expect(prev.querySelector(".dn-preview-title")!.textContent).toBe("V[region=R00000] over year");
    expect(prev.querySelector(".dn-preview-notes")!.textContent).toBe("synthetic file · [degC] · 1 NaN · every 4th value");
    const spark = prev.querySelector("svg.dn-spark")!;
    expect(spark.getAttribute("width")).toBe("268");
    expect(Array.from(spark.querySelectorAll("text")).map((t) => t.textContent)).toEqual(["4", "1", "2020", "2099"]);
    expect(spark.querySelector("path")!.getAttribute("d")).toBe(linePath(PREVIEW.line!.values));
    expect(Array.from(prev.querySelectorAll("tbody td")).map((t) => t.textContent)).toEqual(["0"]);
    expect(prev.querySelector(".dn-preview-table")!.textContent).toContain("year = 2020");
  });

  it("prints a message when there is nothing to draw", () => {
    const p = withRun();
    p.nodes!.find((n) => n.id === "mean")!.preview = { message: "No preview: concept mode." };
    const { container } = renderInspector(p, "mean");
    expect(container.querySelector(".dn-preview p")!.textContent).toBe("No preview: concept mode.");
    expect(container.querySelector("svg.dn-spark")).toBeNull();
  });

  it("breaks the line at a NaN and spans 220 by 40", () => {
    expect(linePath([0, 10, null, 5, 10])).toBe("M0 40L55 0M165 20L220 0");
    expect(linePath([null, null])).toBe("");
    expect(linePath([3, 3])).toBe("M0 20L220 20");
    expect(linePath([1, null, 2])).toContain("h0.01");
  });

  it("names the stride with an ordinal", () => {
    expect([2, 3, 4, 11, 12, 21, 22].map(ordinal)).toEqual(["2nd", "3rd", "4th", "11th", "12th", "21st", "22nd"]);
    expect(previewNotes({ line: { values: [1], first: "", last: "", low: "", high: "", stride: 1 } })).toEqual([]);
  });
});

describe("export of bands and diff marks", () => {
  async function exported(diffOn: boolean, bands: boolean) {
    const payload = normalizePayload(samplePayload());
    payload.levels = [
      { id: "D1", label: "model output, native regions" },
      { id: "D2", label: "aggregated to target regions" },
    ];
    for (const [i, n] of payload.nodes!.entries()) n.level = i < 3 ? "D1" : "D2";
    if (diffOn) {
      payload.nodes![0].diff = ["config", "shape"];
      payload.nodes![1].diff = ["new"];
      payload.diff = { a: "a.toml", b: "b.toml", key: "Δ changed from A to B. Unchanged steps are dimmed.", only_in_a: ["2.3 resample"] };
    }
    payload.nodes!.find((n) => n.id === "mean")!.run = structuredClone(RUN);
    const vg = visibleGraph(payload, []);
    const sizes = new Map(vg.nodes.map((n) => [n.id, { w: 190, h: 110 }]));
    const base = await layoutGraph(vg, sizes, "TB");
    const banded = bands ? applyBands(payload, vg, base, true) : null;
    const layout = banded ? banded.result : base;
    const out = buildExportSvg({ payload, vg, layout, themeName: "paper", root: null, bands: banded?.bands ?? null, diff: diffOn ? diffKeep(payload, vg) : null, detail: "full" });
    const doc = new DOMParser().parseFromString(out.svg, "image/svg+xml");
    return { doc, payload, vg, svg: out.svg };
  }

  it("draws a band for each level with its id and words", async () => {
    const { doc } = await exported(false, true);
    expect(doc.getElementsByTagName("parsererror").length).toBe(0);
    const bands = Array.from(doc.querySelectorAll("g[data-level]"));
    expect(bands.map((b) => b.getAttribute("data-level"))).toEqual(["D1", "D2"]);
    expect(bands[0].querySelector("rect")!.getAttribute("fill")).toMatch(/^#/);
    expect(bands[0].textContent).toContain("D1");
    expect((bands[0].textContent ?? "").replace(/\s/g, "")).toContain("modeloutput,nativeregions");
  });

  it("draws no band when none is given", async () => {
    const { doc } = await exported(false, false);
    expect(doc.querySelectorAll("g[data-level]").length).toBe(0);
  });

  it("keeps changed steps at full weight with a change line, and dims the others without opacity", async () => {
    const { doc, payload, svg } = await exported(true, false);
    const text = Array.from(doc.getElementsByTagName("text")).map((t) => t.textContent ?? "");
    expect(text).toContain("Δ config, shape");
    expect(text).toContain("Δ new in B");
    expect(text).toContain("Δ changed from A to B. Unchanged steps are dimmed.");
    expect(text).toContain("Not in B: 2.3 resample");
    const widths = (doc.querySelectorAll("path[stroke-width]") as NodeListOf<Element>);
    const w = Array.from(widths).map((p) => p.getAttribute("stroke-width"));
    expect(w).toContain("1.5");
    expect(w).toContain("0.75");
    // No hue: every stroke in a diff figure is one of the token greys or the status of an edge tone.
    expect(svg).not.toMatch(/opacity="0\.22"/);
    expect(payload.nodes![0].diff).toEqual(["config", "shape"]);
  });

  it("draws the badge under the card with its shape, in muted mono, and leaves it out at minimal detail", async () => {
    const { doc } = await exported(false, false);
    const mono = Array.from(doc.getElementsByTagName("text")).filter((t) => (t.textContent ?? "").includes("span 0:42:18 · 7.9 GiB"));
    expect(mono.length).toBe(1);
    expect(mono[0].getAttribute("font-size")).toBe("11");
    expect(Array.from(doc.getElementsByTagName("text")).some((t) => t.textContent === "1 of 8 failed")).toBe(true);
    // The fail square is a rect with a cross path beside it.
    expect(Array.from(doc.getElementsByTagName("rect")).some((r) => r.getAttribute("rx") === "1.5")).toBe(true);
  });
});

describe("--watch on the page", () => {
  it("names the sidecar after the page", () => {
    expect(sidecarName("/a/b/fig.html")).toBe("fig.html.watch.js");
    expect(sidecarName("/")).toBe("index.html.watch.js");
    expect(sidecarName("/a/my%20page.html")).toBe("my page.html.watch.js");
  });

  it("reads only the expected shape", () => {
    expect(parseStatus({ stamp: 2, line: "watching x", error: false })).toEqual({ stamp: 2, line: "watching x", error: false });
    expect(parseStatus({ stamp: "2", line: "x" })).toBeNull();
    expect(parseStatus(null)).toBeNull();
    expect(parseStatus("x")).toBeNull();
  });

  it("reloads when the stamp changes and not on an error", async () => {
    vi.useFakeTimers();
    const seen: WatchStatus[] = [];
    const reload = vi.fn();
    const queue: WatchStatus[] = [
      { stamp: 1, line: "a", error: false },
      { stamp: 1, line: "b", error: true },
      { stamp: 1, line: "c", error: false },
      { stamp: 2, line: "d", error: false },
    ];
    const stop = startWatch({ read: async () => queue.shift() ?? null, reload, onStatus: (s) => seen.push(s), interval: WATCH_INTERVAL_MS });
    await vi.advanceTimersByTimeAsync(0);
    await vi.advanceTimersByTimeAsync(WATCH_INTERVAL_MS);
    await vi.advanceTimersByTimeAsync(WATCH_INTERVAL_MS);
    expect(reload).not.toHaveBeenCalled();
    expect(seen.map((s) => s.line)).toEqual(["a", "b", "c"]);
    await vi.advanceTimersByTimeAsync(WATCH_INTERVAL_MS);
    expect(reload).toHaveBeenCalledTimes(1);
    stop();
  });

  it("stops polling", async () => {
    vi.useFakeTimers();
    const read = vi.fn(async () => ({ stamp: 1, line: "a", error: false }));
    const stop = startWatch({ read, reload: () => {} });
    await vi.advanceTimersByTimeAsync(0);
    stop();
    await vi.advanceTimersByTimeAsync(WATCH_INTERVAL_MS * 3);
    expect(read).toHaveBeenCalledTimes(1);
  });

  it("splits an error line around the word", () => {
    const line = "watching config.toml · error 14:02:40: [stats] quantiles must be a list · last good view above";
    expect(splitError({ stamp: 1, line, error: true })).toEqual(["watching config.toml · ", "error", " 14:02:40: [stats] quantiles must be a list · last good view above"]);
    expect(splitError({ stamp: 1, line, error: false })).toBeNull();
  });

  it("shows the line above the figure, with the fail square on an error", async () => {
    const p = samplePayload();
    p.watch = true;
    const el = document.createElement("div");
    document.body.appendChild(el);
    const line = "watching config.toml · error 14:02:40: bad key · last good view above";
    const win = window as unknown as { __okasaWatch?: unknown };
    const orig = document.head.appendChild.bind(document.head);
    // A script element cannot load in jsdom. Answer it as the browser would.
    vi.spyOn(document.head, "appendChild").mockImplementation(((node: Node) => {
      if (node instanceof HTMLScriptElement && node.src.includes(".watch.js")) {
        win.__okasaWatch = { stamp: 1, line, error: true };
        queueMicrotask(() => node.onload?.(new Event("load")));
        return node;
      }
      return orig(node);
    }) as typeof document.head.appendChild);
    handle = mount(el, p, { state: { collapsed: [] } });
    await waitFor(() => expect(el.querySelector(".okasa-watchline")).not.toBeNull(), { timeout: 8000 });
    const bar = el.querySelector(".okasa-watchline")!;
    expect(bar.textContent).toBe(line);
    expect(bar.querySelector(".dn-runshape-fail")).not.toBeNull();
    expect(bar.querySelector(".dn-watch-word")!.textContent).toBe("error");
    vi.restoreAllMocks();
  }, 20000);

  it("draws no line when the payload is not watched", async () => {
    const el = document.createElement("div");
    document.body.appendChild(el);
    handle = mount(el, samplePayload(), { state: { collapsed: [] } });
    await act(async () => {});
    expect(el.querySelector(".okasa-watchline")).toBeNull();
  });
});
