# One CNAME per host, pointing the subdomain at Google's front end for Cloud Run
# domain mappings (the target Google asks for subdomains).
#
# SAFETY: this zone also carries the owner's e-mail (MX, SPF, DKIM, DMARC), and
# the Hostinger provider has sharp edges, so this layer only ever touches
# CNAME records at the hosts listed in var.hosts (see variables.tf for the
# guard against reserved names). Facts from the provider source (v0.1.23) and
# the Hostinger API spec, detailed in README.md:
#   - The API default for "overwrite" is true, which replaces every record of
#     the same name and type. The provider sends its own value, false by
#     default, so a create appends. It is set explicitly below so nothing
#     depends on that default.
#   - Delete removes the whole name+type set and then re-creates the siblings
#     in a second call (not atomic). That is harmless for a CNAME that is alone
#     at its name, but it is why the root TXT set (SPF) is not managed here.
#   - ttl and overwrite force a new record on change. Keep them stable.
#
# The Google site verification TXT at the zone root is NOT managed here. It is
# a documented manual step (README.md, step 3).

locals {
  # Target of every CNAME. The provider normalizes the trailing dot of CNAME
  # content, and its documented examples omit it.
  google_cname_target = "ghs.googlehosted.com"

  # Matches the TTL of the existing root TXT. Short enough to fix a typo in
  # minutes, long enough to be harmless.
  cname_ttl = 3600
}

resource "hostinger_dns_record" "cname" {
  for_each = var.hosts

  zone      = var.dominio
  name      = each.key
  type      = "CNAME"
  value     = local.google_cname_target
  ttl       = local.cname_ttl
  overwrite = false
}
