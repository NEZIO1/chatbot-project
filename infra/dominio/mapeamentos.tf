# One Cloud Run domain mapping per host, created only when criar_mapeamentos is
# true. google_cloud_run_domain_mapping is the v1 (Knative style) resource, so
# metadata.namespace is required and must be the project id.
#
# Preconditions that Terraform cannot create for you:
#   - The domain is verified in Search Console by the same Google account that
#     runs this layer (domain mappings are verified per user). Without it the
#     Cloud Run API rejects the create call.
#   - The Cloud Run service named in var.hosts exists in var.region ("the route
#     must exist"). Services are created by the infra/ layer, in another state,
#     so they are referenced by name only. Map just the ones that exist.
#
# The provider's create call returns as soon as the mapping reports
# Ready=Unknown with reason CertificatePending, so the managed certificate
# (about 15 minutes, up to 24 hours) is checked outside Terraform. See README.md.
resource "google_cloud_run_domain_mapping" "mapping" {
  for_each = var.criar_mapeamentos ? var.hosts : {}

  location = var.region
  name     = "${each.key}.${var.dominio}"

  metadata {
    namespace = var.project_id
  }

  spec {
    route_name       = each.value
    certificate_mode = "AUTOMATIC"
  }

  # The CNAME has to exist for Google to validate the host and issue the certificate.
  depends_on = [hostinger_dns_record.cname]
}
