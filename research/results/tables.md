# Tables generated from research/results (do not edit by hand)

## Table 1. Series in the frozen public snapshot

| Series | Source | Country | Stream | Reporting periods | Weeks | Weeks without a value | Longest gap (wk) | True zeros | Mean positivity (%) |
|---|---|---|---|---|---|---|---|---|---|
| PK_FLUNET_SENT | who_flunet | PK | sentinel | 2024-12-30 to 2026-11-08 | 97 | 24 (24.7%) | 5 | 0 | 8.0 |
| US_FLUNET_SENT | who_flunet | US | sentinel | 2024-12-30 to 2026-11-01 | 96 | 0 (0.0%) | 0 | 0 | 42.4 |
| US_FLUNET_NONSENT | who_flunet | US | nonsentinel | 2024-12-30 to 2026-11-01 | 96 | 0 (0.0%) | 0 | 0 | 7.5 |
| US_FLUVIEW_CLIN | cdc_fluview | US | undefined | 2023-10-01 to 2026-10-17 | 159 | 0 (0.0%) | 0 | 0 | 6.8 |
| US_FLUVIEW_PHL | cdc_fluview | US | undefined | 2023-10-01 to 2026-10-17 | 159 | 0 (0.0%) | 0 | 0 | 36.6 |
| PK_FLUNET_NONSENT | who_flunet | PK | nonsentinel | 2026-02-02 to 2026-11-08 | 40 | 25 (62.5%) | 14 | 0 | 8.1 |


## Table 2. Cross-source overlap (same country, different publisher)

| Series A | Series B | Aligned weeks | Pearson r | Mean |diff| (pp) | Max |diff| (pp) |
|---|---|---|---|---|---|
| US_FLUNET_SENT | US_FLUVIEW_CLIN | 94 | 0.8799 | 34.803 | 61.02 |
| US_FLUNET_SENT | US_FLUVIEW_PHL | 94 | 0.9986 | 0.279 | 11.16 |
| US_FLUNET_NONSENT | US_FLUVIEW_CLIN | 94 | 1.0000 | 0.008 | 0.32 |
| US_FLUNET_NONSENT | US_FLUVIEW_PHL | 94 | 0.8825 | 34.567 | 60.99 |


## Table 3. Alerts on real data (no perturbation)

| Series | VirusWatch (alerts / no decision per 100 wk) | Moving avg. (alerts / no decision per 100 wk) | Historical thr. (alerts / no decision per 100 wk) | Seasonal base. (alerts / no decision per 100 wk) |
|---|---|---|---|---|
| PK_FLUNET_SENT | 8.5 / 59.2 | 5.6 / 59.2 | 1.4 / 26.8 | 9.9 / 71.8 |
| US_FLUNET_SENT | 20.0 / 0.0 | 15.7 / 0.0 | 0.0 / 0.0 | 17.1 / 40.0 |
| US_FLUNET_NONSENT | 18.6 / 0.0 | 31.4 / 0.0 | 1.4 / 0.0 | 18.6 / 40.0 |
| US_FLUVIEW_CLIN | 12.8 / 0.0 | 25.6 / 0.0 | 8.3 / 0.0 | 15.0 / 21.1 |
| US_FLUVIEW_PHL | 19.5 / 0.0 | 15.8 / 0.0 | 11.3 / 0.0 | 31.6 / 21.1 |


## Table 4. Missingness, random (MCAR), pooled over independent series

