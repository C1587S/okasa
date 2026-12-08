# Hospital admissions

Synthetic data. Values are illustrative. Daily admissions of four hospitals become weekly counts of two districts, in one step.

| File | Content |
| --- | --- |
| `data.py` | Makes both data files, from one seed |
| `data/admissions.csv` | Admissions per hospital and day, for 14 days |
| `data/hospitals.csv` | The district of each hospital. The week of each day, `C` in the spec, comes from the dates and has no file |
| `spec.yaml` | The flow |

Run from this folder:

```bash
python data.py
okasa show spec.yaml --brief
okasa render spec.yaml --layout lanes -o admissions.svg
```

See the page [hospital admissions](../../docs/examples/hospital-admissions.md).
