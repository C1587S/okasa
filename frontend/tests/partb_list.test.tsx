/**
 * Canvas part C, item 9 (part B's own list): the math track key names the index, and a note on a group or an edge shows
 * the note mark on the canvas.
 */
import { readFileSync } from "node:fs";
import { resolve } from "node:path";
import { afterEach, beforeAll, describe, expect, it } from "vitest";
import { cleanup, waitFor } from "@testing-library/react";
import { mount, type ViewerHandle } from "../src/mount";
import type { ViewPayload } from "../src/payload";
import { keyTitle } from "../src/TrackKey";
import { trackById } from "../src/tracks";
import { installDomMocks } from "./helpers";

const load = (f: string) => JSON.parse(readFileSync(resolve(process.cwd(), "../tests/fixtures/view-0.3", f), "utf8")) as ViewPayload;
const plan = load("synthetic_plan.payload.json");
const schemaStyle = load("schema_style.payload.json");

beforeAll(installDomMocks);
let handle: ViewerHandle | null = null;
afterEach(() => {
  handle?.destroy();
  handle = null;
  cleanup();
  document.body.replaceChildren();
});

describe("the track key of the math face", () => {
  it("names the index of a dimension track, and keeps name (role) elsewhere", () => {
    const t = trackById(plan, "dim:district")!;
    expect(keyTitle(t, "notation", 1, plan.dims)).toBe("Track 1: index a (district)");
    expect(keyTitle(t, "table", 1, plan.dims)).toBe("district (target)");
  });

  it("prints it in the key of the math theme", async () => {
    const el = document.createElement("div");
    document.body.appendChild(el);
    handle = mount(el, plan, { state: { collapsed: [], tracks: ["dim:district"], theme: "math" } });
    await waitFor(() => expect(el.querySelector(".okasa-trackkey .dn-tk-name")?.textContent).toBe("Track 1: index a (district)"), { timeout: 15000 });
  }, 30000);
});

describe("a note on a group shows the note mark", () => {
  it("in the header of the group", async () => {
    const el = document.createElement("div");
    document.body.appendChild(el);
    handle = mount(el, schemaStyle, { state: { collapsed: [], notes: { kind: "Check the normalization first." } } });
    await waitFor(() => expect(el.querySelector('.react-flow__node[data-id="kind::head"] .dn-note-mark')).not.toBeNull(), { timeout: 15000 });
    expect(el.querySelector<HTMLElement>('.react-flow__node[data-id="kind::head"] .dn-note-mark')!.title).toBe("Check the normalization first.");
  }, 30000);
});
