# Grid to regions

Synthetic data. Values are illustrative. A 4 × 4 temperature grid is averaged into two regions. The border cuts two cells, and each cut cell counts in both regions by its share.

| File | Content |
| --- | --- |
| `data.py` | Makes every other file except `spec.yaml`, from one seed |
| `data/temperature.csv` | One temperature per cell |
| `data/shares.csv` | The share of each cell in each region |
| `spec.yaml` | The flow |
| `worked.yaml` | The same steps on the values of the grid |

Run from this folder:

```bash
python data.py
okasa show spec.yaml --brief
okasa render worked.yaml -o grid.svg
```

See the page [grid to regions](../../docs/examples/grid-regions.md).
