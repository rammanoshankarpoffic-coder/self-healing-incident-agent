# Row count drop after filter change
Date: 2025-06-03

Root cause: a WHERE clause added to a model silently removed a valid category of rows.
Resolution: reverted the predicate and added a row-count regression test comparing rows_in to rows_out.
