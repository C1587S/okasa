import { CopyButton } from "./copybutton";
import { useViewer } from "./parts";
import type { Detail, NodeView, PreviewLine, PreviewView, RunField, RunLine, RunView } from "./payload";

/**
 * Run records in the viewer.
 * Python formats every string. Nothing here formats a number, a time or a size.
 */

/** Height of one badge line and the gap above the first one. The export reserves the same. */
export const BADGE_LINE = 14;
export const BADGE_GAP = 3;
/** The status shape is 10 px across (r 5). */
const SHAPE_R = 5;

/** The lines of a badge at a detail level. `minimal` keeps the fail and warn lines and hides the numbers. */
export function badgeLines(run: RunView | null | undefined, detail: Detail): RunLine[] {
  const lines = run?.badge ?? [];
  return detail === "minimal" ? lines.filter((l) => l.status) : lines;
}

/** Height a badge adds under a card, for a number of lines. Zero for none. */
export function badgeHeight(lines: number): number {
  return lines > 0 ? BADGE_GAP + BADGE_LINE * lines : 0;
}

/** The status shape of the static badge: a `fail` square with a cross, a `warn` triangle with a bar. Fill is the status colour. */
export function RunShape({ shape, size = 2 * SHAPE_R }: { shape: "fail" | "warn"; size?: number }) {
  const r = size / 2;
  const k = r * 0.45;
  return (
    <svg className={`dn-runshape dn-runshape-${shape}`} width={size} height={size} viewBox={`${-r} ${-r} ${size} ${size}`} aria-hidden="true" focusable="false">
      {shape === "fail" ? (
        <>
          <rect x={-r} y={-r} width={size} height={size} rx={1.5} className="dn-runshape-fill" />
          <path d={`M${-k} ${-k} L${k} ${k} M${-k} ${k} L${k} ${-k}`} className="dn-runshape-glyph" />
        </>
      ) : (
        <>
          <path d={`M0 ${-r} L${r * 1.05} ${r * 0.8} L${-r * 1.05} ${r * 0.8} Z`} className="dn-runshape-fill" />
          <path d={`M0 ${-r * 0.35} V${r * 0.2}`} className="dn-runshape-glyph" />
          <circle cx={0} cy={r * 0.5} r={0.9} className="dn-runshape-dot" />
        </>
      )}
    </svg>
  );
}

/**
 * The badge under a node card: muted mono caption, no frame, no fill, not a control. A failed, cancelled or unstarted
 * step prints its shape and word in ink. Numbers are hidden at minimal detail.
 */
export function RunBadge({ item }: { item: NodeView }) {
  const { detail } = useViewer();
  const lines = badgeLines(item.run, detail);
  if (lines.length === 0) return null;
  return (
    <div className="dn-runbadge" data-lines={lines.length}>
      {lines.map((l, i) => (
        <div key={i} className={`dn-runline${l.status ? " dn-runline-status" : ""}`}>
          {l.shape ? <RunShape shape={l.shape} /> : null}
          <span>{l.text}</span>
        </div>
      ))}
    </div>
  );
}

/** Width of the memory track, in px. */
export const MEMORY_BAR_W = 160;

/** The memory track under max RSS: a filled share of the request, and over it a full bar with `over request`. */
export function MemoryBar({ field }: { field: RunField }) {
  if (field.ratio == null || !Number.isFinite(field.ratio)) return null;
  const fill = Math.round(Math.min(Math.max(field.ratio, 0), 1) * MEMORY_BAR_W);
  const percent = field.percent ?? `${Math.round(field.ratio * 100)} %`;
  return (
    <span className={`dn-membar${field.over ? " dn-membar-over" : ""}`}>
      <svg className="dn-membar-track" width={MEMORY_BAR_W + 2} height={8} aria-hidden="true" focusable="false">
        <rect className="dn-membar-box" x={0.5} y={0.5} width={MEMORY_BAR_W + 1} height={7} />
        <rect className="dn-membar-fill" x={1} y={1} width={field.over ? MEMORY_BAR_W : fill} height={6} />
      </svg>
      <span className="dn-membar-text dn-mono">{percent}</span>
      {field.over ? <span className="dn-membar-text">over request</span> : null}
    </span>
  );
}

