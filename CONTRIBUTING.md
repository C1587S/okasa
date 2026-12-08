# Contributing

This page shows how to set up okasa and what to check before a change is done.

## Setup

To work on okasa itself, clone the repository and install it with [uv](https://docs.astral.sh/uv/).

```bash
git clone https://github.com/C1587S/okasa && cd okasa
uv sync --all-extras
uv run okasa --version
```

- `uv sync --extra data` installs one extra in place of all of them.
- Use `uv` for every Python command (`uv run`, `uv build`).

## Before a change is done

```bash
uv run pytest
make lint typecheck
uv run mkdocs build --strict
```

All three must pass. `make format` fixes style.

The tests also check the docs. Every field of the spec models must appear in [spec format](docs/reference/spec.md), and the marked code blocks in the docs must run.

## Build the wheel

```bash
make build smoke
```

- `make build` runs `uv build`. It writes the wheel and the source distribution to `dist/`.
- `make smoke` installs the wheel in a fresh environment, renders one figure and runs the CLI.

To use the wheel in another environment, install the file:

```bash
uv venv
uv pip install "dist/okasa-1.0.0-py3-none-any.whl[data,export]"
```

The import name is `okasa`.

## Add a layout, a glyph or a node type

- Layout: follow [write a layout](docs/write-a-layout.md). A layout needs a docstring, `supports` and `options`. It needs a test that runs `check_scene` and `check_svg` on every example. It must not import another layout. A layout that needs execution facts or run records sets `needs`.
- Glyph: the section "Add a glyph" of the same guide. Register it with `register_glyph`, give it a docstring and add a test.
- Node type: follow [write a node type](docs/write-a-node-type.md). A node type changes looks only. It must not change the science of a node.
- Regenerate the gallery with `uv run okasa gallery` after a change that moves figures.

## Rebuild the viewer

The interactive viewer is in `frontend/`. Node is a development tool only. Users never need it.

```bash
make frontend
```

- The command runs `npm ci` and `npm run build` in `frontend/`.
- It writes `viewer.js`, `viewer.css`, `THIRD_PARTY_LICENSES.txt` and `manifest.json` into `src/okasa/_static/viewer/`.
- The built files are committed. Commit them together with the source change and `package-lock.json`.
- `make frontend-test` runs the viewer tests.

See `frontend/README.md`.

## Commits

Use [Conventional Commits](https://www.conventionalcommits.org/).

- Write the subject in the imperative mood. Keep it under 72 characters.
- Example: `feat(layouts): add steps layout`.
- Types: `feat`, `fix`, `docs`, `test`, `refactor`, `chore`.
- Do not mention tools or assistants.

## Data

- Never add real research data.
- Use synthetic fixtures and label them as synthetic.
- No code may call the network at run time.

## Docs style

- Start each page with one sentence that says what it is for.
- Use simple, formal English and short sentences.
- Do not use semicolons.
- Prefer lists, tables and code to paragraphs.
- Show a runnable example before the options. Run every command that you document.

## Stability

okasa follows the [stability policy](docs/reference/stability.md). A change to a frozen name, flag, format or key needs a deprecation first and waits for 2.0. Mark a new surface that is not ready to freeze as experimental.

## License

okasa is licensed under Apache-2.0. A contribution is licensed under the same terms, as section 5 of the [licence](LICENSE) states. Add a third-party component only under a licence that allows this, and record it in [THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md).
