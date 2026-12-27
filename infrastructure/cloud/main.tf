# Сеть с NAT, группа безопасности, ключ KMS и служебные аккаунты
# вводятся владельцем инфраструктуры. Секреты не создаются в состоянии.
variable "folder_id" { type = string }
variable "network_id" { type = string }
variable "subnet_id" { type = string }
variable "security_group_id" { type = string }
variable "kms_key_id" { type = string }
variable "cluster_sa" { type = string }
variable "node_sa" { type = string }
variable "backup_sa" { type = string }
variable "bucket" { type = string }
variable "k8s_version" { type = string }
variable "zone" {
  type    = string
  default = "ru-central1-a"
}
variable "environment" {
  type = string
  validation {
    condition     = contains(["stage", "prod"], var.environment)
    error_message = "Допускаются только stage и prod."
  }
}
locals {
  name   = "shopping-${var.environment}"
  labels = { project = "shopping", environment = var.environment }
}

resource "yandex_kubernetes_cluster" "shop" {
  name                    = local.name
  network_id              = var.network_id
  service_account_id      = var.cluster_sa
  node_service_account_id = var.node_sa
  network_policy_provider = "CALICO"
  release_channel         = "STABLE"
  labels                  = local.labels
  kms_provider { key_id = var.kms_key_id }
  master {
    version            = var.k8s_version
    public_ip          = false
    security_group_ids = [var.security_group_id]
    zonal {
      zone      = var.zone
      subnet_id = var.subnet_id
    }
    maintenance_policy { auto_upgrade = false }
  }
  lifecycle {
    prevent_destroy = true
    precondition {
      condition     = length(distinct([var.cluster_sa, var.node_sa, var.backup_sa])) == 3
      error_message = "Выделите разные аккаунты для кластера, узлов и копий."
    }
  }
}

resource "yandex_kubernetes_node_group" "pool" {
  cluster_id = yandex_kubernetes_cluster.shop.id
  name       = local.name
  version    = var.k8s_version
  labels     = local.labels
  instance_template {
    platform_id = "standard-v3"
    resources {
      cores  = 4
      memory = 8
    }
    boot_disk {
      type = "network-ssd"
      size = 64
    }
    network_interface {
      nat                = false
      subnet_ids         = [var.subnet_id]
      security_group_ids = [var.security_group_id]
    }
    container_runtime { type = "containerd" }
  }
  allocation_policy {
    location { zone = var.zone }
  }
  scale_policy {
    auto_scale {
      min     = 2
      initial = 2
      max     = var.environment == "prod" ? 6 : 3
    }
  }
  deploy_policy {
    max_expansion   = 1
    max_unavailable = 0
  }
  maintenance_policy {
    auto_upgrade = false
    auto_repair  = true
  }
}

resource "yandex_storage_bucket" "copies" {
  bucket        = var.bucket
  folder_id     = var.folder_id
  force_destroy = false
  versioning { enabled = true }
  anonymous_access_flags {
    read        = false
    list        = false
    config_read = false
  }
  lifecycle { prevent_destroy = true }
}

resource "yandex_storage_bucket_iam_binding" "writer" {
  bucket  = yandex_storage_bucket.copies.bucket
  role    = "storage.editor"
  members = ["serviceAccount:${var.backup_sa}"]
}

output "cluster_id" { value = yandex_kubernetes_cluster.shop.id }
output "repository" { value = "s3:https://storage.yandexcloud.net/${yandex_storage_bucket.copies.bucket}/shopping" }
