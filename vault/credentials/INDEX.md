# Credential Storage

Use these paths relative to this directory.

| Scope | Path |
| --- | --- |
| Shared across projects | `common/<credential-id>.yaml` |
| Restricted to a project | `projects/<project>/<credential-id>.yaml` |

Create directories as needed. Use a stable English kebab-case credential ID
and the [framework's project names](../../AGENTS.md#member-and-project-names).
A knowledge document or worklog links to the individual YAML file and may give a
top-level field name. The file itself provides the public description and schema.
See the [vault instructions](../README.md) to create or read the file.
