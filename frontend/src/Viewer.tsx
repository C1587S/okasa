import "@xyflow/react/dist/style.css";
import "./styles.css";
import "./faces.css";
import {
  Background,
  BackgroundVariant,
  MiniMap,
  ReactFlow,
  ReactFlowProvider,
  useReactFlow,
  useStore,
  type EdgeChange,
  type NodeChange,
} from "@xyflow/react";
import { useCallback, useEffect, useLayoutEffect, useMemo, useRef, useState, useSyncExternalStore } from "react";
import { buildExportSvg, downloadBlob, exportFileName, palette as exportPalette, svgToCanvas, svgToPng } from "./export";
import { ARRANGE_HINT, ARRANGE_LABEL, ARRANGE_ORDER, applyDrag, applyPins, boxesFromCenters, forceInput, layoutFromLeaves, membersOf, nextArrange, pinCenters, pinsFromDrag, radialBase, type Drag } from "./arrange";
import { ForceSim } from "./force";
import { RunShape } from "./runbadge";
import { splitError, startWatch, type WatchStatus } from "./watch";
import { applyBands } from "./bands";
import { buildFlow, diffKeep, trackedVisible } from "./flow";
import { linkWires } from "./links";
import { TrackKey } from "./TrackKey";
import { MotionPlayer, type MotionFrame } from "./MotionPlayer";
import { MotionMarker } from "./MotionMarker";
import { stagesOf } from "./motion";
import { frameScale, type Scene } from "./motionexport";
import { hiddenClosure, initialFolds, toggleCollapsed, visibleGraph, withoutHidden, type VisibleGraph } from "./graph";
import { canDownloadView, pageWithState } from "./download";
import { FigureView, figureText } from "./FigureView";
import { Inspector, resolveSelection } from "./Inspector";
import { DEFAULT_SIZE, FREE_BOTTOM, MAX_FIT_ZOOM, contentBeyondBoxes, firstStageViewport, firstViewNotice, fitZoom, layoutBest, layoutStacked, opensFitted, stickyHeaders, startViewport, type Anchor, type LayoutResult, type LayoutStyle, type Size } from "./layout";
import { MenuButton, type MenuItem } from "./Menu";
import { Legend } from "./Legend";
import { neighbour, type Arrow } from "./nav";
import { CollapsedFace, LeafFace, edgeTypes, nodeTypes } from "./nodes";
import { BadgeView, ViewerContext, kindTag, type ViewerContextValue } from "./parts";
import type { Arrange, Detail, Mark } from "./payload";
import { SearchBox } from "./SearchBox";
import { revealCollapsed, type Hit } from "./search";
import type { ViewerStore } from "./store";
import { faceOf, familyOf, themeNames, tokensOf, tokensToCssVars } from "./tokens";
import { Brand } from "./brand";
import { highlight, trackTitle } from "./tracks";
import { modeWord, rowMarks } from "./rowfacts";

const ANIMATION_MS = 220;
/** The help of the Graph and Figure switch, as its tooltip. */
export const SWITCH_HELP = "Graph: interactive, laid out in the browser. Figure: the static figure of this layout, as in a paper.";

function useReducedMotion(): boolean {
  const [reduced, setReduced] = useState(() =>
    typeof window !== "undefined" && typeof window.matchMedia === "function"
      ? window.matchMedia("(prefers-reduced-motion: reduce)").matches
      : false,
  );
  useEffect(() => {
    if (typeof window === "undefined" || typeof window.matchMedia !== "function") return;
    const mq = window.matchMedia("(prefers-reduced-motion: reduce)");
    const on = () => setReduced(mq.matches);
    mq.addEventListener?.("change", on);
    return () => mq.removeEventListener?.("change", on);
  }, []);
  return reduced;
}

interface Measured {
  vg: VisibleGraph;
  face: string;
  sizes: Map<string, Size>;
  /** Centre of each drawn row, from the top of its node. */
  rows: Map<string, Map<string, number>>;
  /** The mark each node's edges attach to (`[data-port]`), from the top left corner of the node. */
  anchors: Map<string, Anchor>;
}
interface Laid {
  vg: VisibleGraph;
  result: LayoutResult;
  direction: "LR" | "TB";
  style: LayoutStyle;
  arrange: Arrange;
  /** The nodes were placed freely (force, radial, or manual from one of them). Frames are not drawn then (critic C4). */
  free: boolean;
}
interface SimState {
  vg: VisibleGraph;
  sizes: Map<string, Size>;
  key: string;
  sim: ForceSim;
  pins: Map<string, { x: number; y: number }>;
}

export { startViewport };

const sameSizes = (a: Map<string, Size>, b: Map<string, Size>) => {
  if (a.size !== b.size) return false;
  for (const [k, v] of a) {
    const o = b.get(k);
    if (!o || o.w !== v.w || o.h !== v.h) return false;
  }
  return true;
};
const sameAnchors = (a: Map<string, Anchor>, b: Map<string, Anchor>) => {
  if (a.size !== b.size) return false;
  for (const [k, v] of a) {
    const o = b.get(k);
    if (!o || Math.abs(o.x - v.x) > 0.5 || Math.abs(o.y - v.y) > 0.5 || Math.abs(o.w - v.w) > 0.5 || Math.abs(o.h - v.h) > 0.5) return false;
  }
  return true;
};

const DIFF_NO_TRACK = "No track in a diff: both dim the other steps.";

const HELP: [string, string][] = [
  ["Tab", "Move through the toolbar, then through nodes and groups in flow order"],
  ["Arrow keys", "On a node: go to the nearest neighbour along the edges"],
  ["Enter", "Select a node. Open or close a group"],
  ["Space", "Open or close a group"],
  ["Esc", "Close every track, then clear the selection"],
  ["/  or  Ctrl+K", "Search"],
  ["f", "Fit the view"],
  ["g", "Switch between the graph and the static figure (when the page has one)"],
  ["l", "Show or hide the legend"],
  ["i", "Show or hide the inspector"],
  ["d", "Switch the direction of flow"],
  ["a", "Switch the arrangement: layered, force, radial, manual"],
  ["Alt + arrows", "On a node: move it by 10 units (with Shift, 40). It stays where you put it"],
  ["u  or  Shift+U", "Release the pin of the selected node or group, or of every node"],
  ["t", "Switch the theme"],
  ["w", "Animated flow on the edges, on or off. Never under reduced motion"],
  ["m", "On a selected node: next mark, 1 to 4, then none. Marks are view only"],
  ["n", "Write a note on the selection, in the inspector"],
  ["h  or  Shift+H", "Hide the selected node and every node downstream of it, or show every hidden node"],
  ["c", "Canvas mode: the viewer fills the window, with the overview map. Esc leaves it"],
  ["k", "Open the list of tracks. Click a row or a dimension to track it, up to four at once"],
  ["?", "Show or hide this list"],
];

