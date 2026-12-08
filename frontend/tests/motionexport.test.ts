/**
 * Export of the trace motion: the choice between WebM and GIF, the frames and their text, the GIF written from them.
 * jsdom has no canvas and no MediaRecorder, so both are fakes here. A real WebM file is not written in this test: only
 * the logic around the recorder is exercised.
 */
import { afterEach, describe, expect, it, vi } from "vitest";
import { palette } from "../src/export";
import { MOTION_LINE, ORDER_LINE, schedule, stageLine, type Stage, type Stop } from "../src/motion";
import { chooseFormat, detectEnv, drawFrame, exportMotion, formatChoices, frameScale, recordWebm, writeGif, CAPTION, MAX_SIDE, type MediaRecorderLike, type MotionEnv, type Scene } from "../src/motionexport";

afterEach(() => vi.restoreAllMocks());

class FakeRecorder implements MediaRecorderLike {
  static supported = ["video/webm"];
  static isTypeSupported(t: string) {
    return FakeRecorder.supported.includes(t);
  }
  static started = 0;
  static last: FakeRecorder | null = null;
  state = "inactive";
  ondataavailable: ((e: { data: Blob }) => void) | null = null;
  onstop: (() => void) | null = null;
  onerror: ((e: unknown) => void) | null = null;
  constructor(readonly stream: unknown, readonly options?: { mimeType?: string }) {
    FakeRecorder.last = this;
  }
  start() {
    this.state = "recording";
    FakeRecorder.started++;
  }
  stop() {
    this.state = "inactive";
    this.ondataavailable?.({ data: new Blob(["webm-bytes"]) });
    this.onstop?.();
  }
}
const withRecorder: MotionEnv = { recorder: FakeRecorder as unknown as MotionEnv["recorder"], capture: true };
const without: MotionEnv = { capture: false };

describe("the choice of the format", () => {
  it("writes WebM when the browser can record a canvas", () => {
    expect(chooseFormat(withRecorder)).toBe("webm");
    expect(chooseFormat(withRecorder, "auto")).toBe("webm");
    expect(chooseFormat(withRecorder, "webm")).toBe("webm");
  });
  it("writes a GIF by choice", () => {
    expect(chooseFormat(withRecorder, "gif")).toBe("gif");
  });
  it("writes a GIF when there is no MediaRecorder, no captureStream or no WebM type", () => {
    expect(chooseFormat(without)).toBe("gif");
    expect(chooseFormat({ recorder: FakeRecorder as unknown as MotionEnv["recorder"], capture: false })).toBe("gif");
    expect(chooseFormat({ capture: true })).toBe("gif");
    FakeRecorder.supported = [];
    expect(chooseFormat(withRecorder)).toBe("gif");
    expect(chooseFormat(withRecorder, "webm")).toBe("gif");
    FakeRecorder.supported = ["video/webm"];
  });
  it("offers WebM only where it can be written", () => {
    expect(formatChoices(withRecorder).map((c) => c.id)).toEqual(["auto", "gif", "webm"]);
    expect(formatChoices(without).map((c) => c.id)).toEqual(["auto", "gif"]);
  });
  it("reads the environment of the page and finds no recorder in jsdom", () => {
    expect(detectEnv({}, {}).recorder).toBeUndefined();
    expect(detectEnv({ MediaRecorder: FakeRecorder }, { captureStream: () => ({}) })).toMatchObject({ capture: true });
  });
  it("keeps the frames inside the longest side", () => {
    expect(frameScale(480, 300)).toBe(1);
    expect(frameScale(MAX_SIDE * 2, 100)).toBe(0.5);
  });
});

