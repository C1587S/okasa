# icon_pack_storms

A user icon pack with three original icons: `storm`, `track` and `gauge`. Synthetic. It shows the pack format and is used by the tests.

| File | Content |
| --- | --- |
| `pack.yaml` | id `storms`, the three icons, the alias `cyclone`, fallback `geometric` |
| `storm.svg` | tropical cyclone: a ring with two arms |
| `track.svg` | storm track: a path through three positions |
| `gauge.svg` | tide gauge: a graduated staff above a water surface |

The icons use a 24 grid, one stroke of 1.5 and `currentColor` only.

```bash
okasa icons check examples/icon_pack_storms --strict
okasa icons sheet --pack examples/icon_pack_storms -o storms.svg
```

In Python, load the folder and name an icon by `pack:id`:

```python
import okasa as dt
from okasa.icons import load_pack

load_pack("examples/icon_pack_storms")
flow = dt.Flow("Synthetic storm ensemble")
flow.data("storms", dims=["storm", "time"], icon="storms:storm")
flow.data("grid", dims=["lat", "lon"], concept="raster")  # from the fallback pack
flow.to_html("storms.html", icons="storms")
```

An id the pack does not draw, such as `raster`, comes from the fallback pack.
