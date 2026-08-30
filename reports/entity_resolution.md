# Entity Resolution Report

Generated deterministically by the meridian pipeline — same inputs, same bytes.

## Overview
- Distinct vehicles (canonical registrations): **100**
- Orphan fleet rows absorbed into identified rows: **18**
- Conflicts recorded (both values kept, resolution documented): **3**

## Precedence rules (DECISIONS.md D5)
1. Fleet rows **with** `vehicle_id` beat orphan rows (blank `vehicle_id`) for the same canonical registration.
2. If two identified rows ever share a registration, the lower `vehicle_id` wins (deterministic tie-break).
3. Any disagreement between the kept row and an absorbed row is recorded as a conflict below — **never silently merged**.
4. Workshop odometer beats yard-check odometer in the maintenance log (client email, thread 22).

## Conflicts
- `CH42HD4155` (kept `MF-090`) — year: 2018 vs 2019
- `RJ34GX8933` (kept `MF-091`) — year: 2017 vs 2018
- `UP40IM3144` (kept `MF-037`) — year: 2021 vs 2022

## Orphans absorbed
- 18 orphan rows matched an identified row by canonical registration and were merged into it.

## Unknown entities
- registration `hr??unknown` on TKT-9102 matches no fleet row
- driver `DRV-999` on TKT-9102 matches no roster row
