# Household survey

Synthetic data. Values are illustrative. Eight surveyed households give the mean number of people per household in two districts, weighted by their expansion factors.

| File | Content |
| --- | --- |
| `data.py` | Makes every other file except `spec.yaml`, from one seed |
| `data/households.csv` | District, people and expansion factor of each household |
| `spec.yaml` | The flow |
| `worked.yaml` | The same steps on the values of the survey |

Run from this folder:

```bash
python data.py
okasa show spec.yaml --brief
okasa render worked.yaml -o survey.svg
```

See the page [household survey](../../docs/examples/household-survey.md).
