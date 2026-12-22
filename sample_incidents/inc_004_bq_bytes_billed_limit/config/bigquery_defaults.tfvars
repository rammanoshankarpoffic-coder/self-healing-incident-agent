# BigQuery project defaults (managed by terraform)
project = "analytics-prod"
location = "EU"
maximum_bytes_billed = 1000000000   # FIN-77 cost control (1 GB)
scheduled_query_overrides = {}
