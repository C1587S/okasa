# Third-party notices

okasa is licensed under the Apache License 2.0. See `LICENSE` and `NOTICE`.

The okasa package includes the third-party material below. Each part keeps its own licence. The Apache License does not apply to it. Paths are given inside the installed package. In the source archive they start with `src/`.

## Summary

| Component | Version | Licence | Where |
| --- | --- | --- | --- |
| elkjs | 0.12.2 | EPL-2.0 OR GPL-3.0-or-later | `okasa/_static/viewer/viewer.js` |
| React, React DOM, scheduler, use-sync-external-store | 19.3.1, 19.3.1, 0.28.0, 1.7.0 | MIT | `okasa/_static/viewer/viewer.js` |
| @xyflow/react, @xyflow/system | 12.12.1, 0.0.84 | MIT | `okasa/_static/viewer/viewer.js`, `viewer.css` |
| zustand, classcat | 4.5.7, 5.0.5 | MIT | `okasa/_static/viewer/viewer.js` |
| d3-color, d3-dispatch, d3-drag, d3-force, d3-interpolate, d3-quadtree, d3-selection, d3-timer, d3-transition, d3-zoom | 3.x | ISC | `okasa/_static/viewer/viewer.js` |
| d3-ease | 3.0.2 | BSD-3-Clause | `okasa/_static/viewer/viewer.js` |
| rolldown runtime helpers | 1.3.4 | MIT | `okasa/_static/viewer/viewer.js` |
| STIX Two Math, outline subset | 2.13 | OFL-1.1 | `okasa/math/data/okasa-math-outlines.json` |
| Lato Bold, letter outlines in the wordmark | 2.015 | OFL-1.1 | `docs/assets/brand/` (source archive only) |

## The interactive viewer

`okasa/_static/viewer/viewer.js` and `viewer.css` are a build of the okasa viewer with the packages above. `okasa/_static/viewer/THIRD_PARTY_LICENSES.txt` holds the copyright notice and the full licence text of each package. That file is generated at build time from the packages that are in the bundle.

### elkjs

The viewer includes elkjs 0.12.2. elkjs is the Eclipse Layout Kernel compiled to JavaScript. It is in `viewer.js` in minified form. Its code is not changed.

- Copyright (c) 2017 Kiel University and others.
- Copyright (c) 2021 Kiel University and others.
- Licence: Eclipse Public License 2.0. The licence text is in `THIRD_PARTY_LICENSES.txt`.
- Secondary Licenses: "This Source Code may also be made available under the following Secondary Licenses when the conditions for such availability set forth in the Eclipse Public License v. 2.0 are satisfied: GPL-3.0 which is available at https://www.gnu.org/licenses/gpl-3.0-standalone.html."
- Source code: the source code of elkjs is available under the Eclipse Public License 2.0 at https://github.com/kieler/elkjs (tag `0.12.2`) and as the npm package `elkjs@0.12.2`. The Java source of the Eclipse Layout Kernel it is built from is at https://github.com/eclipse/elk (release line 0.12).
- The two copyright headers of elkjs stand at the top of `viewer.js`, as they appear in its source.
- elkjs is not licensed under the Apache License. okasa uses it through its public interface.
- The compiled elkjs code includes parts of the Eclipse Modeling Framework and Xtext (Eclipse Public License 2.0) and of the GWT runtime and Guava (Apache License 2.0), as elkjs distributes them.

### React and the other MIT, ISC and BSD packages

Their copyright notices and licence texts are in `THIRD_PARTY_LICENSES.txt`. d3-ease includes easing equations by Robert Penner under the BSD 3-Clause licence.

### rolldown

A few lines of `viewer.js` are runtime helpers that the rolldown bundler writes into its output. Copyright (c) 2024-present VoidZero Inc. & Contributors. MIT licence. The text is in `THIRD_PARTY_LICENSES.txt`.

## Math outlines

`okasa/math/data/okasa-math-outlines.json` holds the outlines and metrics of 275 glyphs of STIX Two Math 2.13, in another format. It is a Modified Version of the Font Software under the SIL Open Font License 1.1.

- Copyright 2001-2021 The STIX Fonts Project Authors (https://github.com/stipub/stixfonts).
- The licence text is in `okasa/math/data/OFL.txt`.
- This file is licensed under the SIL Open Font License 1.1 only.
- STIX Fonts and STIX Two are trademarks of The Institute of Electrical and Electronics Engineers, Inc.

## Brand wordmark

The okasa wordmark and the lockups in `docs/assets/brand/` hold the letters of the word "okasa" in Lato Bold 2.015, converted to outlines. No font file ships. The outlines are artwork, not Font Software.

- Copyright (c) 2011-2015 by tyPoland Lukasz Dziedzic (http://www.typoland.com/) with Reserved Font Name "Lato".
- Lato is licensed under the SIL Open Font License 1.1. The licence text is at https://openfontlicense.org.
- `scripts/brand/make_brand.py` makes the outlines from the font.

## Original work

The okasa mark and the icon packs in `okasa/icons/packs/` (geometric, math and open) are original work of the okasa project. They are licensed under the Apache License 2.0, like the rest of okasa. The same holds for the example pack in `examples/icon_pack_storms/`.

## Dependencies that are not included

okasa installs these packages from the package index. They are not included in the okasa package. Each one is under its own licence.

| Package | Licence |
| --- | --- |
| pydantic, pydantic-core, annotated-types, typing-inspection | MIT |
| typing-extensions | PSF-2.0 |
| PyYAML | MIT |
| rich, markdown-it-py, mdurl | MIT |
| Pygments | BSD-2-Clause |

The extras add xarray, zarr, h5netcdf, h5py, dask, pandas, pyarrow, anywidget, resvg-py, typst, prov and tomli, with their own dependencies. All of them are under permissive licences (MIT, BSD, ISC, Apache-2.0 or PSF-2.0).

## Fonts named in figures

Figures name fonts such as Inter, Helvetica and STIX Two Text by name only. No font file is included. The math outline subset above is the only font data.
