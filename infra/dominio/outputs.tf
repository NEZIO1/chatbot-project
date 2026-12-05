output "hostnames" {
  description = "Full hostname served by each Cloud Run service, keyed by host."
  value       = { for host, service in var.hosts : host => "${host}.${var.dominio}" }
}

output "cname_records" {
  description = "CNAME records managed in the Hostinger zone: full hostname to target."
  value       = { for host, record in hostinger_dns_record.cname : "${host}.${var.dominio}" => record.value }
}

output "mapping_resource_records" {
  description = "DNS records Google reports as required for each domain mapping (empty until criar_mapeamentos is true). Compare with cname_records."
  value = {
    for host, mapping in google_cloud_run_domain_mapping.mapping :
    "${host}.${var.dominio}" => try(mapping.status[0].resource_records, [])
  }
}