const stop = (node: string, kind: Stop["kind"], text: string, legs: string[], end: boolean, over: Partial<Stop> = {}): Stop => ({ node, kind, name: node, text, legs, end, marks: [node], ...over });
const stages: Stage[] = [
  { index: 0, stops: [stop("a", "start", "year starts at Alpha.", [], false)], text: "year starts at Alpha.", travel: "Moving to Alpha.", travels: false },
  { index: 1, stops: [stop("b", "contract", "year → window at Beta. Contracted. The track ends here.", ["l1"], true)], text: "year → window at Beta. Contracted. The track ends here.", travel: "Moving to Beta.", travels: true },
];
const wires = [{ id: "w", channel: 2, edgeKey: "a->b", payloadEdge: "a->b", links: ["l1"], source: "a", target: "b", sourceHandle: "", targetHandle: "", fromRow: false, toRow: false, points: [{ x: 10, y: 10 }, { x: 110, y: 10 }], cubic: false }];

class FakeCtx {
  texts: { text: string; x: number; y: number }[] = [];
  arcs: { x: number; y: number; r: number }[] = [];
  rects: { x: number; y: number; w: number; h: number }[] = [];
  fillStyle = "";
  strokeStyle = "";
  lineWidth = 0;
  font = "";
  textAlign = "";
  textBaseline = "";
  calls = 0;
  save() {}
  restore() {}
  beginPath() {}
  fill() {}
  stroke() {}
  fillRect(x: number, y: number, w: number, h: number) {
    this.rects.push({ x, y, w, h });
  }
  strokeRect(x: number, y: number, w: number, h: number) {
    this.rects.push({ x, y, w, h });
  }
  drawImage() {
    this.calls++;
  }
  arc(x: number, y: number, r: number) {
    this.arcs.push({ x, y, r });
  }
  fillText(text: string, x: number, y: number) {
    this.texts.push({ text, x, y });
  }
  measureText(t: string) {
    return { width: t.length * 6 };
  }
  getImageData(_x: number, _y: number, w: number, h: number) {
    const data = new Uint8ClampedArray(w * h * 4);
    for (let i = 0; i < w * h; i++) data.set([0xf7, 0xf5, 0xf0, 255], i * 4);
    return { data };
  }
}

const scene = (): Scene => ({
  base: {} as CanvasImageSource,
  width: 400,
  height: 40,
  k: 1,
  origin: { x: 0, y: 0 },
  palette: palette(undefined),
  title: "Regionalization of climate data",
  channel: 2,
  stages,
  wires: wires as never,
  boxOf: (n) => (n === "a" ? { x: 0, y: 0, w: 20, h: 20 } : { x: 100, y: 0, w: 20, h: 20 }),
  anchorOf: (n) => (n === "a" ? { x: 0, y: 10 } : { x: 100, y: 10 }),
});

