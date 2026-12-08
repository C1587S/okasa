import { readFileSync } from "node:fs";
import { resolve } from "node:path";
import { describe, expect, it } from "vitest";
import { render } from "@testing-library/react";
import { DimChip, ViewerContext } from "../src/parts";
import { tokensToCssVars } from "../src/tokens";
import { samplePayload } from "./helpers";

function lum(hex: string): number {
  const h = hex.replace("#", "");
  const c = [0, 2, 4].map((i) => parseInt(h.slice(i, i + 2), 16) / 255).map((x) => (x <= 0.03928 ? x / 12.92 : ((x + 0.055) / 1.055) ** 2.4));
  return 0.2126 * c[0] + 0.7152 * c[1] + 0.0722 * c[2];
}
export function contrast(a: string, b: string): number {
  const [x, y] = [lum(a), lum(b)].sort((m, n) => n - m);
  return (x + 0.05) / (y + 0.05);
}
/** What CSS `filter: grayscale(1)` does to a colour. */
function gray(hex: string): string {
  const h = hex.replace("#", "");
  const [r, g, b] = [0, 2, 4].map((i) => parseInt(h.slice(i, i + 2), 16));
  const v = Math.round(0.2126 * r + 0.7152 * g + 0.0722 * b);
  const s = v.toString(16).padStart(2, "0");
  return `#${s}${s}${s}`;
}

const payload = samplePayload();
const themes = Object.entries(payload.themes!);

describe("contrast of chip text", () => {
  it.each(themes)("%s: the role colour, the ink and the muted text have 4.5:1 on the chip background", (_name, t) => {
    const card = t.colors.card;
    for (const [role, r] of Object.entries(t.roles)) {
      expect(contrast(r.color, card), `role ${role}`).toBeGreaterThanOrEqual(4.5);
    }
    expect(contrast(t.colors.ink, card)).toBeGreaterThanOrEqual(4.5);
    expect(contrast(t.colors.muted, card)).toBeGreaterThanOrEqual(4.5);
  });

  it.each(themes)("%s: the lighter shades are NOT used for text, so they may be low (the bar and the outline only)", (_name, t) => {
    // This documents why the shade must not colour text: the lightest shade of some role falls below 4.5:1.
    const low = Object.values(t.roles).some((r) => (r.shades ?? []).some((s) => contrast(s, t.colors.card) < 4.5));
    expect(low).toBe(true);
  });

  it("colours the text of a chip with the role colour and only the bar and outline with the shade", () => {
    const t = payload.themes!.paper;
    const ctx = { payload, themeName: "paper" as const, tokens: t, face: "card" as const, vertical: false, detail: "full" as const, icons: null, tracks: [] as string[], toggleTrack() {}, marks: {}, notes: {}, hl: null, rowMarkOf: () => undefined, selected: null, toggleGroup() {}, select() {}, announce() {} };
    const { container } = render(
      <ViewerContext.Provider value={ctx}>
        <DimChip dim={{ name: "simulation", size: null, role: "ensemble", shade: 2 }} />
      </ViewerContext.Provider>,
    );
    const chip = container.querySelector<HTMLElement>(".dn-chip")!;
    expect(chip.style.getPropertyValue("--ct")).toBe("var(--d-role-ensemble)");
    expect(chip.style.getPropertyValue("--c")).toBe("var(--d-role-ensemble-2)");
    const vars = tokensToCssVars(t);
    expect(contrast(vars["--d-role-ensemble"], t.colors.card)).toBeGreaterThanOrEqual(4.5);
    // The stylesheet uses --ct for the text.
    const css = readFileSync(resolve(process.cwd(), "src/styles.css"), "utf8");
    expect(css).toMatch(/\.dn-chip-name \{[^}]*color: var\(--ct/);
  });
});

describe("contrast of dimmed text", () => {
  it.each(themes)("%s: a trace greys the face and keeps text at 3:1 or more on the dimmed face", (_name, t) => {
    // A dimmed node: grayscale filter, face fill = faint. Text is ink, muted or a role colour.
    const bg = t.colors.faint;
    const texts: [string, string][] = [["ink", t.colors.ink], ["muted", t.colors.muted], ...Object.entries(t.roles).map(([k, r]) => [`role ${k}`, r.color] as [string, string])];
    for (const [name, color] of texts) {
      expect(contrast(gray(color), gray(bg)), name).toBeGreaterThanOrEqual(3);
    }
  });

  it("dims without opacity: muted text and 0.75 px edge lines", () => {
    const css = readFileSync(resolve(process.cwd(), "src/styles.css"), "utf8") + readFileSync(resolve(process.cwd(), "src/faces.css"), "utf8");
    expect(css).not.toMatch(/dn-dim[^{]*\{[^}]*opacity/);
    expect(css).not.toMatch(/dn-dim[^{]*\{[^}]*filter/);
    expect(css).toMatch(/\.dn-edge\.dn-dim \.dn-edge-line \{\s*stroke-width: var\(--d-stroke-hair\)/);
    expect(css).toMatch(/\.react-flow__node\.dn-dim \.dn-node \*? ?\{?[^}]*color: var\(--d-muted\)/);
  });
});