function ViewerInner({ store }: { store: ViewerStore }) {
  const state = useSyncExternalStore(store.subscribe, store.getSnapshot);
  const payload = store.payload;
  const rf = useReactFlow();
  const reduced = useReducedMotion();
  const rootRef = useRef<HTMLDivElement>(null);
  const measureRef = useRef<HTMLDivElement>(null);
  const searchRef = useRef<HTMLInputElement>(null);
  const [measured, setMeasured] = useState<Measured | null>(null);
  const [base, setBase] = useState<Laid | null>(null);
  const [drag, setDrag] = useState<Drag | null>(null);
  const dragRef = useRef<Drag | null>(null);
  const dragFrame = useRef(0);
  const simRef = useRef<SimState | null>(null);
  const simRunning = useRef(false);
  const snapRef = useRef<Laid | null>(null);
  const lastArrange = useRef(state.arrange);
  const [animating, setAnimating] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [tick, setTick] = useState(0);
  const [helpOpen, setHelpOpen] = useState(false);
  const [hint, setHint] = useState<string | null>(null);
  const [live, setLive] = useState("");
  const [rootW, setRootW] = useState(0);
  const [openMenu, setOpenMenu] = useState<"view" | "arrange" | "export" | "tracks" | null>(null);
  const [mapOpen, setMapOpen] = useState(false);
  // Canvas mode: the viewer fills the window and shows the overview map. Not part of the view state.
  const [full, setFull] = useState(false);
  // Animated flow on the edges. Off by default, never under reduced motion. Not part of the view state.
  const [animateFlow, setAnimateFlow] = useState(false);
  const zoomNow = useStore((st) => st.transform[2]);
  const tf = useStore((st) => st.transform);
  const [exporting, setExporting] = useState(false);
  const figureControls = useRef<{ fit(): void; zoomIn(): void; zoomOut(): void } | null>(null);
  const degenerate = useRef(false);
  const first = useRef(true);
  const fitNext = useRef(false);
  const pendingFit = useRef<"first" | "fit" | "arrange" | null>(null);
  const pendingCenter = useRef<string | null>(null);
  const lastDirection = useRef(state.direction);

  // The base layout of the arrangement, then the pins of the reader, then a drag in progress.
  // Layer bands move each node along the band axis only. They apply to the layered arrangement, before the pins.
  const hasLevels = (payload.levels ?? []).length > 0;
  const banded = useMemo(
    () => (base && state.layers && hasLevels && !base.free && base.arrange === "layered" ? applyBands(payload, base.vg, base.result, base.direction === "TB", base.result.anchors) : null),
    [base, state.layers, hasLevels, payload],
  );
  const committed = useMemo<Laid | null>(() => {
    if (!base) return null;
    const start = banded ? { ...base, result: banded.result } : base;
    const result = applyPins(start.vg, start.result, state.positions);
    return result === start.result ? start : { ...start, result };
  }, [base, banded, state.positions]);
  const laid = useMemo<Laid | null>(() => {
    if (!committed) return null;
    if (!drag) return committed;
    return { ...committed, result: applyDrag(committed.vg, committed.result, drag) };
  }, [committed, drag]);

  const tokens = tokensOf(payload, state.theme);
  const cssVars = useMemo(() => tokensToCssVars(tokens), [tokens]);
  // The theme decides the face, unless the state fixed one.
  const face = faceOf(tokens, state.face);
  const detail: Detail = state.detail ?? payload.options?.detail ?? "full";
  // `--watch` writes the page: poll the sidecar, show its status line, reload when the page is rewritten.
  const [watchStatus, setWatchStatus] = useState<WatchStatus | null>(null);
  const watching = payload.watch === true;
  useEffect(() => {
    if (!watching) return;
    return startWatch({ onStatus: setWatchStatus });
  }, [watching]);
  const packs = payload.packs ?? [];
  const icons = state.icons ?? (packs.some((p) => p.id === payload.options?.icons) ? (payload.options?.icons ?? null) : null);
  const themes = useMemo(() => themeNames(payload), [payload]);
  // A diff figure shows no track: both dim everything else, so the dimming would mean two things.
  const diffOn = !!payload.diff;
  const hl = useMemo(() => (diffOn ? null : highlight(payload, state.tracks)), [payload, state.tracks, diffOn]);
  const marksOfRows = useMemo(() => rowMarks(payload), [payload]);
  // Hidden nodes, each with every node downstream of it, are left out of the canvas. Search and the inspector still know them.
  const hiddenSet = useMemo(() => hiddenClosure(payload, state.hidden), [payload, state.hidden]);
  const shown = useMemo(() => withoutHidden(payload, hiddenSet), [payload, hiddenSet]);
  // A flow of more than 30 nodes opens with each one_of folded to its chosen or first member (canvas part C). The reader
  // unfolds one with its "1 of n" mark. Not part of the view state: a state that fixes the collapsed set folds nothing.
  const [unfolded, setUnfolded] = useState<string[]>([]);
  const folded = useMemo(() => initialFolds(payload, store.explicitCollapsed).filter((id) => !unfolded.includes(id)), [payload, store.explicitCollapsed, unfolded]);
  // The schema and terminal faces draw one wire per group, as the static figure: one edge to the frame of a one_of when
  // all its members take the same input (canvas part C, item 10). Only where frames are drawn.
  const oneWire = (face === "table" || face === "tui") && state.arrange === "layered";
  const vg = useMemo(() => visibleGraph(shown, state.collapsed, { folded, groupInputs: oneWire }), [shown, state.collapsed, folded, oneWire]);
  // Unknown width (0, as in a test) counts as wide.
  const narrow = rootW > 0 && rootW < 760;
  const vertical = (laid?.direction ?? state.direction) === "TB";
  // A page that carries a static figure offers a second view. The figure is read-only: no search, trace, collapse, face style or direction.
  const hasFigure = !!payload.figure && !!figureText(payload, state.theme);
  const inFigure = hasFigure && state.ui.view === "figure";
  const graphOnly = "Only in the graph view";
  const knownIds = useMemo(() => new Set([...(payload.nodes ?? []).map((n) => n.id), ...(payload.groups ?? []).map((g) => g.id)]), [payload]);

  const announce = useCallback((m: string) => setLive((prev) => (prev === m ? `${m}\u200b` : m)), []);

  const ctx = useMemo<ViewerContextValue>(
    () => ({
      payload,
      themeName: state.theme,
      tokens,
      face,
      detail,
      icons,
      vertical,
      tracks: state.tracks,
      toggleTrack: (id) => {
        if (payload.diff) return announce("A diff figure shows no track");
        if (!store.toggleTrack(id)) announce(store.getSnapshot().tracks.length >= 4 ? "At most four tracks. Close one first." : "This flow has no such track.");
      },
      marks: state.marks,
      notes: state.notes,
      hl,
      rowMarkOf: (id) => marksOfRows.get(id),
      selected: state.selected,
      foldOf: (id) => vg.folds?.get(id),
      unfold: (id) => {
        setUnfolded((u) => (u.includes(id) ? u : [...u, id]));
        announce(`Every member of ${id} is shown`);
      },
      toggleGroup: (id) => store.setState({ collapsed: toggleCollapsed(store.getSnapshot().collapsed, id), selected: id }),
      select: (id) => store.setState({ selected: id }),
      edit: {
        mark: (id, m) => {
          const next = { ...store.getSnapshot().marks };
          if (m) next[id] = m;
          else delete next[id];
          store.setState({ marks: next });
          announce(m ? `Mark ${m.slice(1)} on ${id}` : `No mark on ${id}`);
        },
        note: (id, text) => {
          const next = { ...store.getSnapshot().notes };
          if (text) next[id] = text.slice(0, 1000);
          else delete next[id];
          if (Object.keys(next).length > 500) return announce("At most 500 notes. Remove one first.");
          store.setState({ notes: next });
        },
        hide: (id) => {
          const cur = store.getSnapshot();
          if (cur.hidden.includes(id)) return;
          store.setState({ hidden: [...cur.hidden, id], selected: cur.selected === id ? null : cur.selected });
          announce(`Hid ${id} and every node downstream of it`);
        },
      },
      announce,
    }),
    [payload, state.theme, tokens, face, detail, icons, vertical, state.tracks, state.marks, state.notes, hl, marksOfRows, state.selected, store, announce, vg],
  );

  // A narrow container (a notebook cell) shows the inspector as a drawer. It starts closed and opens on a selection.
  const narrowInit = useRef(false);
  useEffect(() => {
    if (!narrow || narrowInit.current) return;
    narrowInit.current = true;
    if (!store.uiFromHash && store.getSnapshot().ui.inspector) store.setUi({ inspector: false });
  }, [narrow, store]);
  useEffect(() => {
    if (narrow && state.selected && narrowInit.current) store.setUi({ inspector: true });
  }, [narrow, state.selected, store]);

  // 1. Measure the faces in the DOM.
  const measure = useCallback(() => {
    const host = measureRef.current;
    if (!host) return;
    const sizes = new Map<string, Size>();
    let zero = 0;
    const rows = new Map<string, Map<string, number>>();
    const anchors = new Map<string, Anchor>();
    host.querySelectorAll<HTMLElement>("[data-measure-id]").forEach((el) => {
      const w = el.offsetWidth;
      const h = el.offsetHeight;
      if (w === 0 || h === 0) zero++;
      const id = el.dataset.measureId ?? "";
      sizes.set(id, { w: w || DEFAULT_SIZE.w, h: h || DEFAULT_SIZE.h });
      // Where each drawn row sits, so a tracked link meets its row port.
      const box = el.getBoundingClientRect();
      const top = box.top;
      const at = new Map<string, number>();
      el.querySelectorAll<HTMLElement>("[data-row]").forEach((r) => {
        const b = r.getBoundingClientRect();
        if (b.height > 0) at.set(r.dataset.row ?? "", b.top - top + b.height / 2);
      });
      if (at.size > 0) rows.set(id, at);
      // The mark the edges attach to: the pill, the header, the title rule or the formula. Never the caption.
      const port = el.querySelector<HTMLElement>("[data-port]");
      const pb = port?.getBoundingClientRect();
      if (pb && pb.height > 0 && pb.width > 0) anchors.set(id, { x: pb.left - box.left, y: pb.top - top, w: pb.width, h: pb.height });
    });
    degenerate.current = sizes.size > 0 && zero === sizes.size;
    const look = `${face}:${detail}:${icons ?? ""}`;
    setMeasured((prev) => (prev && prev.vg === vg && prev.face === look && sameSizes(prev.sizes, sizes) && sameAnchors(prev.anchors, anchors) ? prev : { vg, face: look, sizes, rows, anchors }));
  }, [vg, face, detail, icons]);
  const measureNow = useRef(measure);
  measureNow.current = measure;
  useLayoutEffect(() => {
    measure();
  }, [measure, tick]);

  // A face may change size after its first layout (a shape adds padding). Measure again then.
  useEffect(() => {
    const host = measureRef.current;
    if (!host || typeof ResizeObserver === "undefined") return;
    const ro = new ResizeObserver(() => measureNow.current());
    host.querySelectorAll("[data-measure-id]").forEach((e) => ro.observe(e));
    return () => ro.disconnect();
  }, [vg, face, detail, icons]);

  // The container may be hidden at first (for example a collapsed notebook cell). Measure again when it shows.
  useEffect(() => {
    const el = rootRef.current;
    if (!el || typeof ResizeObserver === "undefined") return;
    const ro = new ResizeObserver(() => {
      setRootW(el.offsetWidth);
      if (degenerate.current && el.offsetWidth > 0) setTick((t) => t + 1);
    });
    ro.observe(el);
    setRootW(el.offsetWidth);
    return () => ro.disconnect();
  }, []);

  // 2. Lay out. Layered: ELK, which tries the layout styles. Radial: ELK radial. Force: d3-force. Manual: the layout on screen when the reader switched.
  const canvasSize = useCallback((): { w: number; h: number } => {
    const c = rootRef.current?.querySelector<HTMLElement>(".okasa-canvas");
    return { w: c?.clientWidth || 900, h: c?.clientHeight || 600 };
  }, []);
  useEffect(() => {
    // Manual starts from what was on screen. A forced or radial layout counts too.
    if (committed && state.arrange !== "manual" && committed.arrange === state.arrange) snapRef.current = committed;
  }, [committed, state.arrange]);

  useEffect(() => {
    if (!measured || measured.vg !== vg) return;
    if (state.arrange === "force") return;
    let cancelled = false;
    const sizes = measured.sizes;
    const snap = snapRef.current;
    const done = (result: LayoutResult, direction: "LR" | "TB", style: LayoutStyle, free = state.arrange === "radial") => {
      if (cancelled) return;
      setError(null);
      if (!first.current && !reduced) setAnimating(true);
      setBase({ vg, result, direction, style, arrange: state.arrange, free });
    };
    if (state.arrange === "manual" && snap && snap.vg === vg && snap.direction === state.direction) {
      done(snap.result, snap.direction, snap.style, snap.free);
      return;
    }
    const anchors = measured.anchors.size > 0 ? measured.anchors : undefined;
    const plain = () =>
      layoutBest(vg, sizes, {
        direction: state.direction,
        // The page opens in the direction of the payload. Only the reader changes it.
        forced: true,
        canvas: canvasSize(),
        tryStyles: (payload.nodes ?? []).length <= 250,
        order: new Map((payload.nodes ?? []).map((n, i) => [n.id, i])),
        anchors,
      }).then((best) => ({ result: best.result, direction: best.direction, style: best.style }));
    // A flow with stages stacks them top to bottom, each left to right inside, as the static figure (canvas part C).
    const stacked = () =>
      layoutStacked(vg, sizes, { canvas: canvasSize(), anchors, specOrder: new Map((payload.groups ?? []).map((g, i) => [g.id, i])) }).then((result) =>
        result ? { result, direction: "LR" as const, style: "stacked" as LayoutStyle } : plain(),
      );
    const run: Promise<{ result: LayoutResult; direction: "LR" | "TB"; style: LayoutStyle }> =
      state.arrange === "radial"
        ? radialBase(vg, sizes, anchors).then((result) => ({ result, direction: state.direction, style: "flow" as LayoutStyle }))
        : state.direction === "LR"
          ? stacked()
          : plain();
    run
      .then((r) => done(r.result, r.direction, r.style))
      .catch((e: unknown) => {
        if (!cancelled) setError(e instanceof Error ? e.message : String(e));
      });
    return () => {
      cancelled = true;
    };
  }, [measured, vg, state.direction, state.directionChosen, state.arrange, reduced, canvasSize, payload]);

  // Force. The simulation runs for a fixed number of ticks, so one seed gives one layout. With reduced motion, or frozen,
  // it runs to rest at once and the first paint is the result. Otherwise it is shown while it runs.
  useEffect(() => {
    if (state.arrange !== "force" || !measured || measured.vg !== vg) return;
    const sizes = measured.sizes;
    const params = state.force;
    const key = JSON.stringify([params.seed, params.charge, params.link, params.collide, state.direction]);
    const pins = pinCenters(vg, sizes, state.positions);
    let ref = simRef.current;
    let changed = false;
    let fresh = false;
    if (!ref || ref.vg !== vg || ref.sizes !== sizes || ref.key !== key) {
      ref = simRef.current = { vg, sizes, key, sim: new ForceSim({ ...forceInput(vg, sizes, params, state.direction), pins }), pins };
      changed = true;
      fresh = true;
    } else {
      for (const [id, c] of pins) {
        const was = ref.pins.get(id);
        if (!was || Math.abs(was.x - c.x) > 0.01 || Math.abs(was.y - c.y) > 0.01) {
          ref.sim.pin(id, c.x, c.y);
          changed = true;
        }
      }
      for (const id of ref.pins.keys()) {
        if (!pins.has(id)) {
          ref.sim.unpin(id);
          changed = true;
        }
      }
      ref.pins = pins;
      if (changed && !params.frozen) ref.sim.reheat(0.3);
    }
    const { sim } = ref;
    const anchors = measured.anchors.size > 0 ? measured.anchors : undefined;
    const publish = () => {
      setError(null);
      setBase({ vg, result: layoutFromLeaves(vg, boxesFromCenters(vg, sizes, sim.centers()), anchors), direction: state.direction, style: "flow", arrange: "force", free: true });
    };
    const finish = () => {
      simRunning.current = false;
      sim.relax();
      pendingFit.current = pendingFit.current ?? "arrange";
      publish();
    };
    if (reduced || params.frozen) {
      // A frozen simulation settles once, when it is new. After that it does not run again.
      if (fresh || (!params.frozen && changed)) sim.settle();
      if (fresh || changed || !base || base.arrange !== "force") finish();
      return;
    }
    if (sim.rested) {
      if (changed || !base || base.arrange !== "force") finish();
      return;
    }
    let raf = 0;
    simRunning.current = true;
    const step = () => {
      // One tick at a time, so the rest layout is the same as the one that settle() makes.
      for (let i = 0; i < 4 && !sim.rested; i++) sim.tick(1);
      if (sim.rested) {
        finish();
        return;
      }
      publish();
      raf = requestAnimationFrame(step);
    };
    raf = requestAnimationFrame(step);
    return () => {
      cancelAnimationFrame(raf);
      simRunning.current = false;
    };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [measured, vg, state.arrange, state.force, state.positions, state.direction, reduced]);

  useEffect(() => {
    if (!animating) return;
    const t = setTimeout(() => setAnimating(false), ANIMATION_MS + 40);
    return () => clearTimeout(t);
  }, [animating, laid]);

  // 3. The React Flow model.
  const info = useMemo(() => (laid && hl ? trackedVisible(laid.vg, hl) : null), [laid, hl]);
  const rowsAt = measured?.rows;
  const wires = useMemo(
    () =>
      laid
        ? linkWires({ payload, vg: laid.vg, layout: laid.result, hl, face, detail, vertical: laid.direction === "TB", rowY: (n, r) => rowsAt?.get(n)?.get(r), layered: laid.arrange === "layered" })
        : [],
    [payload, laid, hl, face, detail, rowsAt],
  );
  const pinnedIds = useMemo(() => new Set(Object.keys(state.positions)), [state.positions]);

  // Trace motion (view state of this component, never in the hash or the spec). It plays one open track from its
  // `link_order`. Another track, or none, closes it and starts again.
  const motionTrack = hl && hl.channels.length === 1 ? hl.channels[0] : null;
  const motionStages = useMemo(() => (motionTrack ? stagesOf(payload, motionTrack.track) : null), [payload, motionTrack]);
  const [motionOpen, setMotionOpen] = useState(false);
  const [motionFrame, setMotionFrame] = useState<MotionFrame | null>(null);
  const motionId = motionTrack?.track.id ?? null;
  useEffect(() => setMotionOpen(false), [motionId]);
  const motionBox = useCallback(
    (node: string) => {
      const b = laid?.result.abs.get(laid.vg.represent.get(node) ?? node);
      return b ? { x: b.x, y: b.y, w: b.w, h: b.h } : undefined;
    },
    [laid],
  );
  const motionAnchor = useCallback(
    (node: string) => {
      const b = motionBox(node);
      if (!b) return undefined;
      return laid?.direction === "TB" ? { x: b.x + b.w / 2, y: b.y } : { x: b.x, y: b.y + Math.min(b.h / 2, 24) };
    },
    [motionBox, laid],
  );
  // The camera follows the markers from stage to stage: it moves only when the nodes of a stage are out of view.
  useEffect(() => {
    const boxes = motionFrame?.boxes ?? [];
    const c = rootRef.current?.querySelector<HTMLElement>(".okasa-canvas");
    const x0 = Math.min(...boxes.map((b) => b.x));
    const y0 = Math.min(...boxes.map((b) => b.y));
    const box = boxes.length ? { x: x0, y: y0, w: Math.max(...boxes.map((b) => b.x + b.w)) - x0, h: Math.max(...boxes.map((b) => b.y + b.h)) - y0 } : null;
    if (!motionOpen || !box || !c || c.clientWidth === 0) return;
    const v = rf.getViewport();
    const left = box.x * v.zoom + v.x;
    const top = box.y * v.zoom + v.y;
    const inside = left >= 0 && top >= 0 && left + box.w * v.zoom <= c.clientWidth && top + box.h * v.zoom <= c.clientHeight;
    if (!inside) void rf.setCenter(box.x + box.w / 2, box.y + box.h / 2, { zoom: v.zoom, duration: reduced ? 0 : 300 });
  }, [motionFrame, motionOpen, rf, reduced]);
  const makeScene = useCallback(async (): Promise<Scene | null> => {
    if (!laid || !motionTrack || !motionStages) return null;
    const out = buildExportSvg({ payload, vg: laid.vg, layout: laid.result, themeName: state.theme, root: rootRef.current, emph: info, frames: !laid.free, bands: banded?.bands ?? null, detail });
    const canvas = await svgToCanvas(out.svg, out.width, out.height, frameScale(out.width, out.height));
    return {
      base: canvas,
      width: canvas.width,
      height: canvas.height,
      k: canvas.width / out.width,
      origin: out.origin,
      palette: exportPalette(payload.themes?.[state.theme]),
      title: payload.title,
      channel: motionTrack.n,
      stages: motionStages,
      wires,
      boxOf: motionBox,
      anchorOf: motionAnchor,
    };
  }, [laid, motionTrack, motionStages, payload, state.theme, info, banded, detail, wires, motionBox, motionAnchor]);
  const flow = useMemo(
    () =>
      laid
        ? buildFlow(laid.vg, laid.result, state.selected, laid.direction === "TB", null, true, pinnedIds, {
            hl,
            wires,
            marks: state.marks,
            notes: state.notes,
            animate: animateFlow && !reduced,
            frames: !laid.free,
            bands: banded?.bands,
            diffKeep: diffOn ? diffKeep(payload, laid.vg) : null,
          })
        : { nodes: [], edges: [] },
    [laid, state.selected, pinnedIds, hl, wires, state.marks, state.notes, animateFlow, reduced, banded, diffOn, payload],
  );

  const laidRef = useRef(laid);
  laidRef.current = laid;
  const flowRef = useRef(flow);
  flowRef.current = flow;

  // 4. Viewport. The first view must be readable: fit when the fit zoom is at least 0.7,
  // else open at 0.8 on the start of the flow. A saved viewport wins.
  useEffect(() => {
    if (!laid) return;
    const directionChanged = lastDirection.current !== laid.direction;
    lastDirection.current = laid.direction;
    const arrangeChanged = lastArrange.current !== laid.arrange;
    lastArrange.current = laid.arrange;
    if (first.current) pendingFit.current = "first";
    else if (directionChanged || fitNext.current) pendingFit.current = "fit";
    // A new arrangement keeps the selection in the middle of the view.
    else if (arrangeChanged) pendingFit.current = "arrange";
    fitNext.current = false;
    first.current = false;
  }, [laid]);
  useEffect(() => {
    const mode = pendingFit.current;
    if (!mode || flow.nodes.length === 0) return;
    const id = setTimeout(() => {
      // A simulation that still runs moves everything. The view waits for its rest.
      if (mode === "arrange" && simRunning.current) return;
      pendingFit.current = null;
      if (mode === "arrange") {
        const sel = store.getSnapshot().selected;
        const rep = sel && laid ? laid.vg.represent.get(sel) : undefined;
        const box = rep && laid ? laid.result.abs.get(rep) : undefined;
        if (box) void rf.setCenter(box.x + box.w / 2, box.y + box.h / 2, { zoom: rf.getZoom(), duration: reduced ? 0 : 200 });
        else doFitRef.current(reduced ? 0 : 200);
        return;
      }
      if (mode === "first" && state.viewport) {
        void rf.setViewport(state.viewport, { duration: 0 });
        return;
      }
      // A selection restored from the URL or the widget must be in view.
      const bringSelectedIntoView = () => {
        const sel = store.getSnapshot().selected;
        const rep = sel && laid ? laid.vg.represent.get(sel) : undefined;
        const box = rep && laid ? laid.result.abs.get(rep) : undefined;
        if (!box) return;
        const v = rf.getViewport();
        const c = canvasSize();
        const x0 = box.x * v.zoom + v.x;
        const y0 = box.y * v.zoom + v.y;
        if (x0 < 0 || y0 < 0 || x0 + box.w * v.zoom > c.w || y0 + box.h * v.zoom > c.h - FREE_BOTTOM) {
          void rf.setCenter(box.x + box.w / 2, box.y + box.h / 2, { zoom: v.zoom, duration: 0 });
        }
      };
      const dur = mode === "first" || reduced ? 0 : 200;
      if (mode === "first" && laid) {
        // The first view reads (canvas part C): it opens fitted when the fitted body text is at least the smallest text
        // of the theme. Else it opens at 100 % on the top left of the first stage. `f` fits everything.
        const n = payload.nodes!.length;
        const z = fitZoom(laid.result, canvasSize());
        const count = `${n} ${n === 1 ? "node" : "nodes"}`;
        if (opensFitted(z, tokens?.min_size)) {
          doFitRef.current(dur);
          setHint(`${count}, all in view.`);
        } else {
          void rf.setViewport(firstStageViewport(laid.vg, laid.result), { duration: 0 });
          // Without frames (force, radial) a stage is not a place on the canvas: the notice names the start of the flow.
          setHint(laid.free ? "the start of the flow in view at 100 %. f fits all" : firstViewNotice(laid.vg, laid.result));
        }
        setTimeout(bringSelectedIntoView, 30);
      } else doFitRef.current(dur);
    }, 20);
    return () => clearTimeout(id);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [flow]);

  // A viewport set from outside moves the canvas.
  useEffect(() => {
    const v = state.viewport;
    if (!v || first.current) return;
    const cur = rf.getViewport();
    if (Math.abs(cur.x - v.x) > 0.5 || Math.abs(cur.y - v.y) > 0.5 || Math.abs(cur.zoom - v.zoom) > 0.001) {
      void rf.setViewport(v, { duration: 0 });
      // The notice of the first view no longer says what is in view.
      setHint(null);
    }
  }, [state.viewport, rf]);

  // The hint goes away on the first interaction.
  useEffect(() => {
    if (!hint) return;
    const root = rootRef.current;
    if (!root) return;
    const off = () => setHint(null);
    const events = ["pointerdown", "wheel", "keydown"] as const;
    const t = setTimeout(() => events.forEach((e) => root.addEventListener(e, off, { once: true })), 300);
    return () => {
      clearTimeout(t);
      events.forEach((e) => root.removeEventListener(e, off));
    };
  }, [hint]);

  // Centre on a node after search. Waits for the layout when groups had to open.
  const centerOn = useCallback(
    (id: string) => {
      const l = laid;
      const rep = l?.vg.represent.get(id);
      const box = l && rep === id ? l.result.abs.get(id) : undefined;
      if (box) {
        const z = Math.max(rf.getZoom(), 0.9);
        void rf.setCenter(box.x + box.w / 2, box.y + box.h / 2, { zoom: z, duration: reduced ? 0 : 200 });
        pendingCenter.current = null;
      } else {
        pendingCenter.current = id;
      }
    },
    [laid, rf, reduced],
  );
  useEffect(() => {
    const id = pendingCenter.current;
    if (!id || !laid) return;
    const box = laid.vg.represent.get(id) === id ? laid.result.abs.get(id) : undefined;
    if (!box) return;
    pendingCenter.current = null;
    const t = setTimeout(() => void rf.setCenter(box.x + box.w / 2, box.y + box.h / 2, { zoom: Math.max(rf.getZoom(), 0.9), duration: reduced ? 0 : 200 }), 30);
    return () => clearTimeout(t);
  }, [laid, rf, reduced]);

  // Selection by keyboard pans to the node: a node that gets focus from a key and lies outside the view moves into it.
  const keyed = useRef(false);
  useEffect(() => {
    const root = rootRef.current;
    if (!root) return;
    const onKey = () => {
      keyed.current = true;
    };
    const onPointer = () => {
      keyed.current = false;
    };
    const onFocus = (e: FocusEvent) => {
      const t = e.target as HTMLElement | null;
      if (!keyed.current || !t?.classList?.contains("react-flow__node")) return;
      const id = t.dataset.id;
      const l = laidRef.current;
      const box = id && l ? l.result.abs.get(id) : undefined;
      if (!box) return;
      const v = rf.getViewport();
      const c = canvasSize();
      const x0 = box.x * v.zoom + v.x;
      const y0 = box.y * v.zoom + v.y;
      if (x0 < 0 || y0 < 0 || x0 + box.w * v.zoom > c.w || y0 + box.h * v.zoom > c.h - FREE_BOTTOM) {
        void rf.setCenter(box.x + box.w / 2, box.y + box.h / 2, { zoom: Math.max(v.zoom, 0.6), duration: reducedRef.current ? 0 : 160 });
      }
    };
    root.addEventListener("keydown", onKey, true);
    root.addEventListener("pointerdown", onPointer, true);
    root.addEventListener("focusin", onFocus);
    return () => {
      root.removeEventListener("keydown", onKey, true);
      root.removeEventListener("pointerdown", onPointer, true);
      root.removeEventListener("focusin", onFocus);
    };
  }, [rf, canvasSize]);

  // At narrow widths the inspector is a drawer. A selected node moves into the area the drawer leaves free.
  useEffect(() => {
    if (!narrow || !state.selected || !laid) return;
    const rep = laid.vg.represent.get(state.selected);
    const box = rep ? laid.result.abs.get(rep) : undefined;
    if (!box) return;
    const c = canvasSize();
    const drawer = Math.min(340, c.w * 0.88);
    const zoom = rf.getZoom();
    const t = setTimeout(() => {
      void rf.setViewport({ x: (c.w - drawer) / 2 - (box.x + box.w / 2) * zoom, y: (c.h - FREE_BOTTOM) / 2 - (box.y + box.h / 2) * zoom, zoom }, { duration: reduced ? 0 : 200 });
    }, 60);
    return () => clearTimeout(t);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [state.selected, narrow, laid]);

  // The canvas changes size when the legend docks or undocks. Fit again.
  const legendSeen = useRef(state.ui.legend);
  useEffect(() => {
    if (legendSeen.current === state.ui.legend) return;
    legendSeen.current = state.ui.legend;
    if (narrow) return;
    const t = setTimeout(() => doFitRef.current(), 80);
    return () => clearTimeout(t);
  }, [state.ui.legend, narrow]);

  const pickHit = useCallback(
    (h: Hit) => {
      if (h.type === "dim") {
        ctx.toggleTrack(`dim:${h.id}`);
        return;
      }
      const collapsed = revealCollapsed(payload, store.getSnapshot().collapsed, h.id);
      // A member behind a folded group unfolds it.
      const rep = vg.represent.get(h.id);
      if (rep && rep !== h.id && vg.folds?.has(rep)) setUnfolded((u) => [...u, rep]);
      store.setState({ collapsed, selected: h.id });
      centerOn(h.id);
    },
    [store, payload, centerOn, ctx, vg],
  );

  const committedRef = useRef(committed);
  committedRef.current = committed;
  const onNodesChange = useCallback(
    (changes: NodeChange[]) => {
      for (const c of changes) {
        if (c.type === "select" && c.selected) store.setState({ selected: c.id });
        if (c.type === "position" && c.position && c.dragging !== false && !c.id.endsWith("::head")) {
          // React Flow reports the position inside the parent. The pin is on the canvas. Without frames there is no parent.
          const l = committedRef.current;
          if (!l) continue;
          const parent = l.free ? null : l.vg.parentOf.get(c.id);
          const pb = parent ? l.result.abs.get(parent) : undefined;
          dragRef.current = { id: c.id, at: [c.position.x + (pb?.x ?? 0), c.position.y + (pb?.y ?? 0)] };
          if (!dragFrame.current) {
            dragFrame.current = requestAnimationFrame(() => {
              dragFrame.current = 0;
              setDrag(dragRef.current);
            });
          }
        }
      }
    },
    [store],
  );
  // The drop. The node, or every member of a dragged group, is pinned where it lies.
  const commitDrag = useCallback(() => {
    const d = dragRef.current;
    dragRef.current = null;
    cancelAnimationFrame(dragFrame.current);
    dragFrame.current = 0;
    const l = committedRef.current;
    const was = d && l ? l.result.abs.get(d.id) : undefined;
    if (d && l && was && Math.hypot(d.at[0] - was.x, d.at[1] - was.y) >= 2) {
      store.setState({ positions: { ...store.getSnapshot().positions, ...pinsFromDrag(l.vg, l.result, d) } });
    }
    setDrag(null);
  }, [store]);
  // Pins are released for one node or group, or for every node.
  const release = useCallback(
    (id: string | null) => {
      const l = committedRef.current;
      const pos = store.getSnapshot().positions;
      if (id === null) {
        if (Object.keys(pos).length === 0) return announce("No node is pinned");
        store.setState({ positions: null });
        return announce("Released every pinned node");
      }
      const targets = l ? (membersOf(l.vg).get(id) ?? [l.vg.represent.get(id) ?? id]) : [id];
      const next = { ...pos };
      let n = 0;
      for (const t of targets) {
        if (t in next) {
          delete next[t];
          n++;
        }
      }
      if (n === 0) return announce("That node is not pinned");
      store.setState({ positions: next });
      announce(n === 1 ? "Released one pinned node" : `Released ${n} pinned nodes`);
    },
    [store, announce],
  );
  const nudge = useCallback(
    (id: string, dx: number, dy: number) => {
      const l = committedRef.current;
      const box = l?.result.abs.get(id);
      if (!l || !box) return;
      store.setState({ positions: { ...store.getSnapshot().positions, ...pinsFromDrag(l.vg, l.result, { id, at: [box.x + dx, box.y + dy] }) } });
    },
    [store],
  );
  const onEdgesChange = useCallback(
    (changes: EdgeChange[]) => {
      for (const c of changes) {
        if (c.type === "select" && c.selected) {
          // A tracked wire selects the edge its links cross.
          const wire = c.id.startsWith("link:") ? flowRef.current.edges.find((e) => e.id === c.id) : undefined;
          if (wire) {
            store.setState({ selected: (wire.data as { edgeKey?: string } | undefined)?.edgeKey ?? null });
            continue;
          }
          const ve = laid?.vg.edges.find((e) => e.key === c.id);
          store.setState({ selected: ve ? ve.keys[0] : c.id });
        }
      }
    },
    [store, laid],
  );

  // Fit everything inside the free area: the canvas has no panel over it. The attribution band stays clear.
  const doFit = useCallback(
    (duration?: number) => void rf.fitView({ padding: { top: "24px", left: "24px", right: "24px", bottom: `${24 + FREE_BOTTOM}px` }, duration: duration ?? (reduced ? 0 : 200), maxZoom: MAX_FIT_ZOOM }),
    [rf, reduced],
  );
  const doFitRef = useRef(doFit);
  doFitRef.current = doFit;
  const groupIds = useMemo(() => (payload.groups ?? []).filter((g) => (g.members ?? []).length > 0).map((g) => g.id), [payload]);
  const collapseAll = () => {
    fitNext.current = true;
    store.setState({ collapsed: groupIds });
  };
  const expandAll = () => {
    fitNext.current = true;
    store.setState({ collapsed: [] });
  };

  const cycleArrange = () => {
    const next = nextArrange(store.getSnapshot().arrange);
    store.setState({ arrange: next });
    announce(`Arrangement: ${ARRANGE_LABEL[next]}`);
  };
  const cycleRef = useRef(cycleArrange);
  cycleRef.current = cycleArrange;

  // Keyboard. One handler on the document. It acts when focus is in the viewer, or on the page body when the page holds one viewer.
  // Fit everything: one action, the key f or the Fit button. The notice of the first view goes.
  const fitAll = () => {
    setHint(null);
    doFitRef.current();
  };
  const latest = useRef({ state, laid, doFit: fitAll, payload, groupIds, hasFigure, inFigure, release, nudge });
  latest.current = { state, laid, doFit: fitAll, payload, groupIds, hasFigure, inFigure, release, nudge };
  useEffect(() => {
    const root = rootRef.current;
    if (!root) return;
    const onKey = (e: KeyboardEvent) => {
      const t = e.target as HTMLElement | null;
      const inside = !!t && root.contains(t);
      const bodyFocus = t === document.body || t === document.documentElement;
      if (!inside && !(bodyFocus && document.querySelectorAll(".okasa-root").length === 1)) return;
      const cur = latest.current;
      const typing = !!t && (t.tagName === "INPUT" || t.tagName === "TEXTAREA" || t.tagName === "SELECT" || t.isContentEditable);
      if ((e.ctrlKey || e.metaKey) && !e.altKey && e.key.toLowerCase() === "k") {
        if (cur.inFigure) return;
        e.preventDefault();
        searchRef.current?.focus();
        searchRef.current?.select();
        return;
      }
      if (e.key === "Escape") {
        if (typing) return;
        if (menuOpenRef.current) setOpenMenu(null);
        else if (helpOpenRef.current) setHelpOpen(false);
        else if (fullRef.current) setFull(false);
        else if (cur.state.tracks.length > 0 && !cur.inFigure) store.setState({ tracks: null });
        else if (cur.state.selected !== null) store.setState({ selected: null });
        return;
      }
      // Alt and an arrow key move the focused node. It is pinned where it stops.
      if (e.altKey && !e.ctrlKey && !e.metaKey && !typing && !cur.inFigure) {
        const nodeAt = (t?.closest?.(".react-flow__node") as HTMLElement | null)?.dataset.id;
        const step = e.shiftKey ? 40 : 10;
        const move: [number, number] | null = e.key === "ArrowRight" ? [step, 0] : e.key === "ArrowLeft" ? [-step, 0] : e.key === "ArrowUp" ? [0, -step] : e.key === "ArrowDown" ? [0, step] : null;
        if (move && nodeAt && !nodeAt.endsWith("::head")) {
          e.preventDefault();
          e.stopPropagation();
          cur.nudge(nodeAt, move[0], move[1]);
        }
        return;
      }
      if (typing || e.ctrlKey || e.metaKey || e.altKey) return;
      if (e.key === "g" && cur.hasFigure) {
        store.setUi({ view: store.getSnapshot().ui.view === "figure" ? "graph" : "figure" });
        return;
      }
      const nodeEl = t?.closest?.(".react-flow__node") as HTMLElement | null;
      const onNode = !!nodeEl && t === nodeEl;
      const id = nodeEl?.dataset.id;
      if (onNode && id) {
        if (e.key === "Enter" || e.key === " ") {
          if (cur.groupIds.includes(id)) {
            e.preventDefault();
            store.setState({ collapsed: toggleCollapsed(store.getSnapshot().collapsed, id), selected: id });
          } else if (e.key === "Enter") {
            store.setState({ selected: id });
          } else {
            e.preventDefault();
            store.setState({ selected: id });
          }
          return;
        }
        const arrow: Arrow | null = e.key === "ArrowRight" ? "right" : e.key === "ArrowLeft" ? "left" : e.key === "ArrowUp" ? "up" : e.key === "ArrowDown" ? "down" : null;
        if (arrow && cur.laid) {
          e.preventDefault();
          // React Flow would move a selected node with the arrow keys. Here they move the focus.
          e.stopPropagation();
          const next = neighbour(cur.laid.vg, cur.laid.result.abs, id, arrow, cur.laid.direction);
          if (next) root.querySelector<HTMLElement>(`.react-flow__node[data-id="${next.replace(/["\\]/g, "\\$&")}"]`)?.focus();
          return;
        }
      }
      switch (e.key) {
        case "/":
          if (cur.inFigure) break;
          e.preventDefault();
          searchRef.current?.focus();
          break;
        case "f":
          if (cur.inFigure) figureControls.current?.fit();
          else cur.doFit();
          break;
        case "l":
          store.setUi({ legend: !store.getSnapshot().ui.legend });
          break;
        case "i":
          store.setUi({ inspector: !store.getSnapshot().ui.inspector });
          break;
        case "d":
          if (cur.inFigure) break;
          store.setState({ direction: (cur.laid?.direction ?? cur.state.direction) === "TB" ? "LR" : "TB" });
          break;
        case "t": {
          const names = themeNames(cur.payload);
          if (names.length < 2) break;
          const next = names[(names.indexOf(cur.state.theme) + 1) % names.length];
          store.setState({ theme: next, face: null });
          announce(`Theme: ${next}`);
          break;
        }
        case "a":
          if (cur.inFigure) break;
          cycleRef.current();
          break;
        case "u":
          if (cur.inFigure) break;
          cur.release(cur.state.selected);
          break;
        case "U":
          if (cur.inFigure) break;
          cur.release(null);
          break;
        case "?":
          setHelpOpen((o) => !o);
          break;
        case "w":
          if (cur.inFigure || reducedRef.current) break;
          setAnimateFlow((a) => !a);
          break;
        case "m": {
          const sel = cur.state.selected;
          if (cur.inFigure || !sel || !(cur.payload.nodes ?? []).some((n) => n.id === sel)) break;
          const order: (Mark | null)[] = [null, "m1", "m2", "m3", "m4"];
          const now = cur.state.marks[sel] ?? null;
          editRef.current?.mark(sel, order[(order.indexOf(now) + 1) % order.length]);
          break;
        }
        case "n": {
          const sel = cur.state.selected;
          if (!sel) break;
          e.preventDefault();
          store.setUi({ inspector: true });
          setTimeout(() => root.querySelector<HTMLTextAreaElement>("textarea.dn-note")?.focus(), 30);
          break;
        }
        case "h": {
          const sel = cur.state.selected;
          if (cur.inFigure || !sel || !(cur.payload.nodes ?? []).some((n) => n.id === sel)) break;
          editRef.current?.hide(sel);
          break;
        }
        case "H":
          if (cur.state.hidden.length === 0) break;
          store.setState({ hidden: null });
          announce("Every hidden node is shown again");
          break;
        case "c":
          setFull((f) => !f);
          break;
        case "k":
          if (cur.inFigure || (cur.payload.tracks ?? []).length === 0) break;
          e.preventDefault();
          setOpenMenu("tracks");
          break;
      }
    };
    // The capture phase runs before React Flow, which would otherwise move a selected node with the arrow keys.
    document.addEventListener("keydown", onKey, true);
    return () => document.removeEventListener("keydown", onKey, true);
  }, [store]);
  const fullRef = useRef(full);
  fullRef.current = full;
  const editRef = useRef(ctx.edit);
  editRef.current = ctx.edit;
  const reducedRef = useRef(reduced);
  reducedRef.current = reduced;
  const menuOpenRef = useRef(openMenu);
  menuOpenRef.current = openMenu;
  const helpOpenRef = useRef(helpOpen);
  helpOpenRef.current = helpOpen;

  const selection = useMemo(() => resolveSelection(payload, state.selected), [payload, state.selected]);
  const mergedKeys = useMemo(() => (state.selected ? laid?.vg.edges.find((e) => e.keys.includes(state.selected!))?.keys : undefined), [laid, state.selected]);
  const showMinimap = payload.options?.minimap !== false;

  const anyExpanded = vg.expanded.length > 0;
  // Variants are alternatives of one pipeline. Say so once, quietly.
  const variantCount = (payload.groups ?? []).filter((g) => g.kind === "variant" && !g.parent).length;
  const variantLine = variantCount >= 2 ? `${variantCount} variants: alternatives of one pipeline` : null;
  // Soft fades on the sides where content continues, and copies of headers that scrolled out.
  const cvs = canvasSize();
  const vp = { x: tf[0], y: tf[1], zoom: tf[2] };
  const beyond = laid ? contentBeyondBoxes(laid.result.abs.values(), vp, cvs) : { left: false, right: false, top: false, bottom: false };
  const stickies = laid && !inFigure && !laid.free ? stickyHeaders(laid.vg, laid.result.abs, vp, cvs) : [];
  const hasGroups = (payload.groups ?? []).length > 0;
  const viewItems: MenuItem[] = [
    // Canvas mode and the collapse toggle live here, not in the bar (critic C6).
    { key: "h-window", label: "Window", heading: true },
    { key: "canvas", label: "Canvas mode: fill the window", checked: full, hint: "c", title: full ? "Leave canvas mode (c or Esc)" : "Fill the window, with the overview map (c)", run: () => setFull((f) => !f) },
    ...(hasGroups
      ? [
          { key: "h-groups", label: "Groups", heading: true },
          { key: "groups-all", label: anyExpanded ? "Collapse all" : "Expand all", disabled: inFigure, title: inFigure ? graphOnly : anyExpanded ? "Collapse every group" : "Expand every group", run: anyExpanded ? collapseAll : expandAll },
        ]
      : []),
    ...(hasLevels
      ? [
          { key: "h-layers", label: "Levels", heading: true },
          {
            key: "layers",
            label: "Layer bands by level",
            checked: state.layers,
            disabled: inFigure || state.arrange !== "layered",
            title: inFigure ? graphOnly : state.arrange !== "layered" ? "Only in the layered arrangement" : "A band for each processing level, D1 to D3",
            run: () => store.setState({ layers: !state.layers }),
          },
        ]
      : []),
    { key: "h-theme", label: "Theme (t: next)", heading: true },
    ...themes.map((name) => ({ key: `theme-${name}`, label: name, checked: state.theme === name, run: () => store.setState({ theme: name, face: null }) })),
    ...(packs.length > 0
      ? [
          { key: "h-icons", label: "Icon pack", heading: true },
          ...packs.map((p) => ({ key: `icons-${p.id}`, label: p.name || p.id, checked: icons === p.id, title: p.license, disabled: inFigure, run: () => store.setState({ icons: p.id }) })),
        ]
      : []),
    { key: "h-detail", label: "Detail", heading: true },
    ...(["full", "minimal"] as const).map((d) => ({ key: `detail-${d}`, label: d, checked: detail === d, disabled: inFigure, title: inFigure ? graphOnly : undefined, run: () => store.setState({ detail: d }) })),
    { key: "h-dir", label: "Direction", heading: true },
    { key: "dir-LR", label: "Left to right", checked: !vertical, hint: "d", disabled: inFigure, title: inFigure ? graphOnly : undefined, run: () => store.setState({ direction: "LR" }) },
    { key: "dir-TB", label: "Top to bottom", checked: vertical, hint: "d", disabled: inFigure, title: inFigure ? graphOnly : undefined, run: () => store.setState({ direction: "TB" }) },
    { key: "h-motion", label: "Motion", heading: true },
    { key: "flow-anim", label: "Animated flow", checked: animateFlow && !reduced, hint: "w", disabled: inFigure || reduced, title: reduced ? "Off: the system asks for reduced motion" : inFigure ? graphOnly : "Dots move along the edges in the direction of flow", run: () => setAnimateFlow((a) => !a) },
  ];
  // design: open. The canvas chrome is not designed yet. The menu reuses the plain menu of the toolbar.
  const pinned = Object.keys(state.positions).length;
  const sel = state.selected;
  const selTargets = sel && laid ? (membersOf(laid.vg).get(sel) ?? [laid.vg.represent.get(sel) ?? sel]) : [];
  const selPinned = selTargets.some((t) => t in state.positions);
  const arrangeItems: MenuItem[] = [
    { key: "h-arr", label: "Arrangement (a: next)", heading: true },
    ...ARRANGE_ORDER.map((a) => ({ key: `arr-${a}`, label: ARRANGE_LABEL[a], checked: state.arrange === a, disabled: inFigure, title: inFigure ? graphOnly : ARRANGE_HINT[a], run: () => { store.setState({ arrange: a }); announce(`Arrangement: ${ARRANGE_LABEL[a]}`); } })),
    { key: "h-force", label: "Force", heading: true },
    { key: "force-freeze", label: state.force.frozen ? "Release the simulation" : "Freeze the simulation", disabled: inFigure || state.arrange !== "force", title: state.arrange === "force" ? undefined : "Only in the force arrangement", run: () => store.setState({ force: { frozen: !state.force.frozen } }) },
    { key: "force-seed", label: `Next seed (now ${state.force.seed})`, disabled: inFigure || state.arrange !== "force", title: state.arrange === "force" ? "Another seed gives another layout" : "Only in the force arrangement", run: () => store.setState({ force: { seed: state.force.seed + 1 } }) },
    { key: "h-pins", label: "Pinned nodes", heading: true },
    { key: "pin-sel", label: "Release the selected", hint: "u", disabled: inFigure || !selPinned, title: selPinned ? undefined : "The selection is not pinned", run: () => release(sel) },
    { key: "pin-all", label: `Release all (${pinned})`, hint: "U", disabled: inFigure || pinned === 0, title: pinned === 0 ? "No node is pinned" : undefined, run: () => release(null) },
  ];
  const exportItems: MenuItem[] = inFigure
    ? [
        { key: "svg", label: "Figure SVG", run: () => void runExport("svg") },
        { key: "png", label: "Figure PNG", run: () => void runExport("png") },
      ]
    : [
        { key: "svg", label: "SVG", disabled: !laid, run: () => void runExport("svg") },
        { key: "png", label: "PNG", disabled: !laid, run: () => void runExport("png") },
        ...(canDownloadView()
          ? [{ key: "page", label: "Download this view (HTML)", title: "This page with your tracks, marks, notes, positions and hidden nodes", run: () => downloadView() }]
          : []),
      ];
  const closeMenu = useCallback(() => setOpenMenu(null), []);
  // Every track of the payload, by kind. Open tracks are checked. Up to four at once.
  const KIND_HEAD: Record<string, string> = { dim: "Dimensions", var: "Variables", labels: "Label sets", config: "Config keys" };
  const trackItems: MenuItem[] = [];
  for (const kind of ["dim", "var", "labels", "config"]) {
    const list = (payload.tracks ?? []).filter((t) => t.kind === kind);
    if (list.length === 0) continue;
    trackItems.push({ key: `h-${kind}`, label: KIND_HEAD[kind], heading: true });
    for (const t of list) {
      const on = state.tracks.includes(t.id);
      const full4 = !on && state.tracks.length >= 4;
      trackItems.push({ key: `tr-${t.id}`, label: kind === "labels" ? `${t.label} (${t.id.slice(7)})` : trackTitle(t), checked: on, disabled: inFigure || diffOn || full4, title: diffOn ? DIFF_NO_TRACK : full4 ? "At most four tracks. Close one first." : t.summary, run: () => ctx.toggleTrack(t.id) });
    }
  }
  if (state.tracks.length > 0) trackItems.unshift({ key: "tr-clear", label: "Close every track", hint: "Esc", run: () => store.setState({ tracks: null }) });

  // The standalone page again, with this view as its opening state.
  const downloadView = () => {
    const text = pageWithState(document, store.getState());
    if (!text) return announce("This page cannot be saved again.");
    downloadBlob(new Blob([text], { type: "text/html" }), exportFileName({ ...payload, id: `${payload.id}_view` }, "html"));
    announce("Downloaded this view as a page");
  };

  const runExport = async (kind: "svg" | "png") => {
    if (exporting) return;
    if (inFigure) {
      // The figure itself, as the sanitized SVG of the active theme.
      const svg = figureText(payload, state.theme);
      if (!svg || !payload.figure) return;
      setExporting(true);
      try {
        const name = exportFileName({ ...payload, id: `${payload.id}_${payload.figure_layout ?? "figure"}` }, kind);
        if (kind === "svg") downloadBlob(new Blob([svg], { type: "image/svg+xml" }), name);
        else downloadBlob(await svgToPng(svg, payload.figure.width, payload.figure.height, 2), name);
        announce(`Exported the figure as ${kind.toUpperCase()}`);
      } catch (e) {
        announce(`Export failed: ${e instanceof Error ? e.message : String(e)}`);
      } finally {
        setExporting(false);
      }
      return;
    }
    if (!laid) return;
    setExporting(true);
    try {
      const out = buildExportSvg({ payload, vg: laid.vg, layout: laid.result, themeName: state.theme, root: rootRef.current, emph: diffOn ? null : info, frames: !laid.free, bands: banded?.bands ?? null, diff: diffOn ? diffKeep(payload, laid.vg) : null, detail });
      if (kind === "svg") {
        downloadBlob(new Blob([out.svg], { type: "image/svg+xml" }), exportFileName(payload, "svg"));
      } else {
        const blob = await svgToPng(out.svg, out.width, out.height, 2);
        downloadBlob(blob, exportFileName(payload, "png"));
      }
      announce(`Exported ${kind.toUpperCase()}`);
    } catch (e) {
      announce(`Export failed: ${e instanceof Error ? e.message : String(e)}`);
    } finally {
      setExporting(false);
    }
  };

  return (
    <ViewerContext.Provider value={ctx}>
      <div
        ref={rootRef}
        data-direction={vertical ? "TB" : "LR"}
        data-arrange={state.arrange}
        className={`okasa-root${animating ? " okasa-animating" : ""}${reduced ? " okasa-reduced" : ""}${narrow ? " okasa-narrow" : ""}${full ? " okasa-full" : ""}`}
        data-theme={state.theme}
        data-family={familyOf(tokens)}
        data-face={face}
        data-tracking={hl ? "true" : undefined}
        style={{ ...cssVars, ["--dn-zk" as string]: String(Math.round(Math.min(2.5, Math.max(1, 1 / (zoomNow || 1))) * 100) / 100) }}
        role="region"
        aria-label={`Interactive view: ${payload.title}`}
      >
        <header className="okasa-toolbar">
          <div className="okasa-titles">
            <Brand canvas={tokens?.colors?.canvas} />
            <h1>{payload.title}</h1>
            {(payload.badges ?? []).map((b, i) => (
              <BadgeView key={`doc-${i}`} badge={b} />
            ))}
            <span className="okasa-chip-mode" title={modeWord(payload) === "plan" ? "A config read by an adapter. Nothing was run" : undefined}>
              {modeWord(payload)}
            </span>
            {payload.schematic ? <span className="okasa-chip-mode">schematic</span> : null}
            {hasFigure ? (
              // The help of the switch is its tooltip, not a sentence in the header (critic C6).
              <div className="okasa-viewswitch" title={SWITCH_HELP}>
                <div className="okasa-segment" role="group" aria-label="View" aria-description={SWITCH_HELP}>
                  <button type="button" aria-pressed={!inFigure} onClick={() => store.setUi({ view: "graph" })} title="Graph: interactive, laid out in the browser (g)">
                    Graph
                  </button>
                  <button type="button" aria-pressed={inFigure} onClick={() => store.setUi({ view: "figure" })} title="Figure: the static figure of this layout, as in a paper (g)">
                    {`Figure \u00b7 ${payload.figure_layout ?? "layout"}`}
                  </button>
                </div>
              </div>
            ) : null}
            {variantLine ? <span className="okasa-variants">{variantLine}</span> : null}
            {state.notice && !inFigure ? (
              <span className="okasa-hint" role="status">
                {state.notice}
              </span>
            ) : null}
            {state.hidden.length > 0 && !inFigure ? (
              <span className="okasa-hint" role="status">
                {`${hiddenSet.size} ${hiddenSet.size === 1 ? "node" : "nodes"} hidden `}
                <button type="button" className="okasa-linkish" onClick={() => store.setState({ hidden: null })} title="Show every hidden node (Shift+H)">
                  Show all
                </button>
              </span>
            ) : null}
          </div>
          <SearchBox ref={searchRef} payload={payload} onPick={pickHit} disabled={inFigure} title={inFigure ? graphOnly : undefined} />
          <div className="okasa-actions" role="toolbar" aria-label="View controls">
            <button type="button" onClick={() => (inFigure ? figureControls.current?.fit() : fitAll())} title="Fit the view (f)">
              Fit
            </button>
            <MenuButton label="Arrange" title="Arrangement of the nodes (a), simulation and pinned nodes" items={arrangeItems} open={openMenu === "arrange"} onToggle={() => setOpenMenu((m) => (m === "arrange" ? null : "arrange"))} onClose={closeMenu} disabled={inFigure} />
            {(payload.tracks ?? []).length > 0 ? (
              <MenuButton
                label={state.tracks.length > 0 ? `Tracks (${state.tracks.length})` : "Tracks"}
                title={diffOn ? DIFF_NO_TRACK : "Track a dimension, a variable, a label set or a config key along its path (k)"}
                items={trackItems}
                open={openMenu === "tracks"}
                onToggle={() => setOpenMenu((m) => (m === "tracks" ? null : "tracks"))}
                onClose={closeMenu}
                disabled={inFigure || diffOn}
              />
            ) : null}
            <MenuButton label="View" title="Theme, icon pack, detail, direction, groups, canvas mode and motion" items={viewItems} open={openMenu === "view"} onToggle={() => setOpenMenu((m) => (m === "view" ? null : "view"))} onClose={closeMenu} />
            <button type="button" onClick={() => store.setUi({ legend: !state.ui.legend })} aria-expanded={state.ui.legend} aria-controls="okasa-legend" title="Legend (l)">
              Legend
            </button>
            <button type="button" onClick={() => store.setUi({ inspector: !state.ui.inspector })} aria-expanded={state.ui.inspector} aria-controls="okasa-inspector" aria-label={state.ui.inspector ? "Hide inspector" : "Show inspector"} title="Inspector (i)">
              Inspector
            </button>
            <MenuButton label="Export" title="Export the view" items={exportItems} open={openMenu === "export"} onToggle={() => setOpenMenu((m) => (m === "export" ? null : "export"))} onClose={closeMenu} disabled={!inFigure && !laid} />
            <button type="button" onClick={() => setHelpOpen((o) => !o)} aria-expanded={helpOpen} aria-label="Keyboard help" title="Keyboard help (?)">
              ?
            </button>
          </div>
        </header>
        {watching && watchStatus ? (
          <div className="okasa-watchline" role="status">
            {watchStatus.error ? <RunShape shape="fail" /> : null}
            {(() => {
              const parts = splitError(watchStatus);
              return parts ? (
                <span>
                  {parts[0]}
                  <span className="dn-watch-word">{parts[1]}</span>
                  {parts[2]}
                </span>
              ) : (
                <span>{watchStatus.line}</span>
              );
            })()}
          </div>
        ) : null}
        {payload.diff && !inFigure ? (
          <div className="okasa-diffkey" role="note">
            <span className="dn-diff-keyline">{payload.diff.key}</span>
            {(payload.diff.only_in_a ?? []).length > 0 ? <span className="dn-diff-only">{`Not in B: ${(payload.diff.only_in_a ?? []).join(", ")}`}</span> : null}
          </div>
        ) : null}
        {hl && !inFigure ? (
          <TrackKey hl={hl} face={face} dims={payload.dims ?? []} onClose={(id) => store.toggleTrack(id)} motion={motionStages && motionTrack ? { open: motionOpen, toggle: () => setMotionOpen((o) => !o) } : undefined} />
        ) : null}
        {hl && !inFigure && motionOpen && motionStages && motionTrack ? (
          <MotionPlayer
            key={motionTrack.track.id}
            payload={payload}
            stages={motionStages}
            wires={wires}
            channel={motionTrack.n}
            reduced={reduced}
            boxOf={motionBox}
            anchorOf={motionAnchor}
            onFrame={setMotionFrame}
            makeScene={makeScene}
          />
        ) : null}
        <div className="okasa-main">
          {state.ui.legend ? <Legend payload={payload} /> : null}
          {inFigure ? (
            <FigureView payload={payload} themeName={state.theme} selected={state.selected} knownIds={knownIds} onSelect={(id) => store.setState({ selected: id })} controls={figureControls} />
          ) : null}
          <div className="okasa-canvascol" style={inFigure ? { display: "none" } : undefined}>
          <div className="okasa-canvas">
            {error ? (
              <div role="alert" className="okasa-error">
                Layout failed: {error}
              </div>
            ) : null}
            {helpOpen ? (
              <div className="okasa-help" role="dialog" aria-label="Keyboard shortcuts">
                <div className="okasa-help-head">
                  <h2>Keyboard</h2>
                  <button type="button" onClick={() => setHelpOpen(false)} aria-label="Close help">
                    Close
                  </button>
                </div>
                <dl>
                  {HELP.map(([k, v]) => (
                    <div key={k}>
                      <dt>
                        <kbd>{k}</kbd>
                      </dt>
                      <dd>{v}</dd>
                    </div>
                  ))}
                </dl>
              </div>
            ) : null}
            <ReactFlow
              nodes={flow.nodes}
              edges={flow.edges}
              nodeTypes={nodeTypes}
              edgeTypes={edgeTypes}
              onNodesChange={onNodesChange}
              onNodeDragStop={commitDrag}
              onEdgesChange={onEdgesChange}
              onPaneClick={() => store.setState({ selected: null })}
              onMoveEnd={(ev, vp) => {
                // The zoom notice says what the first view shows. A move by the reader makes it stale.
                if (ev) setHint(null);
                store.setState({ viewport: { x: vp.x, y: vp.y, zoom: vp.zoom } });
              }}
              nodesDraggable
              nodesConnectable={false}
              elementsSelectable
              elevateNodesOnSelect={false}
              deleteKeyCode={null}
              disableKeyboardA11y={false}
              minZoom={0.05}
              maxZoom={3}
              zoomOnDoubleClick={false}
              proOptions={{ hideAttribution: false }}
              ariaLabelConfig={{ "controls.ariaLabel": "Zoom controls", "minimap.ariaLabel": "Overview map" }}
            >
              <Background variant={BackgroundVariant.Dots} gap={24} size={1} className="okasa-bg" />
              {motionOpen ? <MotionMarker frame={motionFrame} /> : null}
              {showMinimap && (mapOpen || full) ? <MiniMap pannable zoomable position="bottom-right" nodeClassName={(n) => `dn-mm-${n.type ?? "leaf"}`} aria-label="Overview map" /> : null}
            </ReactFlow>
            {(["left", "right", "top", "bottom"] as const).map((side) => (beyond[side] ? <div key={side} className={`okasa-fade okasa-fade-${side}`} aria-hidden="true" /> : null))}
            {stickies.map((st) => {
              const g = vg.expanded.find((x) => x.id === st.id)!;
              return (
                <button key={st.id} type="button" className={`okasa-sticky dn-group-${g.kind}`} style={{ left: st.x, top: st.y, maxWidth: st.maxWidth }} tabIndex={-1} aria-label={`Collapse ${g.label} (header scrolled out of view)`} onClick={() => ctx.toggleGroup(g.id)}>
                  <span aria-hidden="true">{"\u25BE "}</span>
                  {g.kind !== "stage" ? <span className="dn-kind-word">{kindTag(g.kind)}</span> : null}
                  <span className="dn-frame-label">{g.label}</span>
                </button>
              );
            })}
            <div ref={measureRef} className="dn-measure" aria-hidden="true">
              {vg.nodes.map((n) => (
                <div key={n.id} data-measure-id={n.id} className="dn-measure-item">
                  <LeafFace item={n} />
                </div>
              ))}
              {vg.collapsed.map((g) => (
                <div key={g.id} data-measure-id={g.id} className="dn-measure-item">
                  <CollapsedFace group={g} />
                </div>
              ))}
            </div>
          </div>
          <div className="okasa-statusbar" role="toolbar" aria-label="Zoom controls">
            <button type="button" onClick={() => void rf.zoomOut({ duration: reduced ? 0 : 150 })} aria-label="Zoom out" title="Zoom out">
              {"\u2212"}
            </button>
            <button type="button" onClick={() => void rf.zoomIn({ duration: reduced ? 0 : 150 })} aria-label="Zoom in" title="Zoom in">
              +
            </button>
            <span className="okasa-zoom" aria-live="off">{`${Math.round(zoomNow * 100)}%`}</span>
            {hint && !inFigure ? (
              <span className="okasa-hint okasa-zoomnote" role="status">
                {hint}
              </span>
            ) : null}
            {showMinimap ? (
              <button type="button" onClick={() => setMapOpen((o) => !o)} aria-pressed={mapOpen} aria-label={mapOpen ? "Hide the overview map" : "Show the overview map"} title="Overview map">
                Map
              </button>
            ) : null}
          </div>
          </div>
          {state.ui.inspector ? (
            <aside id="okasa-inspector" className="okasa-inspector" aria-label="Inspector">
              <Inspector payload={payload} selection={selection} mergedKeys={mergedKeys} />
            </aside>
          ) : null}
        </div>
        <div className="dn-visually-hidden" aria-live="polite" role="status">
          {live}
        </div>
      </div>
    </ViewerContext.Provider>
  );
}

export function Viewer({ store }: { store: ViewerStore }) {
  return (
    <ReactFlowProvider>
      <ViewerInner store={store} />
    </ReactFlowProvider>
  );
}
