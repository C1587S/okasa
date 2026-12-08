/**
 * The player of the trace motion: its controls, the stops as text, reduced motion, the export, and its place in the viewer.
 * The position is view state: it is not in the hash and a new track starts again.
 */
import { readFileSync } from "node:fs";
import { resolve } from "node:path";
import { afterEach, beforeAll, describe, expect, it, vi } from "vitest";
import { act, cleanup, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { MotionPlayer, type MotionFrame } from "../src/MotionPlayer";
import { mount, type ViewerHandle } from "../src/mount";
import { MOTION_LINE, ORDER_LINE, stagesOf, type Stage, type Stop } from "../src/motion";
import { palette } from "../src/export";
import { normalizePayload } from "../src/normalize";
import type { ViewPayload } from "../src/payload";
import { trackById } from "../src/tracks";
import { installDomMocks } from "./helpers";

const schemaStyle = normalizePayload(JSON.parse(readFileSync(resolve(process.cwd(), "../tests/fixtures/view-0.3/schema_style.payload.json"), "utf8"))) as ViewPayload;

beforeAll(installDomMocks);
let handle: ViewerHandle | null = null;
afterEach(() => {
  handle?.destroy();
  handle = null;
  cleanup();
  document.body.replaceChildren();
  vi.restoreAllMocks();
});

const stop = (node: string, kind: Stop["kind"], text: string, legs: string[], end: boolean): Stop => ({ node, kind, name: node, text, legs, end, marks: [node] });
const stages: Stage[] = [
  { index: 0, stops: [stop("a", "start", "year starts at Alpha.", [], false)], text: "year starts at Alpha.", travel: "Moving to Alpha.", travels: false },
  {
    index: 1,
    stops: [stop("b", "contract", "year → window at Beta. Contracted.", ["l1"], false), stop("d", "carried", "year at Delta. Carried unchanged.", ["l3"], false)],
    text: "At the same step: year → window at Beta. Contracted. year at Delta. Carried unchanged.",
    travel: "Moving to Beta; Delta.",
    travels: true,
  },
  { index: 2, stops: [stop("c", "carried", "window at Gamma. Carried unchanged. The track ends here.", ["l2"], true)], text: "window at Gamma. Carried unchanged. The track ends here.", travel: "Moving to Gamma.", travels: true },
];
const box = (n: string) => ({ x: n.charCodeAt(0) * 10, y: 0, w: 20, h: 20 });
const anchor = (n: string) => ({ x: n.charCodeAt(0) * 10, y: 10 });

function setup(over: { reduced?: boolean; makeScene?: () => Promise<never> } = {}) {
  const frames: (MotionFrame | null)[] = [];
  const onFrame = (f: MotionFrame | null) => frames.push(f);
  const props = { payload: schemaStyle, stages, wires: [], channel: 1 as const, reduced: over.reduced ?? false, boxOf: box, anchorOf: anchor, onFrame, makeScene: over.makeScene ?? (async () => null as never) };
  const view = render(<MotionPlayer {...props} />);
  return { frames, view };
}

describe("the controls", () => {
  it("names every control, in the order of use, and says the fixed line", () => {
    setup();
    const group = screen.getByRole("group", { name: "Trace motion" });
    const names = within(group)
      .getAllByRole("button")
      .map((b) => b.getAttribute("aria-label"));
    expect(names).toEqual(["Restart", "Step back", "Play", "Step forward", "Slow speed", "Normal speed", "Fast speed", "Export motion"]);
    expect(screen.getByLabelText("Export format")).toBeTruthy();
    expect(within(group).getByText(MOTION_LINE)).toBeTruthy();
  });

  it("opens paused on the first stop and never starts by itself", () => {
    const raf = vi.spyOn(window, "requestAnimationFrame");
    const { frames } = setup();
    expect(raf).not.toHaveBeenCalled();
    expect(screen.getByRole("button", { name: "Play" }).getAttribute("aria-pressed")).toBe("false");
    expect(screen.getByRole("status", { name: "" }).textContent).toContain("Step 1 of 3. year starts at Alpha.");
    expect(frames[0]).toMatchObject({ marks: [{ x: 970, y: 10 }], channel: 1 });
  });

  it("lists every stop as text, so a reader who never plays loses no fact", () => {
    setup();
    const list = screen.getByRole("list", { name: "Every step of the track" });
    expect(within(list).getAllByRole("listitem").map((li) => li.textContent)).toEqual(stages.map((s) => s.text));
    expect(within(list).getAllByRole("listitem")[0].getAttribute("aria-current")).toBe("step");
  });

  it("restarts, steps back and offers three speeds, one pressed", () => {
    setup({ reduced: true });
    fireEvent.click(screen.getByRole("button", { name: "Step forward" }));
    fireEvent.click(screen.getByRole("button", { name: "Step forward" }));
    expect(screen.getByRole("button", { name: "Step forward" }).hasAttribute("disabled")).toBe(true);
    fireEvent.click(screen.getByRole("button", { name: "Step back" }));
    expect(screen.getByText(/Step 2 of 3\./)).toBeTruthy();
    fireEvent.click(screen.getByRole("button", { name: "Restart" }));
    expect(screen.getByText(/Step 1 of 3\./)).toBeTruthy();
    expect(screen.getByRole("button", { name: "Step back" }).hasAttribute("disabled")).toBe(true);
    const speeds = ["Slow speed", "Normal speed", "Fast speed"].map((n) => screen.getByRole("button", { name: n }));
    expect(speeds.filter((b) => b.getAttribute("aria-pressed") === "true")).toHaveLength(1);
  });

  it("says the stop to a screen reader in a polite live region", () => {
    setup({ reduced: true });
    fireEvent.click(screen.getByRole("button", { name: "Step forward" }));
    const live = document.querySelector(".dn-mo-now")!;
    expect(live.getAttribute("aria-live")).toBe("polite");
    expect(live.textContent).toContain("At the same step: year → window at Beta. Contracted. year at Delta.");
  });
});

describe("stages", () => {
  it("shows one marker for each stop of a stage and one ring for each node it marks", () => {
    const { frames } = setup({ reduced: true });
    expect(frames[0]!.marks).toHaveLength(1);
    fireEvent.click(screen.getByRole("button", { name: "Step forward" }));
    const f = frames[frames.length - 1]!;
    expect(f.marks).toHaveLength(stages[1].stops.length);
    expect(f.boxes).toHaveLength(2);
  });

  it("prints the order line only when stops are shown together", () => {
    setup();
    expect(screen.getByText(ORDER_LINE)).toBeTruthy();
    expect(screen.getByText(MOTION_LINE)).toBeTruthy();
    cleanup();
    const frames: (MotionFrame | null)[] = [];
    render(<MotionPlayer payload={schemaStyle} stages={[stages[0], stages[2]]} wires={[]} channel={1} reduced={true} boxOf={box} anchorOf={anchor} onFrame={(f) => frames.push(f)} makeScene={async () => null as never} />);
    expect(screen.queryByText(ORDER_LINE)).toBeNull();
  });

  it("names every stop of the stage in one line, in the list and in the live line", () => {
    setup({ reduced: true });
    fireEvent.click(screen.getByRole("button", { name: "Step forward" }));
    const now = document.querySelector(".dn-mo-now")!.textContent!;
    expect(now).toContain("Beta");
    expect(now).toContain("Delta");
    expect(screen.getAllByRole("listitem")).toHaveLength(3);
  });
});

describe("reduced motion", () => {
  it("has no autoplay, no tween and no play button: the step buttons jump from stop to stop", () => {
    const raf = vi.spyOn(window, "requestAnimationFrame");
    const { frames } = setup({ reduced: true });
    const play = screen.getByRole("button", { name: "Play" });
    expect(play.hasAttribute("disabled")).toBe(true);
    fireEvent.click(play);
    fireEvent.click(screen.getByRole("button", { name: "Step forward" }));
    expect(raf).not.toHaveBeenCalled();
    expect(screen.getByText(/Step 2 of 3\./)).toBeTruthy();
    // The marker stands on the stop: no position between two stops was ever drawn.
    expect(frames.filter(Boolean).map((f) => f!.boxes.length > 0)).toEqual([true, true]);
    expect(frames[frames.length - 1]!.marks).toHaveLength(2);
    for (const b of ["Slow speed", "Normal speed", "Fast speed"]) expect(screen.getByRole("button", { name: b }).hasAttribute("disabled")).toBe(true);
  });
});

describe("motion", () => {
  it("steps forward with a tween: the marker travels, then stands on the stop", async () => {
    let t = 1000;
    vi.spyOn(performance, "now").mockImplementation(() => t);
    const queue: FrameRequestCallback[] = [];
    vi.spyOn(window, "requestAnimationFrame").mockImplementation((cb) => {
      queue.push(cb);
      return queue.length;
    });
    vi.spyOn(window, "cancelAnimationFrame").mockImplementation(() => {});
    const { frames } = setup();
    fireEvent.click(screen.getByRole("button", { name: "Step forward" }));
    // Normal speed: 1400 ms for a step. Travel takes 0.6 of it.
    for (const dt of [200, 400, 700, 900]) {
      t = 1000 + dt;
      const cb = queue.shift();
      expect(cb).toBeTruthy();
      act(() => cb!(t));
      const line = document.querySelector(".dn-mo-now")!.textContent!;
      // The text names the stops only when the markers have arrived. Before, it reads `to <names>`.
      if (dt < 800) {
        expect(line).toContain("Moving to Beta; Delta.");
        expect(line).not.toContain("Contracted");
      } else expect(line).toContain("Contracted.");
    }
    const moving = frames.filter((f) => f && f.boxes.length === 0);
    expect(moving.length).toBeGreaterThan(0);
    expect(frames[frames.length - 1]!.boxes).toHaveLength(2);
    expect(screen.getByText(/Step 2 of 3\./)).toBeTruthy();
    expect(document.querySelector(".dn-mo-now")!.textContent).toContain("At the same step: ");
    expect(queue).toHaveLength(0);
  });

  it("plays every step in order and pauses at the end", () => {
    let t = 0;
    vi.spyOn(performance, "now").mockImplementation(() => t);
    const queue: FrameRequestCallback[] = [];
    vi.spyOn(window, "requestAnimationFrame").mockImplementation((cb) => {
      queue.push(cb);
      return queue.length;
    });
    vi.spyOn(window, "cancelAnimationFrame").mockImplementation(() => {});
    setup();
    fireEvent.click(screen.getByRole("button", { name: "Play" }));
    expect(screen.getByRole("button", { name: "Pause" }).getAttribute("aria-pressed")).toBe("true");
    const seen: string[] = [];
    for (let i = 0; i < 40 && queue.length; i++) {
      t += 350;
      act(() => queue.shift()!(t));
      const now = /Step (\d) of 3/.exec(document.querySelector(".dn-mo-now")!.textContent ?? "")?.[1];
      if (now && seen[seen.length - 1] !== now) seen.push(now);
    }
    expect(seen).toEqual(["2", "3"]);
    expect(screen.getByRole("button", { name: "Play" })).toBeTruthy();
  });

  it("takes the marker off the canvas when the player closes", () => {
    const { frames, view } = setup();
    view.unmount();
    expect(frames[frames.length - 1]).toBeNull();
  });
});

describe("export", () => {
  it("writes the file the reader downloads and says what it wrote", async () => {
    vi.spyOn(HTMLCanvasElement.prototype, "getContext").mockImplementation(
      () =>
        ({
          save() {},
          restore() {},
          beginPath() {},
          fill() {},
          stroke() {},
          fillRect() {},
          strokeRect() {},
          drawImage() {},
          arc() {},
          fillText() {},
          measureText: (t: string) => ({ width: t.length * 5 }),
          getImageData: (_x: number, _y: number, w: number, h: number) => ({ data: new Uint8ClampedArray(w * h * 4).fill(255) }),
        }) as never,
    );
    const saved: string[] = [];
    (URL as unknown as { createObjectURL: (b: Blob) => string }).createObjectURL = () => "blob:x";
    (URL as unknown as { revokeObjectURL: () => void }).revokeObjectURL = () => {};
    vi.spyOn(HTMLAnchorElement.prototype, "click").mockImplementation(function (this: HTMLAnchorElement) {
      saved.push(this.download);
    });
    const makeScene = vi.fn(async () => ({
      base: {} as CanvasImageSource,
      width: 64,
      height: 32,
      k: 1,
      origin: { x: 0, y: 0 },
      palette: palette(undefined),
      title: "Title",
      channel: 1 as const,
      stages,
      wires: [],
      boxOf: box,
      anchorOf: anchor,
    }));
    setup({ makeScene: makeScene as never });
    fireEvent.click(screen.getByRole("button", { name: "Export motion" }));
    await waitFor(() => expect(screen.getByText(/^Exported GIF, \d+ frames\.$/)).toBeTruthy(), { timeout: 5000 });
    expect(makeScene).toHaveBeenCalledTimes(1);
    expect(saved).toHaveLength(1);
    // The name has no path and no text beyond the sanitized id of the figure.
    expect(saved[0]).toMatch(/^[A-Za-z0-9._-]+_motion\.gif$/);
  });

  it("reports a failed export in words", async () => {
    setup({ makeScene: (async () => null) as never });
    fireEvent.click(screen.getByRole("button", { name: "Export motion" }));
    await waitFor(() => expect(screen.getByText(/^Export failed: /)).toBeTruthy());
  });
});

describe("in the viewer", () => {
  const open = async (tracks: string[], reduced = false) => {
    if (reduced) {
      window.matchMedia = ((q: string) => ({ matches: q.includes("reduce"), media: q, addEventListener() {}, removeEventListener() {}, addListener() {}, removeListener() {}, onchange: null, dispatchEvent: () => false })) as never;
    }
    const el = document.createElement("div");
    document.body.appendChild(el);
    handle = mount(el, schemaStyle, { state: { collapsed: [], tracks } });
    await waitFor(() => expect(el.querySelectorAll(".react-flow__node").length).toBeGreaterThan(5), { timeout: 15000 });
    return el;
  };

  it("offers the player for one open track, closed until asked, and not in the hash", async () => {
    const el = await open(["dim:year"]);
    const btn = within(el).getByRole("button", { name: "Trace motion" });
    expect(btn.getAttribute("aria-expanded")).toBe("false");
    expect(el.querySelector(".okasa-motion")).toBeNull();
    fireEvent.click(btn);
    expect(btn.getAttribute("aria-expanded")).toBe("true");
    expect(el.querySelector(".okasa-motion")).not.toBeNull();
    expect(JSON.stringify(handle!.getState())).not.toMatch(/motion|stop/);
    expect(el.querySelector(".dn-motion-marker")).not.toBeNull();
  });

  it("offers no player without an open track or with two", async () => {
    const el = await open(["dim:year", "dim:batch"]);
    expect(within(el).queryByRole("button", { name: "Trace motion" })).toBeNull();
    act(() => handle!.setState({ tracks: ["dim:year"] }));
    await waitFor(() => expect(within(el).queryByRole("button", { name: "Trace motion" })).not.toBeNull());
    act(() => handle!.setState({ tracks: null }));
    await waitFor(() => expect(within(el).queryByRole("button", { name: "Trace motion" })).toBeNull());
  });

  it("starts again when another track is selected", async () => {
    const el = await open(["dim:year"], true);
    fireEvent.click(within(el).getByRole("button", { name: "Trace motion" }));
    fireEvent.click(within(el).getByRole("button", { name: "Step forward" }));
    expect(el.querySelector(".dn-mo-now")!.textContent).toMatch(/Step 2 of \d+\./);
    act(() => handle!.setState({ tracks: ["dim:batch"] }));
    await waitFor(() => expect(el.querySelector(".okasa-motion")).toBeNull());
    fireEvent.click(within(el).getByRole("button", { name: "Trace motion" }));
    expect(el.querySelector(".dn-mo-now")!.textContent).toContain(`Step 1 of ${stagesOf(schemaStyle, trackById(schemaStyle, "dim:batch")!)!.length}.`);
  });
});
