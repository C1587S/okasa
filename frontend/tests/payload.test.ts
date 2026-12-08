import { existsSync, readFileSync } from "node:fs";
import { resolve } from "node:path";
import { afterEach, beforeAll, describe, expect, it } from "vitest";
import { mount, type ViewerHandle } from "../src/index";
import { PAYLOAD_VERSION, checkPayloadVersion, type ViewPayload } from "../src/payload";
import { installDomMocks, samplePayload } from "./helpers";

const fixtures = import.meta.glob("../../tests/fixtures/view-0.3/*.payload.json", { eager: true, import: "default" }) as Record<string, ViewPayload>;
const old = import.meta.glob("../../tests/fixtures/view/*.payload.json", { eager: true, import: "default" }) as Record<string, ViewPayload>;

beforeAll(installDomMocks);
let handle: ViewerHandle | null = null;
afterEach(() => {
  handle?.destroy();
  handle = null;
  document.body.replaceChildren();
});

describe("version guard", () => {
  it("reads payload 0.3", () => {
    expect(PAYLOAD_VERSION).toBe("0.3");
    expect(checkPayloadVersion(samplePayload())).toEqual({ ok: true });
  });

  it("accepts every 0.3 fixture that Python wrote", () => {
    expect(Object.keys(fixtures).length).toBeGreaterThanOrEqual(4);
    for (const [name, p] of Object.entries(fixtures)) expect(checkPayloadVersion(p), name).toEqual({ ok: true });
  });

  it("accepts a patch level of the same major.minor", () => {
    expect(checkPayloadVersion({ payload_version: "0.3.1" }).ok).toBe(true);
  });

  it("refuses version 0.2 with the text message", () => {
    expect(Object.keys(old).length).toBeGreaterThan(0);
    for (const p of Object.values(old)) {
      const r = checkPayloadVersion(p);
      expect(r).toEqual({
        ok: false,
        message: "This viewer reads payload version 0.3. The payload has version 0.2. Update okasa or the viewer.",
      });
    }
  });

  it("shows the message as text, not the canvas, for a 0.2 payload", () => {
    const el = document.createElement("div");
    document.body.appendChild(el);
    handle = mount(el, Object.values(old)[0]);
    const box = el.querySelector(".okasa-message");
    expect(box?.getAttribute("role")).toBe("alert");
    expect(box?.textContent).toBe("This viewer reads payload version 0.3. The payload has version 0.2. Update okasa or the viewer.");
    expect(el.querySelector(".react-flow")).toBeNull();
  });

  it("refuses another minor or major with a clear message", () => {
    for (const v of ["0.1", "0.2", "0.4", "1.0", "1.2.0"]) {
      const r = checkPayloadVersion({ payload_version: v });
      expect(r.ok).toBe(false);
      if (!r.ok) {
        expect(r.message).toContain("0.3");
        expect(r.message).toContain(v);
      }
    }
  });

  it("refuses missing, malformed and non-object payloads", () => {
    expect(checkPayloadVersion({}).ok).toBe(false);
    expect(checkPayloadVersion({ payload_version: 0.3 }).ok).toBe(false);
    expect(checkPayloadVersion({ payload_version: "abc" }).ok).toBe(false);
    expect(checkPayloadVersion(null).ok).toBe(false);
    expect(checkPayloadVersion([]).ok).toBe(false);
    expect(checkPayloadVersion("0.3").ok).toBe(false);
  });
});

describe("the manifest names the payload version (Python reads it there)", () => {
  const post = readFileSync(resolve(process.cwd(), "scripts/postbuild.mjs"), "utf8");

  it("postbuild reads the version from the one constant of payload.ts", () => {
    expect(post).toContain("src/payload.ts");
    expect(post).not.toMatch(/const PAYLOAD_VERSION = "\d/);
    const m = /export const PAYLOAD_VERSION = "(\d+\.\d+)";/.exec(readFileSync(resolve(process.cwd(), "src/payload.ts"), "utf8"));
    expect(m?.[1]).toBe(PAYLOAD_VERSION);
  });

  it("the committed manifest says the version the source reads", () => {
    const path = resolve(process.cwd(), "../src/okasa/_static/viewer/manifest.json");
    expect(existsSync(path)).toBe(true);
    expect(JSON.parse(readFileSync(path, "utf8")).payload_version).toBe(PAYLOAD_VERSION);
  });
});