describe("a frame of the motion", () => {
  it("carries the step text, the figure title and the fixed line, in every frame", () => {
    for (const pos of [{ stage: 0, f: 1 }, { stage: 1, f: 0.4 }, { stage: 1, f: 1 }]) {
      const ctx = new FakeCtx();
      drawFrame(ctx as never, scene(), pos);
      const said = ctx.texts.map((t) => t.text).join("\n");
      expect(said).toContain(stageLine(stages[pos.stage], pos.f));
      expect(said).toContain(MOTION_LINE);
      expect(said).toContain("Regionalization of climate data");
      expect(said).toContain(`Step ${pos.stage + 1} of 2.`);
    }
  });
  it("draws the marker with the digit of its channel and a second ring for an even channel", () => {
    const ctx = new FakeCtx();
    drawFrame(ctx as never, scene(), { stage: 1, f: 0 });
    expect(ctx.texts.some((t) => t.text === "2")).toBe(true);
    expect(ctx.arcs).toHaveLength(2);
    expect(ctx.arcs[1].r).toBeGreaterThan(ctx.arcs[0].r);
    const odd = new FakeCtx();
    drawFrame(odd as never, { ...scene(), channel: 1 }, { stage: 1, f: 0 });
    expect(odd.arcs).toHaveLength(1);
  });
  it("moves the marker along the wire", () => {
    const at = (f: number) => {
      const ctx = new FakeCtx();
      drawFrame(ctx as never, scene(), { stage: 1, f });
      return ctx.arcs[0].x;
    };
    expect(at(0)).toBeCloseTo(10);
    expect(at(1)).toBeCloseTo(110);
    expect(at(0.5)).toBeCloseTo(60);
  });
  it("rings the node it stands on only when it has stopped", () => {
    const rings = (f: number) => {
      const ctx = new FakeCtx();
      drawFrame(ctx as never, scene(), { stage: 1, f });
      return ctx.rects.filter((r) => r.w === 24 && r.h === 24).length;
    };
    expect(rings(0.5)).toBe(0);
    expect(rings(1)).toBe(1);
  });
  it("says the stage when the markers arrive and the way while they travel", () => {
    const said = (f: number) => {
      const ctx = new FakeCtx();
      drawFrame(ctx as never, scene(), { stage: 1, f });
      return ctx.texts.map((t) => t.text).join("\n");
    };
    expect(said(0.5)).toContain("Moving to Beta.");
    expect(said(0.5)).not.toContain("Contracted");
    expect(said(1)).toContain("Contracted.");
  });
  it("draws one marker and one ring for each node of a stage and states that stops have no order", () => {
    const together: Stage = {
      index: 1,
      stops: [stop("a", "carried", "x at Alpha.", [], false), stop("b", "contract", "y at one of: Beta, Gamma.", ["l1"], false, { marks: ["b", "a"] })],
      text: "At the same step: x at Alpha. y at one of: Beta, Gamma.",
      travel: "Moving to Alpha; one of: Beta, Gamma.",
      travels: true,
    };
    const ctx = new FakeCtx();
    drawFrame(ctx as never, { ...scene(), stages: [stages[0], together] }, { stage: 1, f: 1 });
    expect(ctx.texts.map((t) => t.text).join("\n")).toContain(ORDER_LINE);
    expect(ctx.arcs).toHaveLength(4);
    expect(ctx.rects.filter((r) => r.w === 24 && r.h === 24)).toHaveLength(2);
  });
  it("cuts a long line with an ellipsis and keeps the fixed line", () => {
    const ctx = new FakeCtx();
    drawFrame(ctx as never, { ...scene(), width: 160, stages: [{ ...stages[0], text: "x".repeat(400) }], title: "T".repeat(400) }, { stage: 0, f: 1 });
    expect(ctx.texts.some((t) => t.text.endsWith("…"))).toBe(true);
    expect(ctx.texts.every((t) => t.text.length * 6 <= 160 - 24 + 6)).toBe(true);
  });
});

describe("a recorded WebM", () => {
  const run = schedule(stages, 3, 100);
  it("draws every frame, waits the time of each and writes the chunks the recorder gives", async () => {
    FakeRecorder.started = 0;
    const waited: number[] = [];
    const drawn: number[] = [];
    const canvas = { captureStream: vi.fn(() => ({})) } as unknown as HTMLCanvasElement;
    const blob = await recordWebm(canvas, run, (p) => drawn.push(p.stage), withRecorder, async (ms) => void waited.push(ms));
    expect(FakeRecorder.started).toBe(1);
    expect(FakeRecorder.last?.options?.mimeType).toBe("video/webm");
    expect(blob.type).toBe("video/webm");
    expect(blob.size).toBeGreaterThan(0);
    expect(waited).toEqual(run.map((t) => t.ms));
    // One extra draw before the stream starts, so the first frame is not blank.
    expect(drawn).toHaveLength(run.length + 1);
    expect(waited.reduce((a, b) => a + b, 0)).toBeCloseTo(200);
  });
  it("refuses when the browser cannot record", async () => {
    await expect(recordWebm({} as HTMLCanvasElement, run, () => {}, without)).rejects.toThrow("cannot record");
  });
});

function read(blob: Blob): Promise<ArrayBuffer> {
  return new Promise((resolve, reject) => {
    const r = new FileReader();
    r.onload = () => resolve(r.result as ArrayBuffer);
    r.onerror = () => reject(r.error);
    r.readAsArrayBuffer(blob);
  });
}

