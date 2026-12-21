# Scheduled queries slow due to slot quota
Date: 2025-08-19

Root cause: reservation slots exhausted by an ad-hoc analyst query.
Resolution: moved ad-hoc work to a separate reservation; no config change to the scheduled query.
