# Math notation

This page shows how to write notation in a spec and how the `math` theme typesets it.

## Typeset a flow

Save this synthetic flow as `demo.yaml`. The tutorial files in `docs/tutorial/` also draw in this style, as the end of this page shows.

<!-- example: notation-demo -->
```yaml
schema_version: "0.6"
kind: flow
id: notation_demo
title: Notation demo
subtitle: Synthetic. A weighted sum over regions.
dimensions:
  region: {size: 40, role: spatial, symbol: r}
  area: {role: target, symbol: a}
  time: {role: time, symbol: t}
symbols:
  - {symbol: \eta, label: weight exponent, value: "1"}
nodes:
  - id: x
    label: Values
    dims: [region, time]
    symbol: x
  - id: w
    label: Weights
    dims: [region, area]
    symbol: W
    normalization: per_source
  - id: apply
    kind: op
    label: Weighted sum
    inputs: [x, w]
    symbol: \sum_r
    transform: {contract: {region: area}}
    needs_normalization: per_source
    formula: y_{a,t} = \sum_r W_{r,a}\, x_{r,t}
    notes: ["The weights sum to $1$ over $a$ for each $r$."]
  - id: y
    label: Area values
    inputs: [apply]
    symbol: y
```

```bash
okasa render demo.yaml --theme math -o demo.svg
```

```text
wrote demo.svg (22,456 bytes)
```

![Notation demo](reference/figures/notation-demo.svg)

## Notation fields

| Field | On | Holds |
| --- | --- | --- |
| `symbol` | data and external nodes | The object, such as `W` or `c^{\mathrm{cc}},\ c^{\mathrm{nc}}` |
| `symbol` | operations | The operator, such as `\sum_r`. Up to 120 characters |
| `formula` | operations | One line, a list of lines, or cases |
| `dimensions.NAME.symbol` | the document | One index letter |
| `symbols` | the document | Symbols that are not index letters: `symbol`, `label` and an optional `value` |
| `needs` | operations | Conditions. A line with `=`, `<`, `>`, `\le`, `\ge`, `\in` or `\ne` is notation, else words |
| `notes` | every node | Prose. `$...$` holds notation |

A formula by cases draws one brace and one row per case:

```yaml
formula:
  lhs: \mathcal{R}_b\, v_{b}
  cases:
    - {value: '\operatorname{mean}_b v_b', when: recipe adding_up}
    - {value: '\operatorname{CE}_{\eta;b} v_b', when: recipe risk_aversion}
```

## TeX subset

okasa reads a small part of TeX. You need no TeX installation. Spaces are ignored. Use `\,` for a thin space.

| Write | Means |
| --- | --- |
| `_x`, `_{...}` and `^x`, `^{...}` | Subscript and superscript |
| `{...}` and `'` | Group and prime |
| Letters | Italic variables |
| Digits and `+ - = < > ( ) [ ] , ; : . / ! ?` | Upright |

<!-- generated: commands -->
| Group | Commands |
| --- | --- |
| Greek, italic | `\alpha` `\beta` `\gamma` `\delta` `\epsilon` `\varepsilon` `\zeta` `\eta` `\theta` `\vartheta` `\iota` `\kappa` `\lambda` `\mu` `\nu` `\xi` `\pi` `\rho` `\varrho` `\sigma` `\tau` `\upsilon` `\phi` `\varphi` `\chi` `\psi` `\omega` |
| Greek, upright | `\Gamma` `\Delta` `\Theta` `\Lambda` `\Xi` `\Pi` `\Sigma` `\Upsilon` `\Phi` `\Psi` `\Omega` |
| Large operators | `\sum` `\prod` `\int` |
| Binary | `\times` `\cdot` `\cap` `\cup` `\otimes` `\oplus` `\circ` `\setminus` `\pm` |
| Relations | `\in` `\notin` `\subset` `\subseteq` `\to` `\rightarrow` `\mapsto` `\leftarrow` `\gets` `\leftrightarrow` `\Rightarrow` `\le` `\leq` `\ge` `\geq` `\ne` `\neq` `\approx` `\equiv` `\sim` `\propto` `\mid` `\bowtie` |
| Ordinary | `\ldots` `\dots` `\cdots` `\forall` `\exists` `\infty` `\partial` `\nabla` `\emptyset` `\prime` |
| Delimiters | `\langle` `\lfloor` `\lceil` `\lvert` `\rangle` `\rfloor` `\rceil` `\rvert` `\{` `\}` `\|` |
| Alphabets | `\mathbb{A}`, `\mathcal{A}`, `\mathrm{word}` |
| Operator names | `\max` `\min` `\exp` `\log` `\arg` `\operatorname{word}` |
| Accents | `\bar` `\hat` `\tilde` |
| Spaces | `\,` `\:` `\>` `\;` `\!` `\ ` `\quad` `\qquad` |

