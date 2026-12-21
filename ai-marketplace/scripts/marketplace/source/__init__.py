"""Intent: expose source facts and separate Git-derived publishing identity.

Usage:
    from marketplace.source import discover_source, resolve_folder, resolve_identity, resolve_resources

    source = discover_source("/path/to/marketplace", excluded_dirs=("@build",))
    raw_manifest = source.plugins[0].manifest
    folder, variables = resolve_folder(source.directory, "plugin/skills/run")
    directory, allowed_names = resolve_resources(source.directory, "plugin/skills/run")
    publishing = resolve_identity(source)

Source roots and entry points use logical relative POSIX paths. Discovery
requires no Git history. Identity resolution returns copied manifests with
extra fields retained for host rendering. Python 3.10+ uses the library's
bundled YAML parser; neither pip nor the shared Bico SDK is required.
Default identity formatting uses UTC without a timezone database; callers may
supply an explicit tzinfo. Automatic versions normalize each complete
YY.MM.DDHHMMSS component to a decimal integer string. Explicit versions are
retained unchanged.
read_marketplace_identity(source_dir) loads optional .marketplace/identity.json;
missing configuration uses MarketplaceIdentity defaults. Present configuration
requires exactly name, owner, description, display_name and pi_package_prefix.
"""

from ._folders import BUILD_CONFIG, is_authoring_path, resolve_folder, resolve_resources
from ._identity import resolve_identity
from ._inventory import (
    SourceInventory,
    SourcePlugin,
    codex_skill_names,
    discover_source,
    pi_skill_for_invocation,
    pi_skill_name,
    pi_source_skill_names,
    plugin_name,
    plugin_root_of,
    source_skill_name,
)
from ._manifest import read_manifest
from ._marketplace_identity import MarketplaceIdentity, read_marketplace_identity

__all__ = [
    "BUILD_CONFIG", "resolve_folder", "resolve_resources",
    "SourceInventory", "SourcePlugin", "read_manifest", "discover_source",
    "is_authoring_path", "plugin_name", "plugin_root_of", "source_skill_name", "pi_skill_name",
    "pi_skill_for_invocation", "codex_skill_names", "pi_source_skill_names",
    "resolve_identity", "MarketplaceIdentity", "read_marketplace_identity",
]