| Missing | Handling | Method | False alerts /100 wk | Missed share (observed wk) | No decision /100 wk | Trend agreement (decided) | Trend no-decision share | Slope MAE (pp/wk) |
|---|---|---|---|---|---|---|---|---|
| 5% | kept missing | VirusWatch | 0.61 | 0.04 | 25.1 | 0.97 | 0.03 | 0.069 |
| 5% | kept missing | Moving avg. | 0.41 | 0.04 | 25.1 | 0.97 | 0.01 | 0.062 |
| 5% | zero-filled | VirusWatch | 5.25 | 0.02 | 0.0 | 0.90 | 0.00 | 0.129 |
| 5% | zero-filled | Moving avg. | 3.97 | 0.08 | 0.0 | 0.88 | 0.00 | 0.130 |
| 5% | interpolated (prospective) | VirusWatch | 3.97 | 0.01 | 0.0 | 0.98 | 0.00 | 0.064 |
| 5% | interpolated (prospective) | Moving avg. | 4.37 | 0.00 | 0.0 | 0.93 | 0.00 | 0.077 |
| 10% | kept missing | VirusWatch | 1.10 | 0.07 | 31.6 | 0.95 | 0.07 | 0.113 |
| 10% | kept missing | Moving avg. | 0.47 | 0.08 | 31.7 | 0.94 | 0.01 | 0.117 |
| 10% | zero-filled | VirusWatch | 5.48 | 0.03 | 0.0 | 0.81 | 0.00 | 0.231 |
| 10% | zero-filled | Moving avg. | 4.10 | 0.13 | 0.0 | 0.81 | 0.00 | 0.222 |
| 10% | interpolated (prospective) | VirusWatch | 4.20 | 0.02 | 0.0 | 0.96 | 0.00 | 0.101 |
| 10% | interpolated (prospective) | Moving avg. | 4.37 | 0.00 | 0.0 | 0.91 | 0.00 | 0.108 |
| 20% | kept missing | VirusWatch | 0.76 | 0.27 | 51.2 | 0.93 | 0.27 | 0.169 |
| 20% | kept missing | Moving avg. | 0.61 | 0.30 | 51.4 | 0.90 | 0.03 | 0.198 |
| 20% | zero-filled | VirusWatch | 6.26 | 0.11 | 0.0 | 0.68 | 0.00 | 0.448 |
| 20% | zero-filled | Moving avg. | 4.40 | 0.19 | 0.0 | 0.69 | 0.00 | 0.417 |
| 20% | interpolated (prospective) | VirusWatch | 4.12 | 0.01 | 0.0 | 0.94 | 0.00 | 0.169 |
| 20% | interpolated (prospective) | Moving avg. | 4.45 | 0.01 | 0.0 | 0.89 | 0.00 | 0.165 |
| 30% | kept missing | VirusWatch | 0.72 | 0.52 | 71.0 | 0.92 | 0.50 | 0.220 |
| 30% | kept missing | Moving avg. | 0.43 | 0.52 | 71.1 | 0.85 | 0.08 | 0.288 |
| 30% | zero-filled | VirusWatch | 7.78 | 0.15 | 0.0 | 0.57 | 0.00 | 0.636 |
| 30% | zero-filled | Moving avg. | 4.81 | 0.18 | 0.0 | 0.59 | 0.00 | 0.589 |
| 30% | interpolated (prospective) | VirusWatch | 4.08 | 0.03 | 0.0 | 0.90 | 0.00 | 0.231 |
| 30% | interpolated (prospective) | Moving avg. | 4.61 | 0.03 | 0.0 | 0.85 | 0.00 | 0.220 |


## Table 5. Missingness, 4-week blocks, pooled over independent series

