# Loader failed after partner changed a column type
Date: 2025-04-22

Root cause: partner changed amount from integer to decimal without notice.
Resolution: updated the load mapping and added a contract check that fails the load on type drift.
