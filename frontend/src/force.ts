import { forceLink, forceManyBody, forceSimulation, forceX, forceY, type Simulation, type SimulationLinkDatum, type SimulationNodeDatum } from "d3-force";
import type { Direction, ForceParams } from "./payload";

/**
 * Defaults of the force arrangement. They are the values of `ViewOptions.force` when a payload does not set them.
 * `link` is the gap between the boxes of two linked nodes along the edge, in canvas units. It leaves room for a word on the edge.
 * `charge` is the many-body strength. `collide` scales the size of the box that other boxes keep out of. 1 is the box itself.
 */
export const DEFAULT_FORCE: ForceParams = { seed: 1, charge: -900, link: 120, collide: 1, frozen: false };

/** Ticks from full heat to rest. The same number runs on every machine, so one seed gives one layout. */
export const FORCE_TICKS = 300;

/** A small seeded random source (mulberry32). Returns numbers in [0, 1). */
export function seededRandom(seed: number): () => number {
  let a = seed >>> 0;
  return () => {
    a = (a + 0x6d2b79f5) >>> 0;
    let t = a;
    t = Math.imul(t ^ (t >>> 15), t | 1);
    t ^= t + Math.imul(t ^ (t >>> 7), t | 61);
    return ((t ^ (t >>> 14)) >>> 0) / 4294967296;
  };
}

/** Longest path depth of each node. A cycle does not loop: relaxation stops after `n` rounds. Pure. */
export function flowRanks(ids: readonly string[], links: readonly { source: string; target: string }[]): Map<string, number> {
  const rank = new Map<string, number>(ids.map((id) => [id, 0] as [string, number]));
  for (let round = 0; round < ids.length; round++) {
    let changed = false;
    for (const l of links) {
      const a = rank.get(l.source);
      const b = rank.get(l.target);
      if (a === undefined || b === undefined || l.source === l.target) continue;
      if (b < a + 1 && a + 1 <= ids.length) {
        rank.set(l.target, a + 1);
        changed = true;
      }
    }
    if (!changed) break;
  }
  return rank;
}

/** A force that keeps boxes apart. Two overlapping boxes move apart along the axis of least overlap, 12 units of air between them. */
function boxCollide(nodes: readonly SimNode[], scale: number) {
  const air = 12;
  return () => {
    for (let i = 0; i < nodes.length; i++) {
      const a = nodes[i];
      for (let j = i + 1; j < nodes.length; j++) {
        const b = nodes[j];
        const dx = (b.x ?? 0) - (a.x ?? 0);
        const dy = (b.y ?? 0) - (a.y ?? 0);
        const ox = ((a.w + b.w) / 2) * scale + air - Math.abs(dx);
        const oy = ((a.h + b.h) / 2) * scale + air - Math.abs(dy);
        if (ox <= 0 || oy <= 0) continue;
        const aFixed = a.fx != null;
        const bFixed = b.fx != null;
        if (aFixed && bFixed) continue;
        const share = aFixed || bFixed ? 1 : 0.5;
        if (ox < oy) {
          const push = ox * share * (dx >= 0 ? 1 : -1) * 0.8;
          if (!aFixed) a.x = (a.x ?? 0) - push;
          if (!bFixed) b.x = (b.x ?? 0) + push;
        } else {
          const push = oy * share * (dy >= 0 ? 1 : -1) * 0.8;
          if (!aFixed) a.y = (a.y ?? 0) - push;
          if (!bFixed) b.y = (b.y ?? 0) + push;
        }
      }
    }
  };
}

export interface ForceNode {
  id: string;
  w: number;
  h: number;
}

export interface ForceInput {
  nodes: readonly ForceNode[];
  links: readonly { source: string; target: string }[];
  params: ForceParams;
  direction?: Direction;
  /** Top left of the layout. The flow starts here and the cross axis is centred on `y` (left to right) or `x` (top to bottom). Default 0, 0. */
  origin?: { x: number; y: number };
  /** Groups: each list holds the node ids of one group. Members of a group are pulled together. */
  clusters?: readonly (readonly string[])[];
  /** Fixed centres. A pinned node does not move. */
  pins?: ReadonlyMap<string, { x: number; y: number }>;
  /** Start from these centres instead of the seeded start. Used to go on from what is on screen. */
  start?: ReadonlyMap<string, { x: number; y: number }>;
}

interface SimNode extends SimulationNodeDatum {
  id: string;
  w: number;
  h: number;
}

/** The force simulation. It is stopped: the caller ticks it, so a test or a reduced-motion page can run it to rest at once. */
export class ForceSim {
  private readonly sim: Simulation<SimNode, SimulationLinkDatum<SimNode>>;
  private readonly byId = new Map<string, SimNode>();
  private count = 0;
  private readonly separate: (() => void) | null = null;

