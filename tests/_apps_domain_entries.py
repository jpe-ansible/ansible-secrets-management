"""The leaf each apps-domain entry of the openbao_secrets catalog reads."""


def entry_path(entry):
    """Return the leaf for a bare path, a {path} mapping or a named {service, instance, access} entry."""
    if not isinstance(entry, dict):
        return entry
    if "path" in entry:
        return entry["path"]
    return "/".join((entry["service"], entry["instance"], entry["access"]))
