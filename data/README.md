# Datasets

Download the full files here by hand. Git ignores them. **Before using one, check its licence,
columns, sampling rate and whether the values look measured:** two of the datasets below did not.

## Used: catfish ponds, Nigeria (replay)

[Sensor Based Aquaponics Fish Pond Datasets](https://www.kaggle.com/datasets/ogbuokiriblessing/sensor-based-aquaponics-fish-pond-datasets)
by Blessing Ogbuokiri and others, described in
[Udanor et al., 2022](https://doi.org/10.1016/j.dib.2022.108400).
Licence: [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/).

The app replays a small extract, [`simulator/catfish_pond7_2021-07.csv`](../simulator/catfish_pond7_2021-07.csv):
African catfish (*Clarias gariepinus*), pond 7, 21 to 30 July 2021.

**Changes we made:**
- One row per minute: the median of about three readings taken 20 seconds apart.
- Sensor error codes (`-127`) and physically impossible values are blank. Nothing is filled in.
- Only temperature, oxygen and turbidity are kept. The authors later
  [reported the pH and ammonia sensors as unreliable](https://pmc.ncbi.nlm.nih.gov/articles/PMC10585617/).
- Oxygen is read as mg/L, as the paper says. The file header says g/ml, which is not possible.

**Known limits:**
- Oxygen is noisy: 8% of the raw readings are above 20 mg/L, which is doubtful. We keep them.
- Most rows of ponds 1 and 2 are identical, and pond 5 is missing from the download.
- Elsewhere in the files, pH falls below zero and there are gaps of days or weeks.

To rebuild the extract, unzip the download into `data/nigeria-catfish-ponds/`, then run this from
the repository root:

```
python simulator/prepare_replay.py data/nigeria-catfish-ponds/IoTPond7.csv
```

## Rejected: tilapia ponds, Montería

Both are described as hourly sensor readings. We checked the values and do not use them.

| Dataset | What we found |
|---|---|
| [3g2b4sh65m](https://data.mendeley.com/datasets/3g2b4sh65m) | About one value per month, joined by straight lines. In 4,023 of 4,382 hourly steps, no sensor changes |
| [dgdr2kfbyt](https://data.mendeley.com/datasets/dgdr2kfbyt) | NumPy's random generator with seed 42 reproduces all 17,380 sensor values |

To repeat the second check (needs `pandas`, `numpy` and `openpyxl`):

```python
import numpy as np, pandas as pd

df = pd.read_excel("data/Monteria_Aquaculture_Data.xlsx")
np.random.seed(42)
for column, mean, spread in [
    ("Temperature", 27.3, 0.6), ("Dissolved_Oxygen", 6.9, 0.6), ("pH", 7.83, 0.21), ("Turbidity", 3.31, 0.43),
]:
    print(column, np.allclose(df[column], np.random.normal(mean, spread, len(df)), rtol=0, atol=1e-9))
```

## Planned: photo evaluation

[MatsyaDx-BD fish diseases](https://data.mendeley.com/datasets/sxkynv9t7n/2). Carp only, so results
may not apply to other fish. Not checked yet.
