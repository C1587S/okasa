import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { downloadBlob, exportFileName } from "./export";
import { marked, motionLines, place, SPEEDS, stageLine, TRAVEL, type Position, type Speed, type Stage } from "./motion";
import { detectEnv, exportMotion, formatChoices, type FormatChoice, type Scene } from "./motionexport";
import type { Pt } from "./geometry";
import type { Wire } from "./links";
import type { ViewPayload } from "./payload";
import type { ChannelNo } from "./tracks";

/** What the canvas draws for the player: one marker for each stop of the stage, and the rings of the nodes they stand on. */
export interface MotionFrame {
  marks: Pt[];
  channel: ChannelNo;
  /** Empty while the markers travel. At rest: every node the stage marks, all members of a group. */
  boxes: { x: number; y: number; w: number; h: number }[];
}

export interface MotionPlayerProps {
  payload: ViewPayload;
  stages: readonly Stage[];
  wires: readonly Wire[];
  channel: ChannelNo;
  reduced: boolean;
  boxOf(node: string): { x: number; y: number; w: number; h: number } | undefined;
  anchorOf(node: string): Pt | undefined;
  /** The marker for the canvas. `null` when the player closes. */
  onFrame(frame: MotionFrame | null): void;
  /** The figure the reader sees, rasterized for the export. */
  makeScene(): Promise<Scene | null>;
}

/**
 * The player of the trace motion. It states order, never time: every step takes the same time. It never starts by
 * itself. Every stage has its text line, listed below the controls, so the picture is not the only carrier of a fact.
 * The position is view state of this component only: it is not in the URL hash or the spec, and a new track
 * (a new `key`) starts again at the first stage.
 */