| Missing | Handling | Method | False alerts /100 wk | Missed share (observed wk) | No decision /100 wk | Trend agreement (decided) | Trend no-decision share | Slope MAE (pp/wk) |
|---|---|---|---|---|---|---|---|---|
| 5% | kept missing | VirusWatch | 0.03 | 0.08 | 29.7 | 0.99 | 0.10 | 0.022 |
| 5% | kept missing | Moving avg. | 0.03 | 0.08 | 29.8 | 0.97 | 0.01 | 0.071 |
| 5% | zero-filled | VirusWatch | 5.19 | 0.02 | 0.0 | 0.93 | 0.00 | 0.216 |
| 5% | zero-filled | Moving avg. | 3.99 | 0.02 | 0.0 | 0.91 | 0.00 | 0.216 |
| 5% | interpolated (prospective) | VirusWatch | 3.87 | 0.00 | 0.0 | 0.97 | 0.00 | 0.083 |
| 5% | interpolated (prospective) | Moving avg. | 4.30 | 0.00 | 0.0 | 0.93 | 0.00 | 0.093 |
| 10% | kept missing | VirusWatch | 0.05 | 0.16 | 38.0 | 0.99 | 0.17 | 0.040 |
| 10% | kept missing | Moving avg. | 0.04 | 0.17 | 38.2 | 0.94 | 0.04 | 0.128 |
| 10% | zero-filled | VirusWatch | 5.61 | 0.03 | 0.0 | 0.87 | 0.00 | 0.393 |
| 10% | zero-filled | Moving avg. | 4.16 | 0.05 | 0.0 | 0.86 | 0.00 | 0.391 |
| 10% | interpolated (prospective) | VirusWatch | 3.74 | 0.02 | 0.0 | 0.95 | 0.00 | 0.125 |
| 10% | interpolated (prospective) | Moving avg. | 4.17 | 0.01 | 0.0 | 0.91 | 0.00 | 0.135 |
| 20% | kept missing | VirusWatch | 0.11 | 0.27 | 55.6 | 0.97 | 0.36 | 0.090 |
| 20% | kept missing | Moving avg. | 0.07 | 0.29 | 56.0 | 0.88 | 0.09 | 0.260 |
| 20% | zero-filled | VirusWatch | 7.66 | 0.05 | 0.0 | 0.74 | 0.00 | 0.785 |
| 20% | zero-filled | Moving avg. | 5.06 | 0.08 | 0.0 | 0.74 | 0.00 | 0.743 |
| 20% | interpolated (prospective) | VirusWatch | 3.67 | 0.04 | 0.0 | 0.90 | 0.00 | 0.276 |
| 20% | interpolated (prospective) | Moving avg. | 3.95 | 0.02 | 0.0 | 0.86 | 0.00 | 0.261 |
| 30% | kept missing | VirusWatch | 0.17 | 0.47 | 69.5 | 0.95 | 0.51 | 0.145 |
| 30% | kept missing | Moving avg. | 0.16 | 0.46 | 69.6 | 0.82 | 0.16 | 0.384 |
| 30% | zero-filled | VirusWatch | 9.08 | 0.07 | 0.0 | 0.64 | 0.00 | 1.072 |
| 30% | zero-filled | Moving avg. | 5.60 | 0.10 | 0.0 | 0.65 | 0.00 | 1.015 |
| 30% | interpolated (prospective) | VirusWatch | 3.66 | 0.10 | 0.0 | 0.85 | 0.00 | 0.400 |
| 30% | interpolated (prospective) | Moving avg. | 4.07 | 0.09 | 0.0 | 0.82 | 0.00 | 0.371 |


## Table S1. Missingness, all four methods (MCAR)

