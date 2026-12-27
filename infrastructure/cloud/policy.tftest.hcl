mock_provider "yandex" {}
variables {
  folder_id         = "test-folder"
  network_id        = "test-network"
  subnet_id         = "test-subnet"
  security_group_id = "test-sg"
  kms_key_id        = "test-key"
  cluster_sa        = "test-master"
  node_sa           = "test-node"
  backup_sa         = "test-backup"
  bucket            = "test-shop-copies"
  k8s_version       = "1.33"
  environment       = "stage"
}
run "private_stage" {
  command = plan
  assert {
    condition     = !yandex_kubernetes_cluster.shop.master[0].public_ip && !yandex_kubernetes_node_group.pool.instance_template[0].network_interface[0].nat
    error_message = "Кластер должен быть закрытым."
  }
  assert {
    condition     = yandex_storage_bucket.copies.versioning[0].enabled && !yandex_storage_bucket.copies.force_destroy && !one(yandex_storage_bucket.copies.anonymous_access_flags).read
    error_message = "Проверьте защиту копий."
  }
}
run "prod_capacity" {
  command = plan
  variables { environment = "prod" }
  assert {
    condition     = yandex_kubernetes_node_group.pool.scale_policy[0].auto_scale[0].max == 6
    error_message = "Неверная граница масштабирования."
  }
}
run "reject_shared_identity" {
  command = plan
  variables { backup_sa = "test-node" }
  expect_failures = [yandex_kubernetes_cluster.shop]
}
