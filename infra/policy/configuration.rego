# What a plan does not show, read from versions.tf: the tags a provider adds to everything, and how it signs in.
package configuration

import rego.v1

tags := {"project", "environment", "managed_by"}

# "${local.labels}" → the value of that local, when it is in the same file.
resolved(x) := x if is_object(x)

resolved(x) := value if {
	is_string(x)
	name := trim_suffix(trim_prefix(x, "${local."), "}")
	some block in input.locals
	value := block[name]
}

default added(_) := {}

added(provider) := resolved(provider.default_tags[0].tags)

added(provider) := resolved(provider.default_labels)

deny contains sprintf("provider %s: tag %s is not added to everything", [name, tag]) if {
	some name in {"aws", "google"}
	some provider in input.provider[name]
	some tag in tags
	object.get(added(provider), tag, "") == ""
}

deny contains sprintf("provider %s: %s does not belong in a file", [name, field]) if {
	some name, providers in input.provider
	some provider in providers
	some field in {"access_key", "secret_key", "token", "credentials", "access_token", "client_secret", "client_certificate_password"}
	field in object.keys(provider)
}
