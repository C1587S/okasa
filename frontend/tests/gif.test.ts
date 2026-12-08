/** The GIF encoder of the trace motion: header, frames, loop block, stable bytes and a round trip through a decoder. */
import { describe, expect, it } from "vitest";
import { buildPalette, GifWriter, lzwEncode, parseHex, quantize } from "../src/gif";

const THEME = ["#F7F5F0", "#FFFFFF", "#1F2D3D", "#55636F", "#D3D8DE", "#7B3FF2", "#008030", "#980028"];
const palette = buildPalette(THEME, [
  [0, 2],
  [0, 5],
]);

/** A plain GIF LZW decoder, written from the format description. It checks the encoder, not the other way round. */
function lzwDecode(data: Uint8Array, minCode: number, count: number): number[] {
  const clear = 1 << minCode;
  const eoi = clear + 1;
  let size = minCode + 1;
  let dict: number[][] = [];
  const reset = () => {
    dict = [];
    for (let i = 0; i < clear; i++) dict.push([i]);
    dict.push([], []);
    size = minCode + 1;
  };
  reset();
  const out: number[] = [];
  let acc = 0;
  let bits = 0;
  let at = 0;
  let prev: number[] | null = null;
  while (out.length < count + 1) {
    while (bits < size && at < data.length) {
      acc |= data[at++] << bits;
      bits += 8;
    }
    if (bits < size) throw new Error("ran out of bits");
    const code = acc & ((1 << size) - 1);
    acc >>>= size;
    bits -= size;
    if (code === clear) {
      reset();
      prev = null;
      continue;
    }
    if (code === eoi) break;
    let entry: number[];
    if (code < dict.length) entry = dict[code];
    else if (prev) entry = [...prev, prev[0]];
    else throw new Error("bad code");
    out.push(...entry);
    if (prev && dict.length < 4096) {
      dict.push([...prev, entry[0]]);
      if (dict.length === 1 << size && size < 12) size++;
    }
    prev = entry;
  }
  return out;
}

interface Parsed {
  width: number;
  height: number;
  table: number;
  loop: boolean;
  frames: { delay: number; indices: number[] }[];
  trailer: boolean;
}

function parse(b: Uint8Array): Parsed {
  const text = String.fromCharCode(...b.slice(0, 6));
  expect(text).toBe("GIF89a");
  const width = b[6] | (b[7] << 8);
  const height = b[8] | (b[9] << 8);
  const table = 2 << (b[10] & 7);
  let at = 13 + table * 3;
  const out: Parsed = { width, height, table, loop: false, frames: [], trailer: false };
  let delay = 0;
  while (at < b.length) {
    const tag = b[at++];
    if (tag === 0x3b) {
      out.trailer = at === b.length;
      break;
    }
    if (tag === 0x21) {
      const label = b[at++];
      const start = at;
      if (label === 0xf9) delay = b[start + 2] | (b[start + 3] << 8);
      if (label === 0xff && String.fromCharCode(...b.slice(start + 1, start + 12)) === "NETSCAPE2.0") out.loop = b[start + 13] === 1 && b[start + 14] === 0 && b[start + 15] === 0;
      while (b[at] !== 0) at += b[at] + 1;
      at++;
    } else if (tag === 0x2c) {
      const w = b[at + 4] | (b[at + 5] << 8);
      const h = b[at + 6] | (b[at + 7] << 8);
      const min = b[at + 9];
      at += 10;
      const data: number[] = [];
      while (b[at] !== 0) {
        data.push(...b.slice(at + 1, at + 1 + b[at]));
        at += b[at] + 1;
      }
      at++;
      out.frames.push({ delay, indices: lzwDecode(Uint8Array.from(data), min, w * h) });
    } else throw new Error(`unknown block ${tag}`);
  }
  return out;
}

function frame(w: number, h: number, paint: (x: number, y: number) => [number, number, number]): Uint8ClampedArray {
  const px = new Uint8ClampedArray(w * h * 4);
  for (let y = 0; y < h; y++) {
    for (let x = 0; x < w; x++) {
      const [r, g, b] = paint(x, y);
      px.set([r, g, b, 255], (y * w + x) * 4);
    }
  }
  return px;
}