Refused: `\text`, `\frac`, `\dfrac`, `\sqrt`, `\left`, `\right`, `\begin`, `\end`, `\over`, `\limits`, `\displaystyle`, `\color`, `\href`, `\def`, `\newcommand`, `\mathbf`, `\boldsymbol`, `\overbrace`, `\underbrace`.
<!-- /generated -->

- `\mathrm{...}` and `\operatorname{...}` take one word with no spaces.
- `\mathbb{E}` is the expectation operator.
- The words `mean`, `sum`, `min`, `max` and `median` before `[` or `_` stand for `\operatorname{word}`. So `mean[d ∈ m]` reads as `\operatorname{mean}_{d \in m}`.
- Formulas in Unicode also parse. `Σᵣ W[r,a] · x[r,…]` reads as `\sum_r W_{r,a} \cdot x_{r,\ldots}`.

## Six examples

![Six examples of notation, with their source](reference/figures/notation-examples.svg)

## Text that does not parse

A bad formula never stops a figure. okasa prints the source text in a monospace font and warns with the node, the command and the position. In Python, `okasa.math.formula(source, size=14, strict=True)` raises `MathError` instead.

In `demo.yaml`, change the formula of `apply` to `y_a = \frac{\sum_r x_r}{n}` and render again:

<!-- bad-formula -->
```bash
okasa render demo.yaml --theme math -o bad.svg
```

```text
okasa: note: notation: formula of 'apply': notation '\\frac{\\sum_r x_r}{n}' is not valid: command \frac is not allowed: a stacked fraction breaks the one-line row, write a \, / \, b at position 0
wrote bad.svg (21,273 bytes)
```

## Math style

`--theme math` draws the `notation` layout: objects, operators, signatures, definitions and a where block, top to bottom.

| Option | Values | Effect |
| --- | --- | --- |
| `part` | `all`, `diagram`, `definitions`, `where` | Draw one part. Default `all` |
| `stages` | stage tags or ids, such as `b` | Draw these stages only. A figure taller than a page warns and names the stages |
| `track` | One or two track ids, such as `dim:region`. Repeat `-O track=ID` | Underline the tracked index. See [viewer](viewer.md) |
| `stubs` | `auto`, `all`, `none` | An edge that is not drawn becomes a pair of names: `to X in d` at its source and `from X in b` at its target. `auto` does this for edges off the main path between stages that are not adjacent, and in a figure of more than 30 nodes as `all`. `all` does it for every edge off the main path that leaves its stage. An edge that leaves only some members of a brace is a pair in `auto` and `all`. `none` draws every edge |

From the folder `docs/tutorial/`:

```bash
okasa render towns.yaml --theme math --detail minimal -o towns-math.svg
```

```text
wrote towns-math.svg (23,606 bytes)
```

![towns.yaml in the math style](reference/figures/notation-towns.svg)

- A brace means that exactly one member runs. Its tip prints `one of <label>`, for example `one of recipe`. A bracket means that every member runs and prints `each of`.
- Index letters come from `dimensions.NAME.symbol`. A dimension without one gets a letter by a fixed rule, and a warning says which.
- An operation that removes an index its label does not name gets a warning.
- The theme has no role hue. The index letter and the printed name carry the role.