export function MotionPlayer({ payload, stages, wires, channel, reduced, boxOf, anchorOf, onFrame, makeScene }: MotionPlayerProps) {
  const [pos, setPos] = useState<Position>({ stage: 0, f: 1 });
  const [playing, setPlaying] = useState(false);
  const [speed, setSpeed] = useState<Speed["id"]>("normal");
  const [choice, setChoice] = useState<FormatChoice>("auto");
  const [busy, setBusy] = useState(false);
  const [note, setNote] = useState("");
  const env = useMemo(() => detectEnv(), []);
  const choices = useMemo(() => formatChoices(env), [env]);
  const stepMs = (SPEEDS.find((s) => s.id === speed) ?? SPEEDS[1]).ms;
  const last = stages.length - 1;

  // One animation at a time: the stage that is travelled, when it began, and whether the next step follows.
  const anim = useRef<{ stage: number; t0: number; chain: boolean } | null>(null);
  const raf = useRef(0);
  const stepRef = useRef(stepMs);
  stepRef.current = stepMs;

  const stopLoop = useCallback(() => {
    anim.current = null;
    if (raf.current) cancelAnimationFrame(raf.current);
    raf.current = 0;
  }, []);

  const tick = useCallback(
    (now: number) => {
      raf.current = 0;
      const a = anim.current;
      if (!a) return;
      const ms = stepRef.current;
      const travels = stages[a.stage].travels;
      const u = (now - a.t0) / ms;
      const f = travels ? Math.min(1, u / TRAVEL) : 1;
      setPos({ stage: a.stage, f });
      if (a.chain ? u >= 1 : f >= 1) {
        if (a.chain && a.stage < last) anim.current = { stage: a.stage + 1, t0: now, chain: true };
        else {
          anim.current = null;
          setPlaying(false);
          return;
        }
      }
      raf.current = requestAnimationFrame(tick);
    },
    [stages, last],
  );

  const begin = useCallback(
    (stage: number, chain: boolean, from = 0) => {
      stopLoop();
      const ms = stepRef.current;
      anim.current = { stage, t0: performance.now() - from * TRAVEL * ms, chain };
      raf.current = requestAnimationFrame(tick);
    },
    [stopLoop, tick],
  );

  useEffect(() => stopLoop, [stopLoop]);
  // A change of speed keeps the position: the running step restarts its clock at the same fraction.
  const speedFirst = useRef(true);
  useEffect(() => {
    if (speedFirst.current) {
      speedFirst.current = false;
      return;
    }
    if (anim.current) begin(anim.current.stage, anim.current.chain, pos.f);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [speed]);

  const jump = (stage: number) => {
    stopLoop();
    setPlaying(false);
    setPos({ stage: Math.max(0, Math.min(last, stage)), f: 1 });
  };

  const play = () => {
    if (reduced) return;
    if (playing) {
      stopLoop();
      setPlaying(false);
      return;
    }
    setPlaying(true);
    if (pos.f < 1) begin(pos.stage, true, pos.f);
    else begin(pos.stage >= last ? 0 : pos.stage + 1, true);
  };

  const forward = () => {
    if (pos.stage >= last) return;
    if (reduced) return jump(pos.stage + 1);
    setPlaying(false);
    begin(pos.stage + 1, false);
  };

  const restart = () => {
    stopLoop();
    setPlaying(false);
    setPos({ stage: 0, f: 1 });
  };

  // The markers on the canvas follow the position. They leave when the player closes.
  useEffect(() => {
    const placed = place(stages, pos, wires, anchorOf);
    if (placed.length === 0) return onFrame(null);
    const boxes = pos.f >= 1 ? marked(stages[pos.stage]).flatMap((n) => boxOf(n) ?? []) : [];
    onFrame({ marks: placed.map((p) => ({ x: p.x, y: p.y })), channel, boxes });
  }, [pos, stages, wires, anchorOf, boxOf, channel, onFrame]);
  useEffect(() => () => onFrame(null), [onFrame]);

  const current = stages[pos.stage];
  const lines = motionLines(stages);
  const exportNow = async () => {
    if (busy) return;
    setBusy(true);
    setNote("Writing the file.");
    try {
      const scene = await makeScene();
      if (!scene) throw new Error("There is no figure to record");
      const file = await exportMotion({ scene, stepMs, reduced, choice, env });
      downloadBlob(file.blob, exportFileName({ ...payload, id: `${payload.id}_motion` }, file.ext));
      setNote(`Exported ${file.ext.toUpperCase()}, ${file.frames} frames.`);
    } catch (e) {
      setNote(`Export failed: ${e instanceof Error ? e.message : String(e)}`);
    } finally {
      setBusy(false);
    }
  };

  return (
    <div className="okasa-motion" role="group" aria-label="Trace motion">
      <div className="dn-mo-bar">
        <button type="button" onClick={restart} aria-label="Restart" title="Back to the first step">
          Restart
        </button>
        <button type="button" onClick={() => jump(pos.stage - 1)} disabled={pos.stage <= 0} aria-label="Step back" title="Go to the step before">
          Back
        </button>
        <button
          type="button"
          onClick={play}
          disabled={reduced}
          aria-label={playing ? "Pause" : "Play"}
          aria-pressed={playing}
          title={reduced ? "Off: the system asks for reduced motion. Use Step forward." : playing ? "Pause" : "Play every step in order"}
        >
          {playing ? "Pause" : "Play"}
        </button>
        <button type="button" onClick={forward} disabled={pos.stage >= last} aria-label="Step forward" title="Go to the next step">
          Forward
        </button>
        <span className="dn-mo-speeds" role="group" aria-label="Speed">
          {SPEEDS.map((s) => (
            <button key={s.id} type="button" aria-pressed={speed === s.id} aria-label={`${s.label} speed`} disabled={reduced} onClick={() => setSpeed(s.id)}>
              {s.label}
            </button>
          ))}
        </span>
        <label className="dn-mo-format">
          <span>Format</span>
          <select value={choice} onChange={(e) => setChoice(e.target.value as FormatChoice)} aria-label="Export format">
            {choices.map((c) => (
              <option key={c.id} value={c.id}>
                {c.label}
              </option>
            ))}
          </select>
        </label>
        <button type="button" onClick={() => void exportNow()} disabled={busy} aria-label="Export motion" title="Write the animation to a file">
          Export motion
        </button>
      </div>
      {lines.map((l) => (
        <p key={l} className="dn-mo-line">
          {l}
        </p>
      ))}
      <p className="dn-mo-now" role="status" aria-live="polite">
        <span className="dn-mo-count">{`Step ${pos.stage + 1} of ${stages.length}.`}</span> {stageLine(current, pos.f)}
      </p>
      {note ? (
        <p className="dn-mo-note" role="status">
          {note}
        </p>
      ) : null}
      <details className="dn-mo-all">
        <summary>{`All ${stages.length} steps as text`}</summary>
        <ol className="dn-mo-steps" aria-label="Every step of the track">
          {stages.map((s) => (
            <li key={s.index} aria-current={s.index === pos.stage ? "step" : undefined} className={s.index === pos.stage ? "dn-mo-on" : undefined}>
              {s.text}
            </li>
          ))}
        </ol>
      </details>
    </div>
  );
}
