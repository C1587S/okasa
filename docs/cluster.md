# Cluster

This page shows how to run okasa in Docker and Apptainer, and how to use Jupyter on a compute node.

The files are `Dockerfile` and `apptainer/okasa.def` at the repository root. Run all commands from the repository root.

These commands have not been tested. Check them on your system.

## Docker

Build the image:

```bash
make docker
```

This is the same as:

```bash
docker build -t okasa:1.0.0 .
```

Render a spec. The command mounts the current folder at `/work`.

```bash
docker run --rm -v "$PWD":/work okasa:1.0.0 render /work/docs/tutorial/monthly.yaml --layout lanes -o /work/out.svg
```

- The image runs `okasa` as its entry point.
- It runs as user 1000.
- It has the `data` and `parquet` extras.

## Apptainer

Build the image:

```bash
apptainer build okasa.sif apptainer/okasa.def
```

Without root:

```bash
apptainer build --fakeroot okasa.sif apptainer/okasa.def
```

From the Docker image:

```bash
apptainer build okasa.sif docker-daemon://okasa:1.0.0
```

Render a spec:

```bash
apptainer exec okasa.sif okasa render spec.yaml --layout lanes -o out.svg
```

To inspect a data file, bind its folder into the container. okasa reads only the metadata.

```bash
apptainer exec --bind /path/to/data:/data okasa.sif okasa inspect /data/file.zarr
```

## Jupyter on a compute node

Build the Jupyter image from `okasa.sif`:

```bash
apptainer build okasa-jupyter.sif apptainer/okasa-jupyter.def
```

On the compute node:

```bash
apptainer exec okasa-jupyter.sif jupyter lab --no-browser --port 8888 --ip 127.0.0.1
```

On your machine, open a tunnel through the login host:

```bash
ssh -N -L 8888:<node>:8888 <user>@<login-host>
```

Open `http://127.0.0.1:8888` in a browser. Use the token that Jupyter prints.
