import type { DimView, Face, TrackView } from "./payload";
import { structureOf, trackTitle, type Highlight } from "./tracks";

/**
 * The name of a track in the key. The math face names a dimension by its index letter, as its formulas do:
 * `Track 1: index a (GID_1)`. Other faces print `name (role)`.
 */
export function keyTitle(track: TrackView, face: Face, n: number, dims: readonly DimView[] = []): string {
  if (face !== "notation" || track.kind !== "dim") return trackTitle(track);
  const symbol = dims.find((d) => d.name === track.name)?.symbol;
  return symbol ? `Track ${n}: index ${symbol} (${track.name})` : `Track ${n}: ${track.name}`;
}

/**
 * The track key under the header: per open track the tag, a 28 px sample of its line and
 * `name (role)`, with a control that closes it. Then one line in `muted`: "Tracked. Everything else is dimmed."
 */
export function TrackKey({
  hl,
  face,
  onClose,
  dims = [],
  motion,
}: {
  hl: Highlight;
  face: Face;
  onClose(id: string): void;
  dims?: readonly DimView[];
  /** The button of the trace motion. Only for one open track that holds an order. */
  motion?: { open: boolean; toggle(): void };
}) {
  return (
    <div className="okasa-trackkey" role="group" aria-label="Open tracks">
      {hl.channels.map(({ n, track }) => (
        <span key={track.id} className="dn-tk-item" title={track.summary || undefined}>
          {face === "tui" ? <span className="dn-tag-cell">{`[${n}]`}</span> : <span className="dn-tag-sq">{n}</span>}
          <svg className={`dn-tk-sample dn-link dn-ch${n} dn-${structureOf(n)}`} width="28" height="10" viewBox="0 0 28 10" aria-hidden="true" focusable="false">
            {structureOf(n) === "double" ? <path className="dn-link-casing" d="M0 5 H28" /> : null}
            <path className="dn-link-line" d="M0 5 H28" />
          </svg>
          <span className="dn-tk-name">{keyTitle(track, face, n, dims)}</span>
          <button type="button" className="dn-tk-close" onClick={() => onClose(track.id)} aria-label={`Close track ${n}, ${track.name}`} title={`Close track ${n}`}>
            close
          </button>
        </span>
      ))}
      {motion ? (
        <button type="button" className="dn-tk-motion" aria-expanded={motion.open} onClick={motion.toggle} title="Step through the track in flow order">
          Trace motion
        </button>
      ) : null}
      <span className="dn-tk-note">Tracked. Everything else is dimmed.</span>
    </div>
  );
}