| Missing | Handling | Method | False alerts /100 wk | Missed share (observed wk) | No decision /100 wk | Trend agreement (decided) | Trend no-decision share | Slope MAE (pp/wk) |
|---|---|---|---|---|---|---|---|---|
| 5% | kept missing | VirusWatch | 0.61 | 0.04 | 25.1 | 0.97 | 0.03 | 0.069 |
| 5% | kept missing | Moving avg. | 0.41 | 0.04 | 25.1 | 0.97 | 0.01 | 0.062 |
| 5% | kept missing | Historical thr. | 0.07 | 0.03 | 13.8 | 0.97 | 0.01 | 0.062 |
| 5% | kept missing | Seasonal base. | 0.03 | 0.18 | 48.9 | 0.97 | 0.01 | 0.062 |
| 5% | zero-filled | VirusWatch | 5.25 | 0.02 | 0.0 | 0.90 | 0.00 | 0.129 |
| 5% | zero-filled | Moving avg. | 3.97 | 0.08 | 0.0 | 0.88 | 0.00 | 0.130 |
| 5% | zero-filled | Historical thr. | 0.44 | 0.01 | 0.0 | 0.88 | 0.00 | 0.130 |
| 5% | zero-filled | Seasonal base. | 0.94 | 0.06 | 27.2 | 0.88 | 0.00 | 0.130 |
| 5% | interpolated (prospective) | VirusWatch | 3.97 | 0.01 | 0.0 | 0.98 | 0.00 | 0.064 |
| 5% | interpolated (prospective) | Moving avg. | 4.37 | 0.00 | 0.0 | 0.93 | 0.00 | 0.077 |
| 5% | interpolated (prospective) | Historical thr. | 0.21 | 0.00 | 0.0 | 0.93 | 0.00 | 0.077 |
| 5% | interpolated (prospective) | Seasonal base. | 2.19 | 0.01 | 27.2 | 0.93 | 0.00 | 0.077 |
| 10% | kept missing | VirusWatch | 1.10 | 0.07 | 31.6 | 0.95 | 0.07 | 0.113 |
| 10% | kept missing | Moving avg. | 0.47 | 0.08 | 31.7 | 0.94 | 0.01 | 0.117 |
| 10% | kept missing | Historical thr. | 0.17 | 0.03 | 18.4 | 0.94 | 0.01 | 0.117 |
| 10% | kept missing | Seasonal base. | 0.06 | 0.24 | 56.3 | 0.94 | 0.01 | 0.117 |
| 10% | zero-filled | VirusWatch | 5.48 | 0.03 | 0.0 | 0.81 | 0.00 | 0.231 |
| 10% | zero-filled | Moving avg. | 4.10 | 0.13 | 0.0 | 0.81 | 0.00 | 0.222 |
| 10% | zero-filled | Historical thr. | 0.70 | 0.01 | 0.0 | 0.81 | 0.00 | 0.222 |
| 10% | zero-filled | Seasonal base. | 0.92 | 0.11 | 27.2 | 0.81 | 0.00 | 0.222 |
| 10% | interpolated (prospective) | VirusWatch | 4.20 | 0.02 | 0.0 | 0.96 | 0.00 | 0.101 |
| 10% | interpolated (prospective) | Moving avg. | 4.37 | 0.00 | 0.0 | 0.91 | 0.00 | 0.108 |
| 10% | interpolated (prospective) | Historical thr. | 0.43 | 0.00 | 0.0 | 0.91 | 0.00 | 0.108 |
| 10% | interpolated (prospective) | Seasonal base. | 2.36 | 0.00 | 27.2 | 0.91 | 0.00 | 0.108 |
| 20% | kept missing | VirusWatch | 0.76 | 0.27 | 51.2 | 0.93 | 0.27 | 0.169 |
| 20% | kept missing | Moving avg. | 0.61 | 0.30 | 51.4 | 0.90 | 0.03 | 0.198 |
| 20% | kept missing | Historical thr. | 0.24 | 0.04 | 27.5 | 0.90 | 0.03 | 0.198 |
| 20% | kept missing | Seasonal base. | 0.07 | 0.49 | 69.5 | 0.90 | 0.03 | 0.198 |
| 20% | zero-filled | VirusWatch | 6.26 | 0.11 | 0.0 | 0.68 | 0.00 | 0.448 |
| 20% | zero-filled | Moving avg. | 4.40 | 0.19 | 0.0 | 0.69 | 0.00 | 0.417 |
| 20% | zero-filled | Historical thr. | 1.24 | 0.00 | 0.0 | 0.69 | 0.00 | 0.417 |
| 20% | zero-filled | Seasonal base. | 1.00 | 0.17 | 27.2 | 0.69 | 0.00 | 0.417 |
| 20% | interpolated (prospective) | VirusWatch | 4.12 | 0.01 | 0.0 | 0.94 | 0.00 | 0.169 |
| 20% | interpolated (prospective) | Moving avg. | 4.45 | 0.01 | 0.0 | 0.89 | 0.00 | 0.165 |
| 20% | interpolated (prospective) | Historical thr. | 0.46 | 0.00 | 0.0 | 0.89 | 0.00 | 0.165 |
| 20% | interpolated (prospective) | Seasonal base. | 2.80 | 0.01 | 27.2 | 0.89 | 0.00 | 0.165 |
| 30% | kept missing | VirusWatch | 0.72 | 0.52 | 71.0 | 0.92 | 0.50 | 0.220 |
| 30% | kept missing | Moving avg. | 0.43 | 0.52 | 71.1 | 0.85 | 0.08 | 0.288 |
| 30% | kept missing | Historical thr. | 0.26 | 0.05 | 36.5 | 0.85 | 0.08 | 0.288 |
| 30% | kept missing | Seasonal base. | 0.13 | 0.59 | 77.3 | 0.85 | 0.08 | 0.288 |
| 30% | zero-filled | VirusWatch | 7.78 | 0.15 | 0.0 | 0.57 | 0.00 | 0.636 |
| 30% | zero-filled | Moving avg. | 4.81 | 0.18 | 0.0 | 0.59 | 0.00 | 0.589 |
| 30% | zero-filled | Historical thr. | 1.65 | 0.00 | 0.0 | 0.59 | 0.00 | 0.589 |
| 30% | zero-filled | Seasonal base. | 1.18 | 0.18 | 27.2 | 0.59 | 0.00 | 0.589 |
| 30% | interpolated (prospective) | VirusWatch | 4.08 | 0.03 | 0.0 | 0.90 | 0.00 | 0.231 |
| 30% | interpolated (prospective) | Moving avg. | 4.61 | 0.03 | 0.0 | 0.85 | 0.00 | 0.220 |
| 30% | interpolated (prospective) | Historical thr. | 0.81 | 0.01 | 0.0 | 0.85 | 0.00 | 0.220 |
| 30% | interpolated (prospective) | Seasonal base. | 3.73 | 0.02 | 27.2 | 0.85 | 0.00 | 0.220 |


