/**
 * The page side of `okasa ... --watch`.
 *
 * A page opened from `file://` cannot `fetch` a sibling file. It can load a script that sits beside it. Python writes
 * `<page>.watch.js` after each run. It sets `window.__okasaWatch` to `{stamp, line, error}`. The stamp counts good writes
 * of the page. The page loads the sidecar on a timer, shows `line`, and reloads when the stamp changes. After an error the
 * stamp stays, so the last good figure stays and only the line changes. No server, no `fetch`, no network.
 */

export interface WatchStatus {
  stamp: number;
  line: string;
  error: boolean;
}

declare global {
  interface Window {
    __okasaWatch?: unknown;
  }
}

/** Time between two polls. */
export const WATCH_INTERVAL_MS = 1500;

/** The sidecar next to a page: `/a/fig.html` gives `fig.html.watch.js`. A path with no name gives `index.html.watch.js`. */
export function sidecarName(pathname: string): string {
  const name = decodeURIComponent(pathname.split("/").filter(Boolean).pop() ?? "") || "index.html";
  return `${name}.watch.js`;
}

/** Read the sidecar value. Anything that is not the expected shape is `null`. */
export function parseStatus(value: unknown): WatchStatus | null {
  if (value === null || typeof value !== "object") return null;
  const v = value as Record<string, unknown>;
  if (typeof v.stamp !== "number" || typeof v.line !== "string") return null;
  return { stamp: v.stamp, line: v.line, error: v.error === true };
}

/** Load the sidecar with a script element. Resolves `null` when the file is not there. */
export function loadSidecar(win: Window = window): Promise<WatchStatus | null> {
  return new Promise((resolve) => {
    const doc = win.document;
    const script = doc.createElement("script");
    const done = (status: WatchStatus | null) => {
      script.remove();
      resolve(status);
    };
    win.__okasaWatch = undefined;
    script.onload = () => done(parseStatus(win.__okasaWatch));
    script.onerror = () => done(null);
    // The query keeps the browser from serving an old copy. A file URL ignores it.
    script.src = `${sidecarName(win.location.pathname)}?t=${Date.now()}`;
    doc.head.appendChild(script);
  });
}

export interface WatchOptions {
  read?: () => Promise<WatchStatus | null>;
  reload?: () => void;
  onStatus?: (status: WatchStatus) => void;
  interval?: number;
}

/** Poll the sidecar. Returns a function that stops it. The first poll runs at once. */
export function startWatch(options: WatchOptions = {}): () => void {
  const read = options.read ?? (() => loadSidecar());
  const reload = options.reload ?? (() => window.location.reload());
  let base: number | null = null;
  let stopped = false;
  let timer: ReturnType<typeof setTimeout> | undefined;
  const tick = async () => {
    const status = await read();
    if (stopped) return;
    if (status) {
      if (base === null) base = status.stamp;
      else if (status.stamp !== base) {
        reload();
        return;
      }
      options.onStatus?.(status);
    }
    timer = setTimeout(() => void tick(), options.interval ?? WATCH_INTERVAL_MS);
  };
  void tick();
  return () => {
    stopped = true;
    if (timer !== undefined) clearTimeout(timer);
  };
}

/** The status line split around the word `error`, so the word can print in ink. Other lines come back whole. */
export function splitError(status: WatchStatus): [string, string, string] | null {
  if (!status.error) return null;
  const at = status.line.indexOf(" · error ");
  if (at < 0) return null;
  const start = at + 3;
  return [status.line.slice(0, start), "error", status.line.slice(start + "error".length)];
}
