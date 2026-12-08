import { createRoot, type Root } from "react-dom/client";
import { Viewer } from "./Viewer";
import { PAYLOAD_VERSION, checkPayloadVersion, type ViewPayload, type ViewState03 as ViewState } from "./payload";
import { ViewerStore } from "./store";
import { normalizePayload } from "./normalize";
import { compactState, debounce, decodeHash, encodeHashLimited, statesEqual, type UiState } from "./state";

declare const __VIEWER_VERSION__: string;

export const VERSION: string = typeof __VIEWER_VERSION__ === "string" ? __VIEWER_VERSION__ : "0.0.0-dev";
export { PAYLOAD_VERSION };

export interface MountOptions {
  /** Overrides `payload.state`. */
  state?: ViewState;
  /** Called with a node id, an edge key or a group id, or `null`. */
  onSelect?: (id: string | null) => void;
  onStateChange?: (state: ViewState) => void;
  /** Save and restore the state in `location.hash`. Default false. */
  urlHash?: boolean;
  /** Height of the viewer when its container has none. A number is px. Default 560 px. */
  height?: number | string;
}

export interface ViewerHandle {
  update(payload: ViewPayload): void;
  setState(state: Partial<ViewState>): void;
  getState(): ViewState;
  select(id: string | null): void;
  destroy(): void;
}

function showMessage(el: HTMLElement, message: string): void {
  const box = document.createElement("div");
  box.className = "okasa-message";
  box.setAttribute("role", "alert");
  box.textContent = message;
  el.replaceChildren(box);
}

/** Default height of a viewer whose container has no height of its own (a notebook cell). */
export const DEFAULT_HEIGHT = 560;

/**
 * Fill the container. When it has no height, use a default that the host can set with the option
 * `height` or with the CSS variable `--okasa-height`.
 */
function applyHeight(el: HTMLElement, height: number | string | undefined): void {
  if (height !== undefined) {
    el.style.height = typeof height === "number" ? `${height}px` : height;
    return;
  }
  if (el.clientHeight === 0 && !el.style.height) {
    el.classList.add("okasa-host-auto");
  }
}

/** Write the state into the URL hash. Returns true when the 16 KB cap left positions and notes out. */
function writeHash(state: ViewState, ui: UiState): boolean {
  const { hash, trimmed } = encodeHashLimited(state, ui);
  try {
    const url = `${location.pathname}${location.search}${hash}`;
    history.replaceState(null, "", url);
  } catch {
    try {
      location.hash = hash;
    } catch {
      /* ignore */
    }
  }
  return trimmed;
}

/** Mount the viewer into `el`. */
export function mount(el: HTMLElement, payload: ViewPayload, options: MountOptions = {}): ViewerHandle {
  let root: Root | null = null;
  let store: ViewerStore | null = null;
  let destroyed = false;
  let pending: Partial<ViewState> | null = null;
  let lastSelected: string | null = null;

  el.classList.add("okasa-host");
  applyHeight(el, options.height);

  const writeHashDebounced = debounce((s: ViewState, ui: UiState) => {
    const trimmed = writeHash(s, ui);
    store?.setNotice(trimmed ? "The address is too long. Moved nodes and notes are not kept in it and stay in this page only." : null);
  }, 250);

  const initial = (): { override: ViewState | null; ui: Partial<UiState> } => {
    let override: ViewState | null = options.state ?? null;
    let ui: Partial<UiState> = {};
    if (options.urlHash && typeof location !== "undefined") {
      const fromHash = decodeHash(location.hash);
      if (fromHash) {
        override = { ...(override ?? {}), ...fromHash.state };
        ui = fromHash.ui;
      }
    }
    return { override, ui };
  };

  const onHashChange = () => {
    if (!store) return;
    const h = decodeHash(location.hash);
    if (!h) return;
    store.setState(h.state);
    store.setUi(h.ui);
  };

  let lastEmitted: ViewState | null = null;
  const wire = (s: ViewerStore) => {
    lastSelected = s.getSnapshot().selected;
    lastEmitted = s.getState();
    s.onChange = (next) => {
      const full = s.getState();
      if (next.selected !== lastSelected) {
        lastSelected = next.selected;
        options.onSelect?.(next.selected);
      }
      // Interface changes (legend, inspector) are not view state. Do not report them as such.
      if (!lastEmitted || !statesEqual(lastEmitted, full)) {
        lastEmitted = full;
        options.onStateChange?.(full);
      }
      if (options.urlHash) writeHashDebounced(full, next.ui);
    };
  };

  const start = (p: ViewPayload) => {
    const check = checkPayloadVersion(p);
    if (!check.ok) {
      root?.unmount();
      root = null;
      store = null;
      showMessage(el, check.message);
      return;
    }
    const normal = normalizePayload(p);
    if (store) {
      store.setPayload(normal);
      return;
    }
    el.replaceChildren();
    const init = initial();
    store = new ViewerStore(normal, init.override, init.ui);
    wire(store);
    root = createRoot(el);
    root.render(<Viewer store={store} />);
    if (pending) {
      store.setState(pending, true);
      pending = null;
    }
  };

  start(payload);
  if (options.urlHash && typeof window !== "undefined") window.addEventListener("hashchange", onHashChange);

  const setState = (s: Partial<ViewState>) => {
    if (destroyed) return;
    if (store) store.setState(s);
    else pending = { ...(pending ?? {}), ...s };
  };

  return {
    update(p) {
      if (destroyed) return;
      start(p);
    },
    setState,
    getState() {
      return store ? store.getState() : {};
    },
    select(id) {
      setState({ selected: id });
    },
    destroy() {
      if (destroyed) return;
      destroyed = true;
      writeHashDebounced.cancel();
      if (typeof window !== "undefined") window.removeEventListener("hashchange", onHashChange);
      root?.unmount();
      root = null;
      store = null;
      el.replaceChildren();
      el.classList.remove("okasa-host");
    },
  };
}