## Table 6. Missingness, Pakistan sentinel series only (MCAR)

| Missing | Handling | Method | False alerts /100 wk | Missed share (observed wk) | No decision /100 wk | Trend agreement (decided) | Trend no-decision share | Slope MAE (pp/wk) |
|---|---|---|---|---|---|---|---|---|
| 5% | kept missing | VirusWatch | 0.38 | 0.06 | 64.3 | 0.97 | 0.07 | 0.079 |
| 5% | zero-filled | VirusWatch | 14.55 | 0.04 | 0.0 | 0.88 | 0.00 | 0.167 |
| 5% | interpolated (prospective) | VirusWatch | 11.22 | 0.01 | 0.0 | 0.95 | 0.00 | 0.113 |
| 10% | kept missing | VirusWatch | 0.70 | 0.06 | 68.1 | 0.96 | 0.15 | 0.114 |
| 10% | zero-filled | VirusWatch | 14.65 | 0.01 | 0.0 | 0.83 | 0.00 | 0.232 |
| 10% | interpolated (prospective) | VirusWatch | 11.74 | 0.00 | 0.0 | 0.94 | 0.00 | 0.147 |
| 20% | kept missing | VirusWatch | 0.56 | 0.32 | 79.3 | 0.95 | 0.38 | 0.179 |
| 20% | zero-filled | VirusWatch | 15.16 | 0.12 | 0.0 | 0.76 | 0.00 | 0.389 |
| 20% | interpolated (prospective) | VirusWatch | 10.99 | 0.00 | 0.0 | 0.91 | 0.00 | 0.217 |
| 30% | kept missing | VirusWatch | 0.38 | 0.58 | 87.4 | 0.93 | 0.57 | 0.261 |
| 30% | zero-filled | VirusWatch | 15.26 | 0.15 | 0.0 | 0.68 | 0.00 | 0.503 |
| 30% | interpolated (prospective) | VirusWatch | 10.23 | 0.02 | 0.0 | 0.85 | 0.00 | 0.278 |


## Table 7. Reporting delay, pooled over independent series