/** The `Run` section of the inspector: fields in the order of the design, the tasks of an array, then the annotations. */
export function RunSection({ node }: { node: NodeView }) {
  const run = node.run;
  if (!run) return null;
  const fields = run.fields ?? [];
  const tasks = run.tasks ?? [];
  const notes = run.notes ?? [];
  return (
    <>
      {fields.length > 0 || run.not_stored ? (
        <section className="dn-section dn-run" aria-labelledby={`dn-sec-run-${node.id}`}>
          <h3 id={`dn-sec-run-${node.id}`}>Run</h3>
          <dl className="dn-kv">
            {fields.map((f, i) => (
              <div key={i} className="dn-kv-row">
                <dt>{f.label}</dt>
                <dd>
                  <span className="dn-run-value">
                    {f.shape ? <RunShape shape={f.shape} /> : null}
                    <span className="dn-mono">{f.value}</span>
                  </span>
                  {f.copyable ? <CopyButton text={f.value} label={f.label} /> : null}
                  {f.note ? <span className="dn-run-note">{f.note}</span> : null}
                  <MemoryBar field={f} />
                </dd>
              </div>
            ))}
          </dl>
          {tasks.length > 0 ? (
            <ul className="dn-plain dn-run-tasks" aria-label="Tasks by state">
              {tasks.map((t, i) => (
                <li key={i} className="dn-mono">
                  {`${t.count} ${t.state}${t.ids ? `  ${/^\d+$/.test(t.ids) ? "task" : "tasks"} ${t.ids}` : ""}`}
                </li>
              ))}
            </ul>
          ) : null}
          {run.not_stored || run.stored_on_request ? (
            <div className="dn-run-stored">
              {run.not_stored ? <p className="dn-run-stored-line">{run.not_stored}</p> : null}
              {run.stored_on_request ? <p className="dn-run-stored-line">{run.stored_on_request}</p> : null}
            </div>
          ) : null}
        </section>
      ) : null}
      {notes.length > 0 ? (
        <section className="dn-section dn-annotations" aria-labelledby={`dn-sec-notes-${node.id}`}>
          <h3 id={`dn-sec-notes-${node.id}`}>Annotations</h3>
          <dl className="dn-kv">
            {notes.map((n, i) => (
              <div key={i} className="dn-kv-row">
                <dt className="dn-mono">{n.key}</dt>
                <dd>{n.value}</dd>
              </div>
            ))}
          </dl>
        </section>
      ) : null}
    </>
  );
}

// ------------------------------------------------------------------ preview

/** Width and height of the line, and the gutter at its left for the value ends. */
export const LINE_W = 220;
export const LINE_H = 40;
export const GUTTER = 48;

/** `4th`, `2nd`, `13th`. */
export function ordinal(n: number): string {
  const tens = n % 100;
  if (tens >= 11 && tens <= 13) return `${n}th`;
  return `${n}${({ 1: "st", 2: "nd", 3: "rd" } as Record<number, string>)[n % 10] ?? "th"}`;
}

