locals {
  feed-loader-sa = [
    "roles/bigquery.jobUser",
    "roles/storage.objectViewer",
  ]
  report-builder-sa = [
    "roles/bigquery.dataViewer",
    "roles/bigquery.jobUser",
  ]
}
