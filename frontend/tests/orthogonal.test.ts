import { describe, expect, it } from "vitest";
import { roundedPath, WIRE_LANE, WIRE_RADIUS } from "../src/geometry";
import { elbowRoute } from "../src/links";

const R = { x: 1, y: 0 };
const D = { x: 0, y: 1 };
const orthogonal = (p: { x: number; y: number }[]) => p.every((q, i) => i === 0 || Math.abs(q.x - p[i - 1].x) < 0.01 || Math.abs(q.y - p[i - 1].y) < 0.01);

describe("orthogonal wires", () => {
  it("uses one radius and one lane", () => {
    expect(WIRE_RADIUS).toBe(6);
    expect(WIRE_LANE).toBe(12);
  });
  it("draws an elbow route as horizontal and vertical runs in every direction pair", () => {
    const ends = [{ x: 200, y: 80 }, { x: 200, y: -80 }, { x: -150, y: 60 }, { x: 5, y: 120 }, { x: -5, y: -120 }];
    for (const a of [R, D]) for (const b of [R, D]) for (const to of ends) {
      const p = elbowRoute({ x: 0, y: 0 }, a, to, b);
      expect(orthogonal(p)).toBe(true);
      expect(p[0]).toEqual({ x: 0, y: 0 });
      expect(p[p.length - 1]).toEqual(to);
    }
  });
  it("never writes a cubic command for a wire", () => {
    const d = roundedPath(elbowRoute({ x: 0, y: 0 }, R, { x: 100, y: 50 }, R), WIRE_RADIUS, 5);
    expect(d).not.toMatch(/C/);
  });
});