  constructor(input: ForceInput) {
    const { params } = input;
    const rng = seededRandom(params.seed);
    const vertical = input.direction === "TB";
    const ranks = flowRanks(
      input.nodes.map((n) => n.id),
      input.links,
    );
    const ox = input.origin?.x ?? 0;
    const oy = input.origin?.y ?? 0;
    const n = Math.max(1, input.nodes.length);
    // Layers are one mean node size and one link gap apart along the flow.
    const mean = input.nodes.reduce((a, b) => a + (vertical ? b.h : b.w), 0) / n;
    const step = params.link + mean;
    const across = step * Math.sqrt(n);
    const nodes: SimNode[] = input.nodes.map((nd) => {
      const along = (ranks.get(nd.id) ?? 0) * step;
      const jitter = (rng() - 0.5) * across;
      const given = input.start?.get(nd.id);
      const pin = input.pins?.get(nd.id);
      const x = vertical ? ox + jitter : ox + along;
      const y = vertical ? oy + along : oy + jitter;
      const sn: SimNode = { id: nd.id, w: nd.w, h: nd.h, x: pin?.x ?? given?.x ?? x, y: pin?.y ?? given?.y ?? y };
      if (pin) {
        sn.fx = pin.x;
        sn.fy = pin.y;
      }
      this.byId.set(nd.id, sn);
      return sn;
    });
    const links = input.links.filter((l) => l.source !== l.target && this.byId.has(l.source) && this.byId.has(l.target)).map((l) => ({ source: l.source, target: l.target }));
    // The mean of a box's width and height.
    const sizeOf = (d: unknown) => {
      const nd = d as SimNode;
      return (nd.w + nd.h) / 2;
    };
    const along = (d: SimNode) => (vertical ? oy : ox) + (ranks.get(d.id) ?? 0) * step;
    const sim = forceSimulation<SimNode>(nodes)
      .randomSource(rng)
      .stop()
      .alphaDecay(1 - Math.pow(0.001, 1 / FORCE_TICKS))
      .force("link", forceLink<SimNode, SimulationLinkDatum<SimNode>>(links).id((d) => d.id).distance((l) => params.link + (sizeOf(l.source) + sizeOf(l.target)) / 2).strength(0.5))
      .force("charge", forceManyBody<SimNode>().strength(params.charge).distanceMax(step * 4))
      // A weak pull toward the layer of the node along the flow, and toward the middle across it. The graph reads in the flow direction.
      .force("flow", (vertical ? forceY<SimNode>(along) : forceX<SimNode>(along)).strength(0.08))
      .force("centre", (vertical ? forceX<SimNode>(ox) : forceY<SimNode>(oy)).strength(0.03));
    const groups = (input.clusters ?? []).map((ids) => ids.flatMap((id) => (this.byId.has(id) ? [this.byId.get(id)!] : []))).filter((g) => g.length > 1);
    if (groups.length > 0) {
      // Members of a group are pulled toward their centre, so frames do not interleave.
      sim.force("cluster", (alpha: number) => {
        for (const g of groups) {
          let cx = 0;
          let cy = 0;
          for (const d of g) {
            cx += d.x ?? 0;
            cy += d.y ?? 0;
          }
          cx /= g.length;
          cy /= g.length;
          for (const d of g) {
            d.vx = (d.vx ?? 0) + (cx - (d.x ?? 0)) * 0.05 * (0.3 + alpha);
            d.vy = (d.vy ?? 0) + (cy - (d.y ?? 0)) * 0.05 * (0.3 + alpha);
          }
        }
      });
    }
    if (params.collide > 0) {
      const apart = boxCollide(nodes, params.collide);
      sim.force("collide", apart);
      this.separate = apart;
    }
    this.sim = sim;
  }

  /** Number of ticks run so far. */
  get ticks(): number {
    return this.count;
  }

  /** True when the heat is spent. */
  get rested(): boolean {
    return this.sim.alpha() < this.sim.alphaMin();
  }

  tick(n = 1): void {
    this.sim.tick(n);
    this.count += n;
  }

  /**
   * Push overlapping boxes apart with no spring and no heat. The simulation leaves a few overlaps in a dense graph with groups.
   * Pinned nodes do not move.
   */
  relax(passes = 60): void {
    if (!this.separate) return;
    for (let i = 0; i < passes; i++) this.separate();
  }

  /** Run to rest, then separate boxes. Never more than `FORCE_TICKS` more ticks than a full cooling takes. */
  settle(): void {
    let guard = 0;
    while (!this.rested && guard++ < FORCE_TICKS * 2) this.tick(1);
    this.relax();
  }

  /** Centres of every node. */
  centers(): Map<string, { x: number; y: number }> {
    return new Map([...this.byId].map(([id, d]) => [id, { x: d.x ?? 0, y: d.y ?? 0 }] as const));
  }

  /** Fix a node at a centre. */
  pin(id: string, x: number, y: number): void {
    const d = this.byId.get(id);
    if (!d) return;
    d.fx = x;
    d.fy = y;
    d.x = x;
    d.y = y;
  }

  /** Let a node move again. */
  unpin(id: string): void {
    const d = this.byId.get(id);
    if (!d) return;
    d.fx = null;
    d.fy = null;
  }

  /** Heat the simulation again, for example after a pin changed. */
  reheat(alpha = 0.3): void {
    this.sim.alpha(alpha);
  }
}

/** Convenience: the rest layout of one input. Pure and deterministic. */
export function forceLayout(input: ForceInput): Map<string, { x: number; y: number }> {
  const s = new ForceSim(input);
  s.settle();
  return s.centers();
}