function fakeCanvas(w: number, h: number) {
  return { width: w, height: h, getContext: () => new FakeCtx() } as unknown as HTMLCanvasElement;
}

describe("a written GIF", () => {
  it("has one frame for every entry of the run, one delay for each, and loops forever", () => {
    const run = schedule(stages, 3, 1000);
    const blob = writeGif(fakeCanvas(16, 8), run, () => {}, palette(undefined));
    expect(blob.type).toBe("image/gif");
    return read(blob).then((buf) => {
      const b = new Uint8Array(buf);
      expect(String.fromCharCode(...b.slice(0, 6))).toBe("GIF89a");
      expect(b[6] | (b[7] << 8)).toBe(16);
      expect(b[8] | (b[9] << 8)).toBe(8);
      expect(b[b.length - 1]).toBe(0x3b);
      // Count the image descriptors by walking the blocks.
      let at = 13 + 768;
      let frames = 0;
      const delays: number[] = [];
      while (b[at] !== 0x3b && at < b.length) {
        if (b[at] === 0x21) {
          if (b[at + 1] === 0xf9) delays.push(b[at + 4] | (b[at + 5] << 8));
          at += 2;
          while (b[at] !== 0) at += b[at] + 1;
          at++;
        } else {
          frames++;
          at += 11;
          while (b[at] !== 0) at += b[at] + 1;
          at++;
        }
      }
      expect(frames).toBe(run.length);
      expect(delays).toEqual(run.map((t) => Math.max(2, Math.round(t.ms / 10))));
    });
  });
});

describe("exportMotion", () => {
  const stubCanvas = () => {
    vi.spyOn(HTMLCanvasElement.prototype, "getContext").mockImplementation(() => new FakeCtx() as never);
    (HTMLCanvasElement.prototype as unknown as { captureStream: () => unknown }).captureStream = () => ({});
  };
  afterEach(() => {
    delete (HTMLCanvasElement.prototype as unknown as { captureStream?: unknown }).captureStream;
  });

  it("writes a GIF without a recorder and counts a frame for each tween position", async () => {
    stubCanvas();
    const file = await exportMotion({ scene: scene(), stepMs: 100, reduced: false, choice: "auto", env: without });
    expect(file.format).toBe("gif");
    expect(file.ext).toBe("gif");
    expect(file.frames).toBe(schedule(stages, 8, 100).length);
  });
  it("writes a GIF by choice even when a recorder exists", async () => {
    stubCanvas();
    const file = await exportMotion({ scene: scene(), stepMs: 100, reduced: false, choice: "gif", env: withRecorder });
    expect(file.ext).toBe("gif");
  });
  it("writes a WebM through the fake recorder", async () => {
    stubCanvas();
    const file = await exportMotion({ scene: scene(), stepMs: 100, reduced: false, choice: "auto", env: withRecorder, wait: async () => {} });
    expect(file.format).toBe("webm");
    expect(file.ext).toBe("webm");
    expect(file.blob.type).toBe("video/webm");
  });
  it("has no tween under reduced motion: one frame for each stop", async () => {
    stubCanvas();
    const file = await exportMotion({ scene: scene(), stepMs: 100, reduced: true, choice: "gif", env: without });
    expect(file.frames).toBe(stages.length);
  });
  it("keeps the height of the caption under the figure", async () => {
    stubCanvas();
    const created: HTMLCanvasElement[] = [];
    const real = document.createElement.bind(document);
    vi.spyOn(document, "createElement").mockImplementation(((tag: string) => {
      const el = real(tag);
      if (tag === "canvas") created.push(el as HTMLCanvasElement);
      return el;
    }) as never);
    await exportMotion({ scene: scene(), stepMs: 100, reduced: true, choice: "gif", env: without });
    expect(created[0].height).toBe(40 + CAPTION);
    expect(created[0].width).toBe(400);
  });
});
