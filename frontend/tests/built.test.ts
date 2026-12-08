import { readFileSync, statSync } from "node:fs";
import { resolve } from "node:path";
import { describe, expect, it } from "vitest";

/** The BUILT module is what Python ships and what AnyWidget loads. Check its public API. */
const built = resolve(process.cwd(), "../src/okasa/_static/viewer/viewer.js");

describe("the built viewer.js", () => {
  it("ends with an export list that has default, mount, VERSION and PAYLOAD_VERSION", () => {
    const text = readFileSync(built, "utf8");
    const m = /export\s*\{([^}]*)\}\s*;?\s*$/.exec(text);
    expect(m).not.toBeNull();
    const names = m![1].split(",").map((x) => x.trim().split(/\s+as\s+/).pop()!);
    for (const n of ["default", "mount", "render", "VERSION", "PAYLOAD_VERSION"]) expect(names).toContain(n);
  });

  it("has a default export object with a render function, and the named exports", async () => {
    const mod = (await import(/* @vite-ignore */ built)) as Record<string, unknown>;
    expect(typeof (mod.default as { render?: unknown })?.render).toBe("function");
    expect(typeof mod.mount).toBe("function");
    expect(typeof mod.render).toBe("function");
    expect(typeof mod.VERSION).toBe("string");
    expect(mod.PAYLOAD_VERSION).toBe("0.3");
  });

  it("makes no network call, stores nothing in the browser and stays under 2,500 kB", () => {
    const text = readFileSync(built, "utf8");
    for (const word of ["localStorage", "sessionStorage", "indexedDB", "XMLHttpRequest", "new WebSocket", "fetch(", "eval(", "importScripts", "navigator.sendBeacon"]) {
      expect(text.includes(word), word).toBe(false);
    }
    expect(/[^.\w]import\(/.test(text)).toBe(false);
    expect(statSync(built).size).toBeLessThan(2500 * 1024);
  });

  it("carries d3-force and its licence", () => {
    const licences = readFileSync(resolve(built, "../THIRD_PARTY_LICENSES.txt"), "utf8");
    expect(licences).toMatch(/d3-force@3\.0\.0\s+ISC/);
  });

  it("does nothing at import when the page has no viewer element", async () => {
    await import(/* @vite-ignore */ built);
    expect((window as unknown as { okasa?: unknown }).okasa).toBeUndefined();
  });
});
