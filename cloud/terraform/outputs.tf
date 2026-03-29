output "instance_name" {
  value = google_compute_instance.cloud_vm.name
}

output "instance_external_ip" {
  value = google_compute_instance.cloud_vm.network_interface[0].access_config[0].nat_ip
}

output "instance_zone" {
  value = google_compute_instance.cloud_vm.zone
}

output "instance_status" {
  value = google_compute_instance.cloud_vm.current_status
}