interface AnyWidgetModel {
  get(key: string): unknown;
  set(key: string, value: unknown): void;
  save_changes?(): void;
  on(event: string, cb: () => void): void;
  off(event: string, cb?: () => void): void;
}

/** AnyWidget entry. It syncs `payload`, `selected` and `view_state` with the Python side. */
export function render({ model, el }: { model: AnyWidgetModel; el: HTMLElement }): () => void {
  const payload = model.get("payload") as ViewPayload;
  const viewState = (model.get("view_state") ?? undefined) as ViewState | undefined;
  // While the viewer applies a value from Python, nothing goes back. That would echo between the two sides.
  let incoming = false;
  const fromPython = (fn: () => void) => {
    incoming = true;
    try {
      fn();
    } finally {
      incoming = false;
    }
  };
  const handle = mount(el, payload, {
    state: viewState && Object.keys(viewState).length > 0 ? viewState : undefined,
    onSelect: (id) => {
      if (incoming || model.get("selected") === id) return;
      model.set("selected", id);
      model.save_changes?.();
    },
    onStateChange: (s) => {
      if (incoming) return;
      // Do not write back what the model already holds.
      if (JSON.stringify(compactState(model.get("view_state") as ViewState)) === JSON.stringify(compactState(s))) return;
      model.set("view_state", s);
      model.save_changes?.();
    },
  });
  const sel = model.get("selected");
  if (typeof sel === "string") fromPython(() => handle.select(sel));
  const onPayload = () => fromPython(() => handle.update(model.get("payload") as ViewPayload));
  const onSelected = () => {
    const v = model.get("selected");
    fromPython(() => handle.select(typeof v === "string" ? v : null));
  };
  const onViewState = () => {
    const v = model.get("view_state") as ViewState | null | undefined;
    if (v && typeof v === "object") fromPython(() => handle.setState(v));
  };
  model.on("change:payload", onPayload);
  model.on("change:selected", onSelected);
  model.on("change:view_state", onViewState);
  return () => {
    model.off("change:payload", onPayload);
    model.off("change:selected", onSelected);
    model.off("change:view_state", onViewState);
    handle.destroy();
  };
}

/** Standalone HTML: mount into `[data-okasa-viewer]` when a payload element exists. */
export function boot(doc: Document = document): ViewerHandle | null {
  const host = doc.querySelector<HTMLElement>("[data-okasa-viewer]");
  if (!host) return null;
  const script = doc.querySelector<HTMLScriptElement>('script[type="application/json"][data-okasa-payload]');
  if (!script) return null;
  let payload: ViewPayload;
  try {
    payload = JSON.parse(script.textContent ?? "") as ViewPayload;
  } catch {
    showMessage(host, "The view payload is not valid JSON.");
    return null;
  }
  const handle = mount(host, payload, { urlHash: true });
  (window as unknown as { okasa?: ViewerHandle }).okasa = handle;
  return handle;
}
