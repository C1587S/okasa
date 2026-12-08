/**
 * Export of the trace motion. One run of frames is drawn on a canvas from the figure the reader sees (the PNG export
 * path rasterizes it once). The same frames go to a WebM video when the browser can record a canvas, and to an animated
 * GIF otherwise or by choice. Every frame carries the step text, the figure title and the fixed motion line.
 * Nothing is fetched and nothing leaves the page: the file is a blob the reader downloads.
 */
import { buildPalette, GifWriter } from "./gif";
import { type Palette } from "./export";
import { marked, motionLines, place, schedule, stageLine, type Placed, type Position, type Stage, type Timed } from "./motion";
import type { Pt } from "./geometry";
import type { Wire } from "./links";
import type { ChannelNo } from "./tracks";

export type MotionFormat = "webm" | "gif";
export type FormatChoice = "auto" | MotionFormat;

/** What the browser can record. Read once, so the choice can be tested with a fake. */
export interface MotionEnv {
  /** `MediaRecorder`, or undefined. */
  recorder?: { new (stream: MediaStream, options?: { mimeType?: string }): MediaRecorderLike; isTypeSupported?(type: string): boolean };
  /** True when a canvas has `captureStream`. */
  capture: boolean;
}

export interface MediaRecorderLike {
  state: string;
  ondataavailable: ((e: { data: Blob }) => void) | null;
  onstop: (() => void) | null;
  onerror: ((e: unknown) => void) | null;
  start(timeslice?: number): void;
  stop(): void;
}

const WEBM_TYPES = ["video/webm;codecs=vp9", "video/webm;codecs=vp8", "video/webm"];

export function detectEnv(g: { MediaRecorder?: unknown } = globalThis, canvas?: { captureStream?: unknown }): MotionEnv {
  const probe = canvas ?? (typeof document !== "undefined" ? document.createElement("canvas") : undefined);
  return { recorder: g.MediaRecorder as MotionEnv["recorder"], capture: typeof probe?.captureStream === "function" };
}

/** The first WebM type the recorder takes, or null. */
export function webmType(env: MotionEnv): string | null {
  if (!env.recorder || !env.capture) return null;
  const ok = env.recorder.isTypeSupported;
  if (typeof ok !== "function") return WEBM_TYPES[WEBM_TYPES.length - 1];
  return WEBM_TYPES.find((t) => ok.call(env.recorder, t)) ?? null;
}

/** The format that is written. WebM when asked for or when the choice is automatic and the browser can record. GIF in every other case. */
export function chooseFormat(env: MotionEnv, choice: FormatChoice = "auto"): MotionFormat {
  if (choice === "gif") return "gif";
  return webmType(env) ? "webm" : "gif";
}

/** The choices the page offers: `Automatic` and `GIF`, and `WebM` only where it can be written. */
export function formatChoices(env: MotionEnv): { id: FormatChoice; label: string }[] {
  const out: { id: FormatChoice; label: string }[] = [
    { id: "auto", label: "Automatic" },
    { id: "gif", label: "GIF" },
  ];
  if (webmType(env)) out.push({ id: "webm", label: "WebM" });
  return out;
}

export interface Box {
  x: number;
  y: number;
  w: number;
  h: number;
}

export interface Scene {
  /** The figure, rasterized once. */
  base: CanvasImageSource;
  /** Size of the canvas that holds the figure. */
  width: number;
  height: number;
  /** Canvas pixels for one unit of the layout. */
  k: number;
  /** Where the layout origin sits in the figure, in layout units. */
  origin: Pt;
  palette: Palette;
  title: string;
  channel: ChannelNo;
  stages: readonly Stage[];
  wires: readonly Wire[];
  /** Box of a payload node on the layout, or undefined. */
  boxOf(node: string): Box | undefined;
  anchorOf(node: string): Pt | undefined;
}

/** Height of the caption under the figure. */
export const CAPTION = 84;

type Ctx = CanvasRenderingContext2D;

