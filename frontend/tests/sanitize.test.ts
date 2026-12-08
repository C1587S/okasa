import { readdirSync, readFileSync } from "node:fs";
import { resolve } from "node:path";
import { describe, expect, it } from "vitest";
import type { ViewPayload } from "../src/payload";
import { isSafeValue, sanitizeSvg, sanitizedClone } from "../src/sanitize";
import { samplePayload } from "./helpers";

const wrap = (inner: string, attrs = "") =>
  `<svg xmlns="http://www.w3.org/2000/svg" xmlns:xlink="http://www.w3.org/1999/xlink" viewBox="0 0 10 10" ${attrs}>${inner}</svg>`;

function html(svg: SVGSVGElement | null): string {
  return svg ? new XMLSerializer().serializeToString(svg) : "";
}

describe("sanitizeSvg", () => {
  it("keeps plain shapes", () => {
    const out = sanitizeSvg(wrap('<g><rect x="1" y="1" width="4" height="4" fill="#FFFFFF" stroke="#1F2D3D"/><path d="M0 0L5 5"/></g>'));
    const s = html(out);
    expect(s).toContain("<rect");
    expect(s).toContain("<path");
    expect(s).toContain('viewBox="0 0 10 10"');
  });

  it("drops script elements and their text", () => {
    const s = html(sanitizeSvg(wrap('<script>alert(1)</script><rect width="1" height="1"/>')));
    expect(s).not.toContain("script");
    expect(s).not.toContain("alert");
    expect(s).toContain("<rect");
  });

  it("drops on* attributes", () => {
    const s = html(sanitizeSvg(wrap('<rect width="1" height="1" onload="alert(1)" onclick="alert(2)" onmouseover="x()"/>', 'onload="alert(3)"')));
    expect(s).not.toMatch(/on\w+=/);
    expect(s).not.toContain("alert");
  });

  it("drops foreignObject with its HTML content", () => {
    const s = html(sanitizeSvg(wrap('<foreignObject width="10" height="10"><div xmlns="http://www.w3.org/1999/xhtml"><img src="x" onerror="alert(1)"/></div></foreignObject><circle r="2"/>')));
    expect(s).not.toContain("foreignObject");
    expect(s).not.toContain("img");
    expect(s).not.toContain("div");
    expect(s).toContain("<circle");
  });

  it("drops image, use, a and any external href", () => {
    const s = html(
      sanitizeSvg(
        wrap(
          '<image href="https://evil.example/x.png" width="1" height="1"/><use xlink:href="#a"/><use href="https://evil.example/s.svg#a"/>' +
            '<a href="javascript:alert(1)"><text>click</text></a><rect width="1" height="1" href="https://evil.example" xlink:href="https://evil.example"/>',
        ),
      ),
    );
    for (const bad of ["<image", "<use", "<a ", "<a>", "href", "evil.example", "javascript"]) expect(s).not.toContain(bad);
    expect(s).toContain("<rect");
  });

  it("drops style attributes and style elements", () => {
    const s = html(sanitizeSvg(wrap('<style>rect{fill:url(https://evil.example/x)}</style><rect width="1" height="1" style="fill:red;background:url(//evil.example)"/>')));
    expect(s).not.toContain("style");
    expect(s).not.toContain("evil.example");
  });

  it("keeps local url(#id) references and drops external ones", () => {
    const ok = html(sanitizeSvg(wrap('<defs><clipPath id="c"><rect width="5" height="5"/></clipPath></defs><rect width="9" height="9" clip-path="url(#c)"/>')));
    expect(ok).toContain('clip-path="url(#c)"');
    const bad = html(sanitizeSvg(wrap('<rect width="9" height="9" fill="url(https://evil.example/p#x)" stroke="url(&quot;//evil.example/a&quot;)" clip-path="url(data:image/svg+xml;base64,AAAA)"/>')));
    expect(bad).not.toContain("evil.example");
    expect(bad).not.toContain("data:");
    expect(bad).not.toContain("fill=");
  });

  it("drops javascript: values in allowed attributes", () => {
    const s = html(sanitizeSvg(wrap('<rect width="1" height="1" fill="javascript:alert(1)" stroke=" JaVa&#x0A;script:alert(1)"/>')));
    expect(s.toLowerCase()).not.toContain("javascript");
    expect(s).not.toContain("fill=");
  });

  it("returns null for broken XML, a wrong root and empty input", () => {
    expect(sanitizeSvg("<svg><rect></svg>")).toBeNull();
    expect(sanitizeSvg('<html xmlns="http://www.w3.org/1999/xhtml"><body/></html>')).toBeNull();
    expect(sanitizeSvg("")).toBeNull();
    expect(sanitizeSvg("not xml")).toBeNull();
  });

  it("returns null for an element in a foreign namespace at the root", () => {
    expect(sanitizeSvg('<svg xmlns="http://example.com/other"><rect/></svg>')).toBeNull();
  });

  it("never moves nodes from the parsed document", () => {
    const out = sanitizeSvg(wrap('<rect width="1" height="1"/>'))!;
    expect(out.ownerDocument).toBe(document);
  });

  it("keeps text content in text elements only", () => {
    const s = html(sanitizeSvg(wrap('<text x="1" y="2">label &lt;b&gt;</text><g>stray</g>')));
    expect(s).toContain("label &lt;b&gt;");
    expect(s).not.toContain("stray");
  });

  it("handles every asset of the sample fixture", () => {
    const p = samplePayload();
    for (const text of Object.values(p.assets ?? {})) {
      const el = sanitizedClone(text);
      expect(el).not.toBeNull();
      expect(el?.getAttribute("viewBox")).toBeTruthy();
    }
  });
});

