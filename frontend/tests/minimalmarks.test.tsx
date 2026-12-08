/**
 * The row faces keep their change marks at minimal detail. Python sends the change column in
 * the minimal default of `options.columns`, and the face draws what the columns name.
 */
import { readFileSync } from "node:fs";
import { resolve } from "node:path";
import { afterEach, beforeAll, describe, expect, it } from "vitest";
import { cleanup, waitFor } from "@testing-library/react";
import { mount, type ViewerHandle } from "../src/mount";
import type { ViewPayload } from "../src/payload";
import { rowMarks } from "../src/rowfacts";
import { installDomMocks } from "./helpers";

const schemaStyle = JSON.parse(readFileSync(resolve(process.cwd(), "../tests/fixtures/view-0.3/schema_style.payload.json"), "utf8")) as ViewPayload;

beforeAll(installDomMocks);
let handle: ViewerHandle | null = null;
afterEach(() => {
  handle?.destroy();
  handle = null;
  cleanup();
  document.body.replaceChildren();
});

const cell = (el: HTMLElement, row: string, c: string) => el.querySelector<HTMLElement>(`.react-flow__node [data-row="${row}"] .dn-c-${c}`)?.textContent ?? null;

describe("change marks at minimal detail", () => {
  it("the payload names the change column for both detail levels", () => {
    expect(schemaStyle.options?.columns?.minimal).toEqual(["name", "size", "change"]);
    expect(schemaStyle.options?.columns?.full).toContain("change");
  });

  it("the table face draws the entry mark, the source note and the exit mark, and no dtype", async () => {
    const el = document.createElement("div");
    document.body.appendChild(el);
    handle = mount(el, schemaStyle, { state: { collapsed: [], detail: "minimal" } });
    await waitFor(() => expect(el.querySelectorAll(".react-flow__node").length).toBeGreaterThan(5), { timeout: 15000 });
    expect(cell(el, "aggregated#admin", "entry")).toBe("Σ");
    expect(cell(el, "aggregated#admin", "from")).toBe("← region");
    expect(cell(el, "out#quantile", "entry")).toBe("+");
    const leaving = [...rowMarks(schemaStyle)].find(([id, m]) => m.leaves && el.querySelector(`.react-flow__node [data-row="${id}"]`));
    expect(leaving).toBeDefined();
    expect(cell(el, leaving![0], "exit")).toBe("−");
    expect(cell(el, "weights#region", "dtype")).toBe("");
  }, 30000);
});
