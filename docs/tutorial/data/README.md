# Data of the tutorial

Synthetic data. Values are illustrative.

The script `data.py` makes every file here, and the two files in the folder
`scratch/` of the tutorial. To make them again, run `python data.py` from the
tutorial folder. Every run gives the same bytes.

| File | Columns | Rows | Chapter |
| --- | --- | ---: | --- |
| `daily.csv` | `city, date, temp_c` | 1,095 | 1 |
| `towns.csv` | `town, region, population_k, july_mean_c` | 10 | 2 |
| `hot_days.csv` | `model, year, hot_days` | 50 | 3 |
| `stations.csv` | `station, july_mean_c` | 12 | 4 |
| `station_regions.csv` | `station, region` | 10 | 4 |
| `months/2025-01.csv` to `2025-12.csv` | `city, date, temp_c` | 84 to 93 each | 5, 6 |

The daily values of each city and month average exactly to the monthly mean of that
city, because the noise of each month sums to zero. The three cities are A, B and C.