function fit(ctx: Ctx, text: string, width: number): string {
  if (ctx.measureText(text).width <= width) return text;
  let lo = 0;
  let hi = text.length;
  while (lo < hi) {
    const mid = Math.ceil((lo + hi) / 2);
    if (ctx.measureText(`${text.slice(0, mid)}…`).width <= width) lo = mid;
    else hi = mid - 1;
  }
  return `${text.slice(0, lo)}…`;
}

/** The marker: a disc of the track colour with its digit, and a second ring for an even channel (the double line). */
export function drawMarker(ctx: Ctx, at: Pt, n: ChannelNo, p: Palette, k: number): void {
  const r = 9 * k;
  ctx.save();
  ctx.lineWidth = 2 * k;
  ctx.strokeStyle = p.c.canvas;
  ctx.fillStyle = p.c.track;
  ctx.beginPath();
  ctx.arc(at.x, at.y, r, 0, Math.PI * 2);
  ctx.fill();
  ctx.stroke();
  if (n % 2 === 0) {
    ctx.lineWidth = 1.5 * k;
    ctx.strokeStyle = p.c.track;
    ctx.beginPath();
    ctx.arc(at.x, at.y, r + 3.5 * k, 0, Math.PI * 2);
    ctx.stroke();
  }
  ctx.fillStyle = p.c.chip_ink;
  ctx.font = `600 ${Math.round(11 * k)}px ${p.mono}`;
  ctx.textAlign = "center";
  ctx.textBaseline = "middle";
  ctx.fillText(String(n), at.x, at.y + 0.5 * k);
  ctx.restore();
}

/** The position of the marker on the figure: the layout point moved by the origin and scaled. */
export function onFigure(scene: Pick<Scene, "origin" | "k">, pt: Pt): Pt {
  return { x: (pt.x + scene.origin.x) * scene.k, y: (pt.y + scene.origin.y) * scene.k };
}

/** Draw one frame: the figure, the rings of the stage, one marker for each stop and the caption. */
export function drawFrame(ctx: Ctx, scene: Scene, pos: Position): Placed[] {
  const { palette: p } = scene;
  ctx.fillStyle = p.c.canvas;
  ctx.fillRect(0, 0, scene.width, scene.height + CAPTION);
  ctx.drawImage(scene.base, 0, 0, scene.width, scene.height);
  const stage = scene.stages[pos.stage];
  const placed = place(scene.stages, pos, scene.wires, scene.anchorOf);
  if (stage && pos.f >= 1) {
    for (const node of marked(stage)) {
      const box = scene.boxOf(node);
      if (!box) continue;
      const a = onFigure(scene, box);
      ctx.save();
      ctx.lineWidth = 2.5 * scene.k;
      ctx.strokeStyle = p.c.ink;
      ctx.strokeRect(a.x - 2 * scene.k, a.y - 2 * scene.k, box.w * scene.k + 4 * scene.k, box.h * scene.k + 4 * scene.k);
      ctx.restore();
    }
  }
  for (const at of placed) drawMarker(ctx, onFigure(scene, at), scene.channel, p, scene.k);
  // The caption. It states the stop in words, so the picture is never the only carrier of a fact.
  const y0 = scene.height;
  ctx.fillStyle = p.c.faint;
  ctx.fillRect(0, y0, scene.width, CAPTION);
  ctx.fillStyle = p.c.hair;
  ctx.fillRect(0, y0, scene.width, 1);
  ctx.textAlign = "left";
  ctx.textBaseline = "alphabetic";
  const pad = 12;
  const room = scene.width - 2 * pad;
  ctx.fillStyle = p.c.ink;
  ctx.font = `600 13px ${p.sans}`;
  ctx.fillText(fit(ctx, stageLine(stage, pos.f), room), pad, y0 + 22);
  ctx.fillStyle = p.c.muted;
  ctx.font = `400 11px ${p.sans}`;
  const fixed = motionLines(scene.stages);
  ctx.fillText(fit(ctx, fixed[0], room), pad, y0 + 40);
  ctx.fillText(fit(ctx, `Step ${pos.stage + 1} of ${scene.stages.length}. ${scene.title}`, room), pad, y0 + 58);
  if (fixed[1]) ctx.fillText(fit(ctx, fixed[1], room), pad, y0 + 76);
  return placed;
}

