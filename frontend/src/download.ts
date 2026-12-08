/**
 * "Download this view": the standalone page again, with the reader's view state as `payload.state`.
 * The module script and its policy hash stay as they are, so the new page runs under the same Content-Security-Policy.
 * Only the payload block changes. Nothing is fetched.
 */
import type { ViewPayload, ViewState } from "./payload";

const PAYLOAD_SELECTOR = 'script[type="application/json"][data-okasa-payload]';

/** JSON that cannot end a script element or open a comment in HTML. */
export function scriptSafeJson(value: unknown): string {
  return JSON.stringify(value)
    .replace(/</g, "\\u003c")
    .replace(/>/g, "\\u003e")
    .replace(/&/g, "\\u0026")
    .split(" ")
    .join("\\u2028")
    .split(" ")
    .join("\\u2029");
}

/** True when the viewer runs in a standalone page that carries its payload: only then can the page be saved again. */
export function canDownloadView(doc: Document = document): boolean {
  return !!doc.querySelector(PAYLOAD_SELECTOR) && !!doc.querySelector("[data-okasa-viewer]");
}

/**
 * The text of the page with `state` as the opening state. The viewer's own DOM is left out: the saved page builds it
 * again from the payload. Returns null outside a standalone page.
 */
export function pageWithState(doc: Document, state: ViewState): string | null {
  const block = doc.querySelector<HTMLScriptElement>(PAYLOAD_SELECTOR);
  if (!block) return null;
  let payload: ViewPayload;
  try {
    payload = JSON.parse(block.textContent ?? "") as ViewPayload;
  } catch {
    return null;
  }
  const clone = doc.documentElement.cloneNode(true) as HTMLElement;
  const copy = clone.querySelector<HTMLScriptElement>(PAYLOAD_SELECTOR);
  if (!copy) return null;
  copy.textContent = scriptSafeJson({ ...payload, state: { ...state, version: "0.3" } });
  const host = clone.querySelector<HTMLElement>("[data-okasa-viewer]");
  if (host) {
    host.replaceChildren();
    host.removeAttribute("class");
    host.removeAttribute("style");
  }
  // Style elements that the bundle added at run time are not part of the page.
  for (const s of Array.from(clone.querySelectorAll("style[data-vite-dev-id]"))) s.remove();
  return `<!doctype html>\n${clone.outerHTML}\n`;
}
