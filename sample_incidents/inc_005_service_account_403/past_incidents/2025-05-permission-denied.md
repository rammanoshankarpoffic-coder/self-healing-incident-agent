# Ingestion 403 after IAM cleanup
Date: 2025-05-30

Root cause: an IAM cleanup removed the bucket-level role from the ingestion service account.
Resolution: re-granted roles/storage.objectViewer on the bucket and added an IAM drift check.