export const TWEEN_FRAMES = 8;
/** The longest side of the exported frames. A GIF of a large figure would not fit in memory or in a mail. */
export const MAX_SIDE = 960;

export interface MotionFile {
  blob: Blob;
  format: MotionFormat;
  ext: "webm" | "gif";
  frames: number;
}

const sleep = (ms: number) => new Promise<void>((r) => setTimeout(r, ms));

/** Record the run to a WebM. The frames are drawn in real time, one after the other, each held for its time. */
export async function recordWebm(
  canvas: HTMLCanvasElement,
  run: readonly Timed[],
  draw: (pos: Position) => void,
  env: MotionEnv,
  wait: (ms: number) => Promise<void> = sleep,
): Promise<Blob> {
  const type = webmType(env);
  if (!type || !env.recorder) throw new Error("This browser cannot record a video");
  draw(run[0].pos);
  const stream = canvas.captureStream(30);
  const rec = new env.recorder(stream, { mimeType: type });
  const parts: Blob[] = [];
  rec.ondataavailable = (e) => {
    if (e.data && e.data.size > 0) parts.push(e.data);
  };
  const done = new Promise<void>((resolve, reject) => {
    rec.onstop = () => resolve();
    rec.onerror = (e) => reject(e instanceof Error ? e : new Error("The recorder failed"));
  });
  rec.start();
  for (const t of run) {
    draw(t.pos);
    await wait(t.ms);
  }
  if (rec.state !== "inactive") rec.stop();
  await done;
  return new Blob(parts, { type: "video/webm" });
}

/** Write the run to a GIF, one frame for each entry of the run. The delay of a frame is its time in hundredths of a second. */
export function writeGif(canvas: HTMLCanvasElement, run: readonly Timed[], draw: (pos: Position) => void, p: Palette): Blob {
  const ctx = canvas.getContext("2d", { willReadFrequently: true });
  if (!ctx) throw new Error("no canvas");
  const c = p.c;
  const pal = buildPalette(
    [c.canvas, c.card, c.ink, c.muted, c.hair, c.faint, c.edge, c.track, c.chip_ink, c.select, ...Object.values(p.status), ...Object.values(p.roles ?? {}).flatMap((r) => r.shades ?? [])],
    [
      [0, 2],
      [0, 3],
      [5, 2],
      [0, 7],
      [1, 2],
    ],
  );
  const gif = new GifWriter(canvas.width, canvas.height, pal, 0);
  for (const t of run) {
    draw(t.pos);
    gif.addFrame(ctx.getImageData(0, 0, canvas.width, canvas.height).data, t.ms / 10);
  }
  return new Blob([gif.finish() as BlobPart], { type: "image/gif" });
}

export interface ExportRun {
  scene: Scene;
  stepMs: number;
  /** Reduced motion: no tween, one frame for each stop. */
  reduced: boolean;
  choice: FormatChoice;
  env: MotionEnv;
  wait?: (ms: number) => Promise<void>;
}

/** Make the canvas of a scene and write the file. */
export async function exportMotion(run: ExportRun): Promise<MotionFile> {
  const { scene } = run;
  const canvas = document.createElement("canvas");
  canvas.width = scene.width;
  canvas.height = scene.height + CAPTION;
  const ctx = canvas.getContext("2d", { willReadFrequently: true });
  if (!ctx) throw new Error("no canvas");
  const frames = schedule(scene.stages, run.reduced ? 0 : TWEEN_FRAMES, run.stepMs);
  const draw = (pos: Position) => void drawFrame(ctx, scene, pos);
  const format = chooseFormat(run.env, run.choice);
  if (format === "webm") {
    const blob = await recordWebm(canvas, frames, draw, run.env, run.wait);
    return { blob, format, ext: "webm", frames: frames.length };
  }
  return { blob: writeGif(canvas, frames, draw, scene.palette), format, ext: "gif", frames: frames.length };
}

/** The scale of the frames: one canvas pixel per layout unit at most, and no side beyond `MAX_SIDE`. */
export function frameScale(width: number, height: number): number {
  return Math.min(1, MAX_SIDE / width, MAX_SIDE / height);
}
