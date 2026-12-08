/**
 * A small GIF89a encoder for the exported trace motion. One global palette of 256 colours built from the theme, LZW
 * compression, one delay per frame, loop forever. No dependency. Pure: bytes in, bytes out, so equal input gives equal
 * bytes.
 */

export type Rgb = readonly [number, number, number];

/** `#rgb` or `#rrggbb` to a triple, or null. */
export function parseHex(text: string): Rgb | null {
  const m = /^#([0-9a-f]{3}|[0-9a-f]{6})$/i.exec(text.trim());
  if (!m) return null;
  const h = m[1].length === 3 ? [...m[1]].map((c) => c + c).join("") : m[1];
  return [parseInt(h.slice(0, 2), 16), parseInt(h.slice(2, 4), 16), parseInt(h.slice(4, 6), 16)];
}

const mix = (a: Rgb, b: Rgb, t: number): Rgb => [Math.round(a[0] + (b[0] - a[0]) * t), Math.round(a[1] + (b[1] - a[1]) * t), Math.round(a[2] + (b[2] - a[2]) * t)];

/**
 * The palette of a figure: the theme colours first, then ramps between them, because edges and text are drawn with
 * anti-aliasing. Exactly 256 entries. The first entry is the first colour given, which a caller makes the canvas colour.
 * `ramps` names pairs of colours by index in `colors`.
 */
export function buildPalette(colors: readonly string[], ramps: readonly (readonly [number, number])[] = []): Rgb[] {
  const base: Rgb[] = [];
  const seen = new Set<string>();
  const add = (c: Rgb) => {
    const k = c.join(",");
    if (!seen.has(k) && base.length < 256) {
      seen.add(k);
      base.push(c);
    }
  };
  const parsed = colors.map((c) => parseHex(c));
  for (const c of parsed) if (c) add(c);
  add([255, 255, 255]);
  add([0, 0, 0]);
  const solid = parsed.filter((c): c is Rgb => !!c);
  // Ramps use the room that is left, evenly split between the pairs. A pair names two indexes of `colors`.
  const pairs = ramps.map(([i, j]) => [parsed[i], parsed[j]] as const).filter((p): p is readonly [Rgb, Rgb] => !!p[0] && !!p[1]);
  if (pairs.length > 0) {
    const steps = Math.max(2, Math.min(24, Math.floor((256 - base.length) / pairs.length)));
    for (const [a, b] of pairs) for (let i = 1; i < steps; i++) add(mix(a, b, i / steps));
  } else if (solid.length > 1) {
    for (let i = 1; i < 12; i++) add(mix(solid[0], solid[1], i / 12));
  }
  while (base.length < 256) base.push(base[base.length - 1] ?? [0, 0, 0]);
  return base;
}

/** The index of the nearest palette colour for every pixel of an RGBA buffer. A cache keeps equal colours cheap. */
export function quantize(rgba: ArrayLike<number>, palette: readonly Rgb[], cache: Map<number, number> = new Map()): Uint8Array {
  const n = Math.floor(rgba.length / 4);
  const out = new Uint8Array(n);
  for (let i = 0; i < n; i++) {
    const r = rgba[i * 4];
    const g = rgba[i * 4 + 1];
    const b = rgba[i * 4 + 2];
    const key = (r << 16) | (g << 8) | b;
    let idx = cache.get(key);
    if (idx === undefined) {
      let best = Infinity;
      idx = 0;
      for (let p = 0; p < palette.length; p++) {
        const dr = palette[p][0] - r;
        const dg = palette[p][1] - g;
        const db = palette[p][2] - b;
        const d = dr * dr + dg * dg + db * db;
        if (d < best) {
          best = d;
          idx = p;
          if (d === 0) break;
        }
      }
      cache.set(key, idx);
    }
    out[i] = idx;
  }
  return out;
}

/** GIF flavoured LZW: codes of 3 to 12 bits, packed from the low bit, a clear code first and an end code last. */
export function lzwEncode(indices: Uint8Array, minCodeSize: number): Uint8Array {
  const clear = 1 << minCodeSize;
  const eoi = clear + 1;
  const out: number[] = [];
  let acc = 0;
  let bits = 0;
  let size = minCodeSize + 1;
  const emit = (code: number) => {
    acc |= code << bits;
    bits += size;
    while (bits >= 8) {
      out.push(acc & 255);
      acc >>>= 8;
      bits -= 8;
    }
  };
  let dict = new Map<number, number>();
  let next = eoi + 1;
  emit(clear);
  if (indices.length > 0) {
    let prefix = indices[0];
    for (let i = 1; i < indices.length; i++) {
      const c = indices[i];
      const key = (prefix << 8) | c;
      const hit = dict.get(key);
      if (hit !== undefined) {
        prefix = hit;
        continue;
      }
      emit(prefix);
      dict.set(key, next++);
      if (next > 1 << size && size < 12) size++;
      if (next === 4096) {
        emit(clear);
        dict = new Map();
        next = eoi + 1;
        size = minCodeSize + 1;
      }
      prefix = c;
    }
    emit(prefix);
    // The decoder adds one entry for this code too. It may need one more bit for the end code.
    next++;
    if (next > 1 << size && size < 12) size++;
  }
  emit(eoi);
  if (bits > 0) out.push(acc & 255);
  return Uint8Array.from(out);
}

const word = (n: number) => [n & 255, (n >> 8) & 255];

/** Writes frames one at a time, so a long animation never holds every frame. */
export class GifWriter {
  private chunks: number[][] = [];
  private frames = 0;
  private cache = new Map<number, number>();

  constructor(
    readonly width: number,
    readonly height: number,
    private palette: readonly Rgb[],
    loops = 0,
  ) {
    if (palette.length !== 256) throw new Error("The palette needs 256 colours");
    if (width < 1 || height < 1 || width > 65535 || height > 65535) throw new Error("Bad size");
    const head: number[] = [...Array.from("GIF89a", (c) => c.charCodeAt(0)), ...word(width), ...word(height), 0xf7, 0, 0];
    for (const [r, g, b] of palette) head.push(r, g, b);
    // The Netscape block: loop count 0 is forever.
    head.push(0x21, 0xff, 0x0b, ...Array.from("NETSCAPE2.0", (c) => c.charCodeAt(0)), 3, 1, ...word(loops), 0);
    this.chunks.push(head);
  }

  get frameCount(): number {
    return this.frames;
  }

  /** `rgba` is `width * height * 4` bytes. `delayCs` is in hundredths of a second, at least 2. */
  addFrame(rgba: ArrayLike<number>, delayCs: number): void {
    if (rgba.length !== this.width * this.height * 4) throw new Error("The frame does not match the size");
    const delay = Math.max(2, Math.min(65535, Math.round(delayCs)));
    const indices = quantize(rgba, this.palette, this.cache);
    const body = lzwEncode(indices, 8);
    const out: number[] = [0x21, 0xf9, 4, 0x04, ...word(delay), 0, 0, 0x2c, 0, 0, 0, 0, ...word(this.width), ...word(this.height), 0, 8];
    for (let i = 0; i < body.length; i += 255) {
      const part = body.subarray(i, i + 255);
      out.push(part.length);
      for (const b of part) out.push(b);
    }
    out.push(0);
    this.chunks.push(out);
    this.frames++;
  }

  finish(): Uint8Array {
    const total = this.chunks.reduce((s, c) => s + c.length, 1);
    const bytes = new Uint8Array(total);
    let at = 0;
    for (const c of this.chunks) {
      bytes.set(c, at);
      at += c.length;
    }
    bytes[at] = 0x3b;
    return bytes;
  }
}
