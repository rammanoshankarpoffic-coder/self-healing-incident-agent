# Empty mart after late source export
Date: 2025-07-14

Impact: Sales dashboard showed zero revenue for one day.
Root cause: the source export finished after the transform job started, so the transform read an empty partition and reported success.
Resolution: added a sensor so the transform waits for the extract, then re-ran the transform for the missed day.