describe("palette", () => {
  it("has 256 colours and starts with the canvas colour", () => {
    expect(palette).toHaveLength(256);
    expect(palette[0]).toEqual([0xf7, 0xf5, 0xf0]);
    expect(palette.some((c) => c[0] === 0x7b && c[1] === 0x3f && c[2] === 0xf2)).toBe(true);
  });
  it("is the same for the same colours", () => {
    expect(buildPalette(THEME, [[0, 2]])).toEqual(buildPalette(THEME, [[0, 2]]));
  });
  it("reads hex and refuses other text", () => {
    expect(parseHex("#abc")).toEqual([170, 187, 204]);
    expect(parseHex("red")).toBeNull();
  });
  it("maps a pixel to its nearest colour", () => {
    const idx = quantize([0x1f, 0x2d, 0x3d, 255, 250, 250, 250, 255], palette);
    expect(palette[idx[0]]).toEqual([0x1f, 0x2d, 0x3d]);
    expect(palette[idx[1]][0]).toBeGreaterThan(240);
  });
});

describe("GifWriter", () => {
  const w = 24;
  const h = 16;
  const make = () => {
    const g = new GifWriter(w, h, palette);
    g.addFrame(frame(w, h, () => [0xf7, 0xf5, 0xf0]), 5);
    g.addFrame(frame(w, h, (x) => (x < 12 ? [0x1f, 0x2d, 0x3d] : [0x7b, 0x3f, 0xf2])), 8);
    g.addFrame(frame(w, h, (x, y) => ((x + y) % 2 ? [0, 0x80, 0x30] : [0xf7, 0xf5, 0xf0])), 30);
    return g.finish();
  };

  it("writes the GIF89a header, the size, a 256 colour table and the trailer", () => {
    const p = parse(make());
    expect(p.width).toBe(w);
    expect(p.height).toBe(h);
    expect(p.table).toBe(256);
    expect(p.trailer).toBe(true);
  });
  it("counts its frames and keeps one delay for each", () => {
    const p = parse(make());
    expect(p.frames.map((f) => f.delay)).toEqual([5, 8, 30]);
  });
  it("asks the player to loop forever", () => {
    expect(parse(make()).loop).toBe(true);
  });
  it("gives equal bytes for equal input", () => {
    expect(Array.from(make())).toEqual(Array.from(make()));
  });
  it("decodes to the pixels it was given", () => {
    const p = parse(make());
    const left = palette[p.frames[1].indices[0]];
    const right = palette[p.frames[1].indices[w - 1]];
    expect(left).toEqual([0x1f, 0x2d, 0x3d]);
    expect(right).toEqual([0x7b, 0x3f, 0xf2]);
    expect(p.frames[0].indices.every((i) => i === p.frames[0].indices[0])).toBe(true);
  });
  it("raises a delay below 2 hundredths to 2", () => {
    const g = new GifWriter(2, 2, palette);
    g.addFrame(new Uint8ClampedArray(16).fill(255), 0);
    expect(parse(g.finish()).frames[0].delay).toBe(2);
  });
  it("refuses a frame of the wrong size and a short palette", () => {
    const g = new GifWriter(2, 2, palette);
    expect(() => g.addFrame(new Uint8ClampedArray(4), 5)).toThrow();
    expect(() => new GifWriter(2, 2, palette.slice(0, 8))).toThrow();
  });
});

describe("lzwEncode", () => {
  it("round trips a long noisy run through the table limit, with clear codes", () => {
    let s = 12345;
    const data = new Uint8Array(30000).map(() => {
      s = (s * 1103515245 + 12345) & 0x7fffffff;
      return (s >> 16) % 7 === 0 ? (s >> 8) & 255 : (s >> 8) & 3;
    });
    const back = lzwDecode(lzwEncode(data, 8), 8, data.length);
    expect(back).toEqual(Array.from(data));
  });
  it("round trips one pixel, a flat field and a ramp", () => {
    for (const data of [Uint8Array.of(7), new Uint8Array(5000).fill(3), Uint8Array.from({ length: 700 }, (_, i) => i % 256)]) {
      expect(lzwDecode(lzwEncode(data, 8), 8, data.length)).toEqual(Array.from(data));
    }
  });
});
