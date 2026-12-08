/**
 * Canvas part C, item 5 (critic C5): two tracks differ by their mark, single and double stroke. Below 100 % the strokes
 * keep their screen width, so the two lines of a double stroke do not close up. The key is not zoomed.
 */
import { readFileSync } from "node:fs";
import { resolve } from "node:path";
import { afterEach, beforeAll, describe, expect, it } from "vitest";
import { cleanup, waitFor } from "@testing-library/react";
import { mount, type ViewerHandle } from "../src/mount";
import type { ViewPayload } from "../src/payload";
import { installDomMocks } from "./helpers";

const css = readFileSync(resolve(process.cwd(), "src/faces.css"), "utf8");
const schemaStyle = JSON.parse(readFileSync(resolve(process.cwd(), "../tests/fixtures/view-0.3/schema_style.payload.json"), "utf8")) as ViewPayload;

beforeAll(installDomMocks);
let handle: ViewerHandle | null = null;
afterEach(() => {
  handle?.destroy();
  handle = null;
  cleanup();
  document.body.replaceChildren();
});

describe("the double stroke of a track keeps its gap when zoomed out", () => {
  it("scales the widths of the casing and of the gap by --dn-zk, and the key keeps 1", () => {
    expect(css).toMatch(/\.dn-link\.dn-double \.dn-link-casing \{[^}]*stroke-width: calc\(4px \* var\(--dn-zk, 1\)\)/);
    expect(css).toMatch(/\.dn-link\.dn-double \.dn-link-line \{[^}]*stroke-width: calc\(2px \* var\(--dn-zk, 1\)\)/);
    expect(css).toMatch(/\.dn-tk-sample \{[^}]*--dn-zk: 1;/);
  });

  it("sets --dn-zk to 1 / zoom below 100 %, and to 1 at or above it", async () => {
    const el = document.createElement("div");
    document.body.appendChild(el);
    handle = mount(el, schemaStyle, { state: { collapsed: [], tracks: ["dim:admin", "dim:region"], viewport: { x: 0, y: 0, zoom: 0.5 } } });
    const root = () => el.querySelector<HTMLElement>(".okasa-root")!;
    await waitFor(() => expect(el.querySelectorAll(".react-flow__node").length).toBeGreaterThan(5), { timeout: 15000 });
    await waitFor(() => expect(root().style.getPropertyValue("--dn-zk")).toBe("2"), { timeout: 8000 });
    handle.setState({ viewport: { x: 0, y: 0, zoom: 1.2 } });
    await waitFor(() => expect(root().style.getPropertyValue("--dn-zk")).toBe("1"), { timeout: 8000 });
  }, 40000);
});
