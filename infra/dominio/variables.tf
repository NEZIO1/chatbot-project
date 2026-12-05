variable "project_id" {
  description = "GCP project id created by infra/bootstrap. Also the namespace of the Cloud Run domain mappings."
  type        = string
}

variable "region" {
  description = "Cloud Run region of the mapped services. Domain mappings only exist in some regions; us-central1 is one of them, Sao Paulo is not."
  type        = string
}

variable "dominio" {
  description = "Apex domain whose DNS zone lives at Hostinger. Hosts below are relative to it."
  type        = string
  default     = "vhmac.com"
}

variable "hosts" {
  description = "Map of host (relative to dominio) to the Cloud Run service it serves, e.g. { \"chatbot.hml\" = \"web\", \"api.chatbot.hml\" = \"api\" }. Each entry gets one CNAME to Google and, when criar_mapeamentos is true, one domain mapping. Start with only the services that already exist."
  type        = map(string)

  # The zone also carries the owner's e-mail records. Only plain host names are
  # accepted, so "@", "_dmarc" or "hostingermail-a._domainkey" cannot be managed by mistake.
  validation {
    condition = alltrue([
      for host in keys(var.hosts) :
      can(regex("^[a-z0-9]([a-z0-9-]*[a-z0-9])?(\\.[a-z0-9]([a-z0-9-]*[a-z0-9])?)*$", host))
    ])
    error_message = "Each host must be a lowercase DNS name relative to the domain (letters, digits, hyphens and dots; no \"@\", no underscores)."
  }

  # Names that already exist in the zone (www, and the Hostinger mail autoconfig pair).
  validation {
    condition = alltrue([
      for host in keys(var.hosts) :
      !contains(["www", "autodiscover", "autoconfig"], host)
    ])
    error_message = "The hosts www, autodiscover and autoconfig already exist in the zone (web and e-mail setup) and must not be managed here."
  }

  validation {
    condition = alltrue([
      for service in values(var.hosts) :
      can(regex("^[a-z]([a-z0-9-]*[a-z0-9])?$", service))
    ])
    error_message = "Each value must be a Cloud Run service name (lowercase letters, digits and hyphens, starting with a letter)."
  }
}

variable "criar_mapeamentos" {
  description = "Create the Cloud Run domain mappings. Keep false until the domain is verified in Search Console, otherwise the Cloud Run API rejects the mappings."
  type        = bool
  default     = false
}