describe("use of a stored outline", () => {
  const glyph = '<path id="fg3d" d="M0 0L5 0L5 5Z"/>';
  const uses = (svg: SVGSVGElement | null) => (svg ? Array.from(svg.getElementsByTagNameNS("http://www.w3.org/2000/svg", "use")) : []);

  it("keeps a use that places a path of the asset's own defs, with its transform and the group's paint", () => {
    const out = sanitizeSvg(wrap(`<defs>${glyph}</defs><g color="#1F2D3D" fill="currentColor"><use href="#fg3d" transform="translate(1 2) scale(0.016)"/></g>`));
    const [use] = uses(out);
    expect(use.getAttribute("href")).toBe("#fg3d");
    expect(use.getAttribute("transform")).toBe("translate(1 2) scale(0.016)");
    expect(use.hasAttribute("fill")).toBe(false);
    expect(use.parentElement?.getAttribute("fill")).toBe("currentColor");
    expect(out?.querySelector("defs > path")?.getAttribute("id")).toBe("fg3d");
  });

  it("refuses an external URL", () => {
    const s = html(sanitizeSvg(wrap(`<defs>${glyph}</defs><use href="https://evil.example/s.svg#fg3d"/><use href="//evil.example/s.svg#fg3d"/><use href="s.svg#fg3d"/>`)));
    expect(s).not.toContain("<use");
    expect(s).not.toContain("evil.example");
  });

  it("refuses a data: URL", () => {
    const s = html(sanitizeSvg(wrap(`<defs>${glyph}</defs><use href="data:image/svg+xml;base64,PHN2Zy8+#fg3d"/><use href=" #fg3d"/>`)));
    expect(s).not.toContain("<use");
    expect(s).not.toContain("data:");
  });

  it("refuses xlink:href, also to a local path and beside a local href", () => {
    const s = html(sanitizeSvg(wrap(`<defs>${glyph}</defs><use xlink:href="#fg3d"/><use xlink:href="#fg3d" href="#fg3d"/>`)));
    expect(s).not.toContain("<use");
    expect(s).not.toContain("xlink");
  });

  it("refuses an id that the asset does not hold", () => {
    const s = html(sanitizeSvg(wrap(`<defs>${glyph}</defs><use href="#fg41"/><use href="#"/><use/>`)));
    expect(s).not.toContain("<use");
  });

  it("refuses a target that is not a path inside defs, or that is named twice", () => {
    const s = html(
      sanitizeSvg(
        wrap(
          '<defs><path id="twice" d="M0 0L1 1Z"/><path id="twice" d="M0 0L2 2Z"/><rect id="box" width="1" height="1"/></defs>' +
            '<path id="loose" d="M0 0L1 1Z"/><use href="#twice"/><use href="#box"/><use href="#loose"/>',
          'id="root"',
        ),
      ),
    );
    expect(s).not.toContain("<use");
    expect(html(sanitizeSvg(wrap('<defs><path id="root" d="M0 0Z"/></defs><use href="#root"/>', 'id="root"')))).not.toContain("<use");
  });

  it("refuses a use nested in the target of a use, and a use inside defs", () => {
    const s = html(
      sanitizeSvg(
        wrap(
          `<defs>${glyph}<g id="grp"><use href="#fg3d"/></g><path id="holder" d="M0 0Z"><use href="#fg3d"/></path><use id="inner" href="#fg3d"/></defs>` +
            '<use href="#grp"/><use href="#holder"/><use href="#inner"/>',
        ),
      ),
    );
    expect(s).not.toContain("<use");
  });

  it("keeps every use of the 0.3 fixtures, whose outlines are stored once per asset", () => {
    const dir = resolve(process.cwd(), "../tests/fixtures/view-0.3");
    let placed = 0;
    for (const f of readdirSync(dir).filter((x) => x.endsWith(".payload.json"))) {
      const p = JSON.parse(readFileSync(resolve(dir, f), "utf8")) as ViewPayload;
      for (const text of Object.values(p.assets ?? {})) {
        const before = (text.match(/<use /g) ?? []).length;
        expect(uses(sanitizeSvg(text)).length).toBe(before);
        placed += before;
      }
    }
    expect(placed).toBeGreaterThan(0);
  });
});

describe("isSafeValue", () => {
  it("allows plain values", () => {
    expect(isSafeValue("fill", "#1F2D3D")).toBe(true);
    expect(isSafeValue("stroke-dasharray", "4 3")).toBe(true);
    expect(isSafeValue("fill", "url(#grad)")).toBe(true);
    expect(isSafeValue("clip-path", "url('#c-1')")).toBe(true);
  });
  it("refuses url() outside fill, stroke and clip-path, and remote url()", () => {
    expect(isSafeValue("d", "url(#a)")).toBe(false);
    expect(isSafeValue("fill", "url(http://x)")).toBe(false);
    expect(isSafeValue("fill", "url(#a) url(http://x)")).toBe(false);
    expect(isSafeValue("fill", "url(//x)")).toBe(false);
  });
});
