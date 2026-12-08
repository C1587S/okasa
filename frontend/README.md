# Okasa viewer

The interactive viewer of okasa. TypeScript, React, React Flow (`@xyflow/react`) and ELK (`elkjs`).
Python builds a view payload (version 0.2). The viewer reads it and draws it. It never draws glyphs itself.

Users never need Node. The built files are committed in `src/okasa/_static/viewer/`.

## Rebuild

```sh
cd frontend
npm ci
npm run build
```

or `make frontend` from the repository root.

The build writes four files into `src/okasa/_static/viewer/`:

| File | Content |
| --- | --- |
| `viewer.js` | One minified ES module with every dependency inlined |
| `viewer.css` | One style sheet |
| `THIRD_PARTY_LICENSES.txt` | Name, version, license and license text of every bundled package |
| `manifest.json` | Viewer version, payload version, size and sha256 of the two files |

Two builds give the same bytes. Commit the four files together with `package-lock.json`.

## Develop and test

```sh
npm run dev         # dev page with the sample payload
npm test            # Vitest
npm run typecheck   # tsc
npm run demo        # write _review/viewer/sample.html, a self-contained page
```

`make frontend-test` runs the tests from the repository root.

## Features and keys

Legend, dimension trace (click a chip), trace motion (a marker walks one open track, with export to WebM or GIF), search (`/` or `Ctrl+K`), face styles (`card`, `compact`, `block`), direction, collapse all and expand all, SVG and PNG export.

Function groups fold to one node (`2.0`, `4 steps`). `View > Layer bands by level` draws a band for each processing level when the payload has `levels`. A payload with `diff` dims the unchanged steps, prints `Δ` on the changed ones and allows no track.

| Key | Action |
| --- | --- |
| Arrow keys | On a node: go to the nearest neighbour along the edges |
| Enter, Space | Select a node. Open or close a group |
| Esc | Clear the trace, then the selection |
| `f` `l` `i` `d` `t` `?` | Fit, legend, inspector, direction, theme, help |

`mount(el, payload, { height })` sets the height of a container that has none. The default is 560 px. A host can also set the CSS variable `--okasa-height`.
The URL hash and the widget `view_state` use `face_style`. The legend and inspector state sit beside the view state in the hash and are not part of it.

## Rules

- No network at runtime. No CDN, no remote fonts, no `fetch`, no web worker.
- Every payload string is hostile. Text goes in as React text nodes. SVG assets are sanitized again before use.
- Colours, fonts and dash patterns come from `payload.themes`. The viewer writes them as `--d-*` CSS variables.
