/**
 * Round 6, M6: the memory track under max RSS, the CPU note and the not-stored lines of the Run section.
 * All data is synthetic.
 */
import { afterEach, beforeAll, describe, expect, it } from "vitest";
import { cleanup, render } from "@testing-library/react";
import { Inspector, resolveSelection } from "../src/Inspector";
import { ViewerContext } from "../src/parts";
import { normalizePayload } from "../src/normalize";
import type { RunField, RunView } from "../src/payload";
import { installDomMocks, samplePayload } from "./helpers";

beforeAll(installDomMocks);
afterEach(() => {
  cleanup();
  document.body.innerHTML = "";
});

const NOTE = "256 MiB of 4 GiB requested · peak of one task, sampled";

function baseRun(): RunView {
  return {
    fields: [
      { label: "state", value: "COMPLETED" },
      { label: "max RSS", value: "256.0 MiB", note: "268,435,456 B · peak of one task, sampled" },
      { label: "source", value: "sacct, read 2026-11-29 · synthetic" },
    ],
    synthetic: true,
  };
}

function runSection(patch: (r: RunView) => void): Element {
  const p = normalizePayload(samplePayload());
  const run = baseRun();
  patch(run);
  p.nodes!.find((n) => n.id === "mean")!.run = run;
  const ctx = { payload: p, themeName: "paper", tokens: p.themes?.paper, face: "card" as const, vertical: false, detail: "full" as const, icons: null, tracks: [] as string[], toggleTrack() {}, marks: {}, notes: {}, hl: null, rowMarkOf: () => undefined, selected: null, toggleGroup() {}, select() {}, announce() {} };
  const { container } = render(
    <ViewerContext.Provider value={ctx}>
      <Inspector payload={p} selection={resolveSelection(p, "mean")} />
    </ViewerContext.Provider>,
  );
  return container.querySelector(".dn-run")!;
}

const rss = (r: RunView): RunField => r.fields!.find((f) => f.label === "max RSS")!;
const row = (run: Element, label: string) => Array.from(run.querySelectorAll(".dn-kv-row")).find((x) => x.querySelector("dt")!.textContent === label)!;

describe("memory ratio", () => {
  it("draws a track filled to the ratio, with the percent 8 px to its right", () => {
    const run = runSection((r) => Object.assign(rss(r), { note: NOTE, ratio: 0.0625, percent: "6 %", over: false }));
    const r = row(run, "max RSS");
    expect(r.querySelector(".dn-run-note")!.textContent).toBe(NOTE);
    expect(r.querySelector(".dn-membar-box")!.getAttribute("width")).toBe("161");
    expect(r.querySelector(".dn-membar-fill")!.getAttribute("width")).toBe("10");
    expect(Array.from(r.querySelectorAll(".dn-membar-text")).map((t) => t.textContent)).toEqual(["6 %"]);
    expect(r.querySelector(".dn-membar-over")).toBeNull();
  });

  it("draws a full bar, the percent and over request above 100 %", () => {
    const run = runSection((r) => Object.assign(rss(r), { ratio: 1.5, percent: "150 %", over: true }));
    expect(run.querySelector(".dn-membar-fill")!.getAttribute("width")).toBe("160");
    expect(Array.from(run.querySelectorAll(".dn-membar-text")).map((t) => t.textContent)).toEqual(["150 %", "over request"]);
    expect(run.querySelector(".dn-membar-over")).not.toBeNull();
  });

  it("draws no track without a ratio", () => {
    const run = runSection(() => {});
    expect(run.querySelector(".dn-membar")).toBeNull();
    expect(row(run, "max RSS").textContent).toContain("256.0 MiB");
  });
});

describe("CPU used note", () => {
  it("prints the note under its row", () => {
    const run = runSection((r) => r.fields!.splice(1, 0, { label: "CPU used", value: "14.0 CPU h (TotalCPU)", note: "80 % of allocated" }));
    expect(row(run, "CPU used").querySelector(".dn-run-note")!.textContent).toBe("80 % of allocated");
  });

  it("prints nothing when the note is null", () => {
    const run = runSection((r) => r.fields!.splice(1, 0, { label: "CPU used", value: "14.0 CPU h (TotalCPU)", note: null }));
    expect(row(run, "CPU used").querySelector(".dn-run-note")).toBeNull();
  });
});

describe("not-stored lines", () => {
  it("prints the not-stored line last", () => {
    const run = runSection((r) => (r.not_stored = "Not stored: per-task memory curve"));
    expect(Array.from(run.querySelectorAll(".dn-run-stored-line")).map((l) => l.textContent)).toEqual(["Not stored: per-task memory curve"]);
    expect(run.lastElementChild!.className).toBe("dn-run-stored");
  });

  it("adds the on-request line when set", () => {
    const run = runSection((r) => {
      r.not_stored = "Not stored: per-task memory curve";
      r.stored_on_request = "Stored on request: stdout";
    });
    expect(Array.from(run.querySelectorAll(".dn-run-stored-line")).map((l) => l.textContent)).toEqual(["Not stored: per-task memory curve", "Stored on request: stdout"]);
  });

  it("prints neither when absent", () => {
    expect(runSection(() => {}).querySelector(".dn-run-stored")).toBeNull();
  });
});
