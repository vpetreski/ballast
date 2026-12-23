package configuration_test

import data.configuration
import rego.v1

all := {"project": "${var.name}", "environment": "${var.environment}", "managed_by": "terraform"}

refused(file) := said if said := configuration.deny with input as file

test_tags_in_place_or_through_a_local if {
	refused({"provider": {"aws": [{"default_tags": [{"tags": all}]}]}}) == set()
	refused({"provider": {"google": [{"default_labels": "${local.labels}"}]}, "locals": [{"labels": all}]}) == set()
}

test_a_missing_tag_is_refused if {
	refused({"provider": {"aws": [{"default_tags": [{"tags": object.remove(all, ["project"])}]}]}}) == {"provider aws: tag project is not added to everything"}
	refused({"provider": {"google": [{"default_labels": "${local.labels}"}]}, "locals": [{"labels": object.remove(all, ["project"])}]}) == {"provider google: tag project is not added to everything"}
	count(refused({"provider": {"aws": [{}]}})) == 3
}

test_a_credential_in_the_file_is_refused if {
	refused({"provider": {"aws": [{"default_tags": [{"tags": all}], "secret_key": "x"}]}}) == {"provider aws: secret_key does not belong in a file"}
	refused({"provider": {"azurerm": [{"client_secret": "x"}]}}) == {"provider azurerm: client_secret does not belong in a file"}
}
