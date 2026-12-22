resource "google_cloud_run_v2_job" "transform_job" {
  name     = "transform-job"
  location = "asia-south1"
  template {
    template {
      containers {
        image = "asia-south1-docker.pkg.dev/acme/etl/transform:1.14.2"
        resources {
          limits = {
            cpu    = "2"
            memory = "512Mi"
          }
        }
      }
    }
  }
}