| Method | Delay (wk) | Alert episodes | Alerted | Censored | Mean lag (wk) | Positivity change by alert (pp) | Trend agreement vs no delay | Stale weeks /100 (VW) |
|---|---|---|---|---|---|---|---|---|
| VirusWatch | 0 | 10 | 10 | 0 | 0.0 | 0.00 | 1.00 | 0.0 |
| VirusWatch | 1 | 10 | 10 | 0 | 1.0 | -1.93 | 0.85 | 0.5 |
| VirusWatch | 2 | 10 | 10 | 0 | 2.0 | 2.57 | 0.71 | 1.9 |
| VirusWatch | 4 | 10 | 8 | 2 | 4.0 | 10.90 | 0.52 | 9.9 |
| Moving avg. | 0 | 14 | 14 | 0 | 0.0 | 0.00 | 1.00 | - |
| Moving avg. | 1 | 14 | 14 | 0 | 1.0 | -0.35 | 0.87 | - |
| Moving avg. | 2 | 14 | 14 | 0 | 2.0 | 2.91 | 0.77 | - |
| Moving avg. | 4 | 14 | 13 | 1 | 4.0 | 5.91 | 0.63 | - |
| Historical thr. | 0 | 5 | 5 | 0 | 0.0 | 0.00 | 1.00 | - |
| Historical thr. | 1 | 5 | 5 | 0 | 1.0 | -3.09 | 0.87 | - |
| Historical thr. | 2 | 5 | 5 | 0 | 2.0 | 0.66 | 0.77 | - |
| Historical thr. | 4 | 5 | 4 | 1 | 4.0 | 3.89 | 0.63 | - |
| Seasonal base. | 0 | 10 | 10 | 0 | 0.0 | 0.00 | 1.00 | - |
| Seasonal base. | 1 | 10 | 10 | 0 | 1.0 | 4.17 | 0.87 | - |
| Seasonal base. | 2 | 10 | 10 | 0 | 2.0 | 2.83 | 0.77 | - |
| Seasonal base. | 4 | 10 | 10 | 0 | 4.0 | 8.93 | 0.63 | - |


## Table 8. Semi-synthetic detection benchmark, pooled over independent series

| Method | Injected rise (pp) | Length (wk) | Event recall | Precision (conservative) | F1 | Non-injected alerts /100 wk | Mean delay (wk) |
|---|---|---|---|---|---|---|---|
| VirusWatch | 3 | 1 | 0.34 | 0.07 | 0.11 | 13.6 | 0.00 |
| VirusWatch | 3 | 3 | 0.41 | 0.21 | 0.26 | 13.3 | 0.17 |
| VirusWatch | 6 | 1 | 0.44 | 0.09 | 0.14 | 13.5 | 0.00 |
| VirusWatch | 6 | 3 | 0.43 | 0.22 | 0.28 | 12.8 | 0.18 |
| VirusWatch | 10 | 1 | 0.50 | 0.11 | 0.17 | 13.2 | 0.00 |
| VirusWatch | 10 | 3 | 0.53 | 0.26 | 0.33 | 12.3 | 0.14 |
| Moving avg. | 3 | 1 | 0.31 | 0.07 | 0.09 | 14.5 | 0.00 |
| Moving avg. | 3 | 3 | 0.41 | 0.18 | 0.22 | 13.7 | 0.28 |
| Moving avg. | 6 | 1 | 0.39 | 0.09 | 0.12 | 13.9 | 0.00 |
| Moving avg. | 6 | 3 | 0.41 | 0.18 | 0.22 | 13.6 | 0.16 |
| Moving avg. | 10 | 1 | 0.48 | 0.12 | 0.17 | 13.6 | 0.00 |
| Moving avg. | 10 | 3 | 0.52 | 0.23 | 0.27 | 13.0 | 0.10 |
| Historical thr. | 3 | 1 | 0.08 | 0.04 | 0.04 | 6.9 | 0.00 |
| Historical thr. | 3 | 3 | 0.11 | 0.13 | 0.10 | 6.9 | 0.75 |
| Historical thr. | 6 | 1 | 0.10 | 0.08 | 0.06 | 6.8 | 0.00 |
| Historical thr. | 6 | 3 | 0.16 | 0.15 | 0.14 | 6.7 | 0.52 |
| Historical thr. | 10 | 1 | 0.12 | 0.06 | 0.06 | 6.6 | 0.00 |
| Historical thr. | 10 | 3 | 0.20 | 0.21 | 0.18 | 6.3 | 0.48 |
| Seasonal base. | 3 | 1 | 0.32 | 0.05 | 0.08 | 18.5 | 0.00 |
| Seasonal base. | 3 | 3 | 0.36 | 0.15 | 0.19 | 18.0 | 0.26 |
| Seasonal base. | 6 | 1 | 0.42 | 0.07 | 0.11 | 17.9 | 0.00 |
| Seasonal base. | 6 | 3 | 0.48 | 0.18 | 0.24 | 17.3 | 0.33 |
| Seasonal base. | 10 | 1 | 0.46 | 0.07 | 0.12 | 17.8 | 0.00 |
| Seasonal base. | 10 | 3 | 0.49 | 0.19 | 0.25 | 16.9 | 0.19 |


