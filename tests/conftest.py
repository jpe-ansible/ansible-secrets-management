"""Bootstrap Ansible's plugin and collection loaders before importing test modules."""

from ansible.plugins.loader import init_plugin_loader

# Match Ansible CLI startup before any test imports Templar and creates its Jinja environment.
init_plugin_loader()
