# Alert limits

Every limit in [`backend/app/rules.py`](../backend/app/rules.py) comes from a source below. The
sources give the numbers. Deciding which number is a "warning" and which is "critical" is our own
judgment, explained in the last column. These limits are for a demo, not professional advice.

## Tilapia

| Measurement | Level | Limit | What the source says |
|---|---|---|---|
| Oxygen | Warning | below 2.5 mg/L | Keeping oxygen above 2.0 to 2.5 mg/L gave no extra growth [1] |
| Oxygen | Critical | below 1 mg/L | Keep ponds above 1 mg/L: long periods below it slow metabolism and growth, and may weaken disease resistance [1] |
| pH | Warning | outside 6 to 9 | Tilapia do best at pH 6 to 9 [1] |
| pH | Critical | outside 5 to 10 | Tilapia can survive pH 5 to 10 [1] |
| Un-ionized ammonia | Warning | 0.08 mg/L or more | Fish begin to eat less at 0.08 mg/L [1] |
| Un-ionized ammonia | Critical | 0.2 mg/L or more | With long exposure, first deaths may begin at 0.2 mg/L [1] |
| Temperature | Warning | below 20 °C | Serious disease outbreaks are most frequent below 68 °F [1] |
| Temperature | Critical | below 17 °C | Tilapia generally stop feeding below 63 °F (17.2 °C) [1] |
| Temperature | Warning | above 36 °C | Preferred range is 31 to 36 °C, and 42 °C is lethal [2] |

## African catfish

| Measurement | Level | Limit | What the source says |
|---|---|---|---|
| Oxygen | Warning | below 3 mg/L | Fingerlings and adults need at least 3 ppm [3] |
| Oxygen | Critical | 2 mg/L or less | Oxygen must be above 2 mg/L [4] |
| Temperature | Warning | below 24 °C | Below 24 °C, reduce feed to 80% of normal [4] |

These are weaker than the tilapia limits. Source 3 says the needs of this species are not fully
known and calls its table a guideline. Source 4 is a draft standard for biofloc tanks, not ponds.
Catfish also breathe air, so low oxygen is less urgent for them than for tilapia.

## Not covered

- **Turbidity:** we found no limit we could cite, so there is no alert.
- **Catfish pH and ammonia:** Pond 4 does not measure them.
- **High temperature for catfish:** our sources give a best range, not a harmful limit.

## Devices

These limits are in [`backend/app/device_rules.py`](../backend/app/device_rules.py). They are only
for the tilapia in the simulated ponds.

| Rule | Limit | Source |
|---|---|---|
| Start the aerator without asking | When the oxygen alert is critical | Keep ponds above 1 mg/L [1] |
| Ask a person to start the aerator | When the oxygen alert is a warning | No extra growth above 2.0 to 2.5 mg/L [1] |
| Length of an aerator run | 60 minutes, then check again | **Our own choice, no source** |
| No feeding | Oxygen below 3 mg/L | Stop feeding below 3.0 ppm [5] |
| Smaller meal | Oxygen from 3 to 5 mg/L | Reduce feeding from 3.0 to 5.0 ppm [5]. It does not say by how much. Half is our own choice |
| No feeding | Open ammonia alert | Reduce or stop feeding while ammonia stays high [5] |
| Feed per day | 2% of the total fish weight | 1 to 2% for fish over 100 g in semi-intensive ponds [6] |
| Meals per day | 2 | 2 for this size [6] |
| Time between meals | 4 hours | 4 to 5 hours [5] |

- Source 5 is about tanks with recirculated water, not ponds.
- Some cells in source 6 are merged, so we may have misread the row for fish over 100 g. The 2% also
  fits another FAO table for this size, which lists 1.5 to 4.1%
  ([table 23](https://www.fao.org/fileadmin/user_upload/affris/img/Niletilapia_table/table_23.pdf)).
- The number and weight of the fish in the simulated ponds are made up.

## Ammonia unit

`ammonia_mg_l` means **un-ionized ammonia (NH3)**, because the limits use it. Many sensors and test
kits report total ammonia instead, which is a much larger number. A device must convert it, using
its pH and temperature, before sending it.

## Timing

These are engineering choices, tested on the replayed catfish data. They are not from a fish
farming source.

- **A rule uses the median of the last 10 minutes.** Reacting to every one-minute value below 3 mg/L
  would have opened 72 oxygen alerts in ten days. The median opens 3: one dip of almost 4 hours and
  two short ones.
- **A problem is over after 10 minutes back within the limit.** Without this, one cold morning would
  have sent 4 alerts instead of 1.

## Sources

1. Popma, T. and Masser, M. (1999). *Tilapia: Life History and Biology.* SRAC Publication No. 283,
   pages 3 and 4.
   [PDF](https://shellfish.ifas.ufl.edu/wp-content/uploads/Tilapia-Culture_SRAC_0283.pdf)
2. FAO (2009). *Oreochromis niloticus.* Cultured aquatic species fact sheets. Text by Rakocy, J. E.
   Section "Habitat and biology".
   [Page](https://www.fao.org/fishery/docs/CDrom/aquaculture/I1129m/file/en/en_niletilapia.htm)
3. FAO. *Mass production of fry and fingerlings of the African catfish Clarias gariepinus*,
   Table 3.II. [Page](https://www.fao.org/4/AC182E/AC182E03.htm)
4. BSN (2024). RSNI3 6484-6:2024, *Ikan lele (Clarias sp.), Bagian 6: Pembesaran dengan teknologi
   bioflok*, Table 2. Draft. [PDF](https://bsn.go.id/uploads/attachment/rsni3_6484-6.pdf)
5. North Central Regional Aquaculture Center (2003). *Feeding Tilapia in Intensive Recirculating
   Systems.* Fact Sheet Series #114.
   [PDF](https://extension.rwfm.tamu.edu/wp-content/uploads/sites/8/2013/09/NCRAC-Fact-Sheet-Series-No.-114-Feeding-Tilapia-in-Intensive-Recirculating-Systems.pdf)
6. FAO. *Feeding table for tilapia using formulated feed under semi-intensive farming in pond*,
   Table 24.
   [PDF](https://www.fao.org/fileadmin/user_upload/affris/img/Niletilapia_table/table_24.pdf)