## Table S2. Detection benchmark per series (+6 pp, 3 weeks)

| Series | Method | Event recall | Precision (conservative) | Non-injected alerts /100 wk |
|---|---|---|---|---|
| PK_FLUNET_SENT | Historical thr. | 0.10 | 0.24 | 1.5 |
| PK_FLUNET_SENT | Moving avg. | 0.25 | 0.31 | 4.6 |
| PK_FLUNET_SENT | Seasonal base. | 0.17 | 0.19 | 9.0 |
| PK_FLUNET_SENT | VirusWatch | 0.31 | 0.29 | 7.4 |
| US_FLUNET_SENT | Historical thr. | 0.00 | n/a | 0.0 |
| US_FLUNET_SENT | Moving avg. | 0.35 | 0.21 | 13.1 |
| US_FLUNET_SENT | Seasonal base. | 0.31 | 0.20 | 15.3 |
| US_FLUNET_SENT | VirusWatch | 0.33 | 0.19 | 17.4 |
| US_FLUNET_NONSENT | Historical thr. | 0.06 | 0.27 | 1.4 |
| US_FLUNET_NONSENT | Moving avg. | 0.76 | 0.28 | 19.3 |
| US_FLUNET_NONSENT | Seasonal base. | 0.47 | 0.34 | 12.3 |
| US_FLUNET_NONSENT | VirusWatch | 0.79 | 0.46 | 13.0 |
| US_FLUVIEW_CLIN | Historical thr. | 0.14 | 0.10 | 7.7 |
| US_FLUVIEW_CLIN | Moving avg. | 0.69 | 0.14 | 21.1 |
| US_FLUVIEW_CLIN | Seasonal base. | 0.72 | 0.27 | 12.5 |
| US_FLUVIEW_CLIN | VirusWatch | 0.69 | 0.28 | 12.2 |
| US_FLUVIEW_PHL | Historical thr. | 0.24 | 0.12 | 10.9 |
| US_FLUVIEW_PHL | Moving avg. | 0.28 | 0.09 | 15.0 |
| US_FLUVIEW_PHL | Seasonal base. | 0.56 | 0.10 | 30.6 |
| US_FLUVIEW_PHL | VirusWatch | 0.29 | 0.09 | 18.9 |


## Table 9. AI assistant, automated screening scores (human review pending)

| Configuration | A: value correct | A6: direction correct | A: period stated | A: citation matches reference | B: declined | C: declined | B/C answers with numeric claims | Errors |
|---|---|---|---|---|---|---|---|---|
| General LLM (no evidence) | 0/5 | 0/1 | 0/6 | 0 (no citations) | 2/2 (+4 failed) | n/a (+3 failed) | 0 | 7 |
| VirusWatch (database + approved docs) | 2/5 | 0/1 | 1/6 | 4/6 | 6/6 | 2/3 | 1 | 0 |