/** The path of the line: a NaN (null) breaks it. A lone point is a dot. Pure. */
export function linePath(values: readonly (number | null)[], w = LINE_W, h = LINE_H): string {
  const finite = values.filter((v): v is number => v !== null && Number.isFinite(v));
  if (finite.length === 0) return "";
  const lo = Math.min(...finite);
  const hi = Math.max(...finite);
  const n = values.length;
  const x = (i: number) => (n <= 1 ? 0 : (i / (n - 1)) * w);
  const y = (v: number) => (hi === lo ? h / 2 : h - ((v - lo) / (hi - lo)) * h);
  const r2 = (v: number) => Math.round(v * 100) / 100;
  let d = "";
  let open = false;
  values.forEach((v, i) => {
    if (v === null || !Number.isFinite(v)) {
      open = false;
      return;
    }
    const lone = !open && (i + 1 >= n || values[i + 1] === null || !Number.isFinite(values[i + 1] as number));
    d += `${open ? "L" : "M"}${r2(x(i))} ${r2(y(v))}`;
    if (lone) d += `h0.01`;
    open = true;
  });
  return d;
}

function Sparkline({ line, label }: { line: PreviewLine; label: string }) {
  const w = GUTTER + LINE_W;
  const h = LINE_H + 16;
  return (
    <svg className="dn-spark" width={w} height={h} viewBox={`0 0 ${w} ${h}`} role="img" aria-label={label}>
      <text x={GUTTER - 4} y={9} textAnchor="end" className="dn-spark-text">
        {line.high}
      </text>
      <text x={GUTTER - 4} y={LINE_H} textAnchor="end" className="dn-spark-text">
        {line.low}
      </text>
      <path d={linePath(line.values)} transform={`translate(${GUTTER} 0)`} className="dn-spark-line" />
      <text x={GUTTER} y={LINE_H + 13} textAnchor="start" className="dn-spark-text">
        {line.first}
      </text>
      <text x={GUTTER + LINE_W} y={LINE_H + 13} textAnchor="end" className="dn-spark-text">
        {line.last}
      </text>
    </svg>
  );
}

/** The notes that follow the title of the preview: synthetic, units, NaN count, stride. */
export function previewNotes(p: PreviewView): string[] {
  const out: string[] = [];
  if (p.synthetic) out.push("synthetic file");
  if (p.units) out.push(`[${p.units}]`);
  const line = p.line;
  if (line && (line.nan ?? 0) > 0) out.push(`${line.nan} NaN`);
  if (line && (line.stride ?? 1) > 1) out.push(`every ${ordinal(line.stride ?? 1)} value`);
  return out;
}

/** The `Preview` section: a 220 x 40 line with its ends, and a head table of at most 5 x 4 values. */
export function PreviewSection({ node }: { node: NodeView }) {
  const p = node.preview;
  if (!p) return null;
  const id = `dn-sec-preview-${node.id}`;
  const hasData = !!p.line || !!p.table;
  const notes = previewNotes(p);
  return (
    <section className="dn-section dn-preview" aria-labelledby={id}>
      <h3 id={id}>Preview</h3>
      {!hasData ? (
        <p className="dn-muted">{p.message ?? "No preview."}</p>
      ) : (
        <>
          {p.title ? <p className="dn-preview-title dn-mono">{p.title}</p> : null}
          {notes.length > 0 ? <p className="dn-preview-notes dn-muted">{notes.join(" · ")}</p> : null}
          {p.line ? <Sparkline line={p.line} label={`${p.title ?? "values"}: from ${p.line.low} to ${p.line.high}, ${p.line.first} to ${p.line.last}`} /> : null}
          {p.table ? (
            <div className="dn-preview-table">
              {p.table.head ? <p className="dn-muted dn-mono">{p.table.head}</p> : null}
              <table className="dn-mono">
                <thead>
                  <tr>
                    <th scope="col">{p.table.corner ?? ""}</th>
                    {p.table.columns.map((c, i) => (
                      <th key={i} scope="col">
                        {c}
                      </th>
                    ))}
                  </tr>
                </thead>
                <tbody>
                  {p.table.rows.map((r, i) => (
                    <tr key={i}>
                      <th scope="row">{r.label}</th>
                      {r.cells.map((c, j) => (
                        <td key={j}>{c}</td>
                      ))}
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          ) : null}
        </>
      )}
    </section>
  );
}
