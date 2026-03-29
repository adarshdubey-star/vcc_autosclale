variable "project_id" {
  description = "GCP project ID"
  type        = string
}

variable "region" {
  description = "GCP region for the cloud VM"
  type        = string
  default     = "us-central1"
}

variable "zone" {
  description = "GCP zone for the cloud VM"
  type        = string
  default     = "us-central1-a"
}

variable "machine_type" {
  description = "Machine type for the cloud VM"
  type        = string
  default     = "e2-medium"
}

variable "instance_name" {
  description = "Name of the cloud VM instance"
  type        = string
  default     = "autoscale-cloud-vm"
}
