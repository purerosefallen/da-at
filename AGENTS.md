# Team Repository Instructions

## Repository Language

Use English for every committed filename, directory name, heading, index entry,
worklog, and knowledge document in this repository.

## Required Task Workflow

Every task must follow this sequence unless the user explicitly narrows the
delivery for that task:

1. Enter this repository and run `git pull --no-rebase`.
2. Determine the member and affected project names.
3. Read `todos/INDEX.md`, then relevant todo details, worklogs, and knowledge
   before starting project work.
4. Perform the actual project work.
5. Determine whether the task requires a worklog under the rules below.
6. When a worklog is required, return to this repository and run
   `git pull --no-rebase` again.
7. Write one worklog for every affected project and update all affected worklog
   indexes.
8. Commit the repository-management changes and push them. If the push is
   rejected because the remote advanced, run `git pull --no-rebase`, resolve
   the merge, and push again.

Steps 6 through 8 are conditional when no worklog or other repository-management
change is required.

Resolving or abandoning a todo has a required intermediate commit: commit the
todo removal and active-index changes before creating its worklog. Then record
the full removal commit hash in a separate worklog commit and push both commits,
as specified in [UPDATE_TODOS.md](UPDATE_TODOS.md#resolve-and-abandon).

Write a worklog when the user explicitly requests one or when the task makes a
substantive modification. A substantive modification changes project files,
configuration, data, a deployed or external system, or knowledge content. Pure
questions, research, inspection, or diagnosis without such a modification do
not require a worklog.

Every actual todo creation, status change, resolution, or abandonment requires
a corresponding worklog, including automatic status updates during authorized
work. Record the identifier and, for a status change, its old and new states
and the reason. Reading todos or repeating an operation that changes nothing
does not require a worklog. A project is not affected
merely because a todo names it; report actual changes to that project separately
from changes to this repository's todo records.

Creating, editing, reorganizing, or deleting knowledge is always a substantive
modification and always requires a worklog. If a task makes a substantive
modification before it fails or becomes blocked, record the work that was
performed. Do not create a worklog solely because a task was read-only, failed,
became blocked, or produced no project changes.

Do not create, edit, reorganize, or delete knowledge content unless the user
explicitly requests knowledge organization. The only standing exception permits
editing an existing knowledge document for reuse-driven migration when all
three conditions below hold:

- The knowledge document is referenced for the current task.
- That knowledge has no corresponding tool project.
- Its logic has reusable value and can reasonably be migrated into a tool.

This exception permits only editing the referenced existing knowledge and
adding its corresponding tool files and required index entries. Creating new
knowledge documents, reorganizing knowledge, and deleting knowledge still
require an explicit user request in every case.

Follow [UPDATE_KNOWLEDGE.md](UPDATE_KNOWLEDGE.md) for an explicit request or this
single bounded edit exception.

## Fixed File Contracts

The repository root contains these fixed files:

- `README.md`: repository title, purpose, content map, and links to the three
  instruction files.
- `AGENTS.md`: mandatory task workflow, worklog contracts, knowledge-reading
  workflow, todo operation entry points, reference-repository usage, and
  delivery checks.
- `UPDATE_KNOWLEDGE.md`: the only instructions for creating, organizing, or
  updating knowledge.
- `UPDATE_TODOS.md`: todo structures, templates, indexes, states, and the add,
  change-status, resolve, and abandon procedures.
- `LICENSE`: the MIT license for the Da'at framework; `README.md` describes its
  scope and the treatment of downstream content.
- `.gitignore`: excludes the complete `/ref-repos/` cache.
- `vault/`: instructions, the encryption and decryption tool, and storage for
  instance credentials as encrypted YAML.
- `ref-repo.sh`: materializes a shallow reference checkout and prints its
  absolute path.
- `_example/`: the reserved template directory name under dynamic roots. Never
  use `_example` as a real member or project, and never treat its contents as an
  operational record.

Do not add another root-level process document when one of these files can hold
the rule.

## Member and Project Names

Read the member name from `git config user.name`, trim surrounding whitespace,
and replace `/` with `-` so it remains one path component. If the result is
empty, stop and ask the user to configure it before writing a worklog.

Determine each affected project independently:

- For a Git repository with a parseable `origin` URL, use
  `<namespace>_<repository>`. Remove a trailing `.git`, join nested namespace
  components with `-`, and replace path-unsafe characters with `-`.
- For a directory outside a Git repository, use `nongit-<directory-name>`.
- For a Git repository whose namespace and repository cannot be determined,
  use `misc`.

For example, `git@git.example.com:team/platform/service.git` becomes
`team-platform_service`.

## Creating Worklog Directories

Never assemble a new member or project tree manually.

- If `worklogs/members/<member>/` does not exist, copy
  `worklogs/members/_example/` to it. Replace `_example` in the copied member
  `INDEX.md` with the real member name, keep the copied `projects/_example/`
  template, and add the member to `worklogs/INDEX.md`.
- If `worklogs/members/<member>/projects/<project>/` does not exist, copy that
  member's `projects/_example/` to it. Replace `_example` values, rename the
  example log to the current task timestamp, replace all example log content,
  and add the project to the member index.

Do not modify the source `_example` trees while instantiating them. Do not list
`_example` in a real member or project table.

## Worklog Tree and File Contracts

The worklog tree is:

```text
worklogs/
  INDEX.md
  members/
    <member>/
      INDEX.md
      projects/
        _example/
          INDEX.md
          logs/
            20000101-000000.md
        <project>/
          INDEX.md
          logs/
            <timestamp>.md
```

Generate `<timestamp>` as `YYYYMMDD-HHmmss` in UTC+8 with:

```sh
TZ=Asia/Shanghai date '+%Y%m%d-%H%M%S'
```

If the target filename exists, wait for the next second. Never overwrite a log.

### Root Worklog Index

`worklogs/INDEX.md` must contain exactly one title followed by a member table:

```markdown
# Worklog Members

## Template

- [Example structure](members/_example/INDEX.md)

## Members

| Member | Index |
| --- | --- |
| `<member>` | [Open](members/<member>/INDEX.md) |
```

Sort real members lexicographically by directory name. Do not add `_example` to
the member table.

### Member Index

`worklogs/members/<member>/INDEX.md` must use:

```markdown
# <member> Projects

## Template

- [Example project structure](projects/_example/INDEX.md)

## Projects

| Project | Index |
| --- | --- |
| `<project>` | [Open](projects/<project>/INDEX.md) |
```

Sort real projects lexicographically by directory name. Do not add `_example`
to the project table.

The reserved `members/_example/INDEX.md` follows this contract and links its
reserved `projects/_example/` project as a template, not as a real project row.

### Project Index

`worklogs/members/<member>/projects/<project>/INDEX.md` must use:

```markdown
# <project> Worklogs

| Timestamp | Status | Summary | Log |
| --- | --- | --- | --- |
| `YYYYMMDD-HHmmss` | `<status>` | <one-line summary> | [Open](logs/<timestamp>.md) |
```

Sort rows in reverse chronological order. Status is one of `completed`,
`partial`, `blocked`, `failed`, or `no-change`.

### Worklog Document

Every `logs/<timestamp>.md` must use all of these headings. Use `None` when a
section has no entries.

```markdown
# <Task title>

- Timestamp: `YYYY-MM-DD HH:mm:ss UTC+8`
- Member: `<member>`
- Project: `<project>`
- Status: `<status>`

## Objective

<Goal and requested scope.>

## Work Performed

<Actions, investigations, and changes.>

## Results

<Outcome and material decisions.>

## Validation

| Command or Check | Result |
| --- | --- |
| `<command or check>` | <observed result> |

## Limitations and Follow-up

<Remaining limitations or follow-up work, or `None`.>

## References

### Repositories

- `<repository URL>` at `<full commit hash>`

### Documents

- [<document title>](<relative path>)

### Related Worklogs

- [<project and timestamp>](<relative path>)
```

Use one log per affected project. When a task spans projects, every produced
log must link to all sibling logs under `Related Worklogs`. Use relative
Markdown links for repository-local documents. Preserve historical logs;
change one only to correct inaccurate content or a broken link.

For todo resolution or abandonment, the worklog's Results section must record
`Todo action: resolve` or `Todo action: abandon`, the todo identifier and
objective, the evidence or user instruction, and
`Todo removal commit: <full commit hash>`. Create this worklog only after the
removal commit exists. Record identifiers and commit hashes rather than links
to deleted todo files. See [UPDATE_TODOS.md](UPDATE_TODOS.md#resolve-and-abandon).

## Working with Credentials

Follow the user's credential delivery and storage instructions when provided.
By default, if the final target is an SSH host with an authorized way to read
the current credential from its configuration, service environment, or other
runtime source, document the remote retrieval method in knowledge. Give the
host, source location, and exact field or variable name.

Use the current instance's [Vault](vault/README.md#encryption) for credentials
that must be supplied to the target and cannot be recovered through that
remote workflow. This includes credentials represented on the host only by a
one-way verifier, such as a SHA-256 hash, and hardware management credentials
for devices such as switches. Link to the encrypted record and give the field
name where useful. For newly created records, follow the Vault workflow for
registering your SSH public key and selecting the authorized recipient names.
Preserve existing Vault records when applying these defaults to new work.
Generate a new credential while writing a worklog only on explicit
request. A worklog can reference a credential already produced by the task.

Use the [decryption instructions](vault/README.md#decryption) to inject a
credential directly into the consuming command and check decryption success
before invoking it. Add, remove, or replace recipients only on explicit user
request. Follow the [recipient change workflow](vault/README.md#recipient-changes).
Keep plaintext, private keys, and key passphrases out of the repository,
worklogs, and command transcripts.

## Working with Todos

Read `todos/INDEX.md` at the start of every task to see all active todos in this
repository. Read the applicable scope index and todo documents before acting.
The root index is a complete active list, not just a list of project entrances.

Read [UPDATE_TODOS.md](UPDATE_TODOS.md) before any of these operations:

- **Add a todo:** only when the user explicitly asks to mark or record a todo.
  Report newly discovered follow-up work without silently registering it.
- **Change status:** use only `todo`, `in-progress`, or `blocked`. Update an
  existing todo on explicit instruction or when its state changes during
  clearly related authorized work; synchronize both active indexes.
- **Resolve:** remove an existing todo after the authorized work satisfies its
  acceptance criteria, or when the user explicitly requests manual resolution.
  State whether completion was independently verified.
- **Abandon:** remove an existing todo only when the user explicitly gives up
  executing it. Record the supplied reason, or that no reason was supplied.
  `abandon` is an action, never a todo status.

A recorded todo is not authorization to execute its objective. Automatic
resolution is allowed for completed authorized work, but automatic creation and
automatic abandonment are not. Explicit read-only or no-write instructions
take precedence over automatic maintenance.

Todo documents may cite knowledge, supporting worklogs, and other active todos,
including explicit blocking dependencies; knowledge must not link back to todos.
Do not change knowledge while maintaining todos. Project scopes and their
navigation entries are permanent, even after their last todo is removed.
Before removing an item, find incoming todo references, preserve their history,
and reassess affected blockers. Resolving a prerequisite does not resolve its
dependents; abandoning one does not satisfy its dependents' release conditions.

## Reading Knowledge

Knowledge has two scopes:

- `knowledge/common/` for material shared across projects;
- `knowledge/projects/<project>/` for project-specific material.

Read knowledge in this order:

1. Open `knowledge/INDEX.md` to locate the scope.
2. Open the scope's `INDEX.md` to select a topic.
3. Open the topic's `INDEX.md` to locate documents.
4. Read the selected document and follow its related-knowledge and supporting
   worklog links when they affect the task.
5. For a repository source, use its URL, ref, resolved commit, and immutable
   status. Materialize it with `ref-repo.sh` when local source inspection is
   needed.

Do not infer current behavior from an old mutable branch reference. Refresh the
branch with `ref-repo.sh` before relying on it.

### Reuse-Driven Engineering Migration

Only when the current task references a knowledge document, that knowledge has
no corresponding tool project, and its logic has reusable value, migrate it using
[Reuse-driven migration](UPDATE_KNOWLEDGE.md#reuse-driven-migration). This is a
standing authorization for that bounded knowledge update and its required
worklog; a task explicitly restricted to read-only work takes precedence.

If a corresponding tool project already exists, do not silently migrate or
rewrite its knowledge. Such a knowledge migration requires an explicit user
request. Use the existing engineered project as it stands; do not redesign,
repackage, move, or refactor it merely to improve its engineering or to match a
newer template. Do not expand the authorized operation while migrating its
procedure. An unrelated tool or an empty `tools/` directory does not trigger
this restriction.

## Reference Repositories

Use:

```sh
./ref-repo.sh [--immutable] <repo-url> <ref>
```

- Use `--immutable` for tags.
- Full 40- or 64-character commit hashes are automatically immutable.
- Omit `--immutable` for branches and other refs that can move.
- Treat returned checkouts as disposable, read-only reference material.
- Never commit anything under `ref-repos/`.

The helper prints one absolute checkout path on stdout. Diagnostics go to
stderr. Cite the original URL and resolved commit, never the cache path.

## Delivery Checks

Before committing, verify that:

- all new repository content is English;
- every new file follows its contract above, in `UPDATE_KNOWLEDGE.md`, or in
  `UPDATE_TODOS.md`;
- all affected indexes contain valid relative links;
- cross-project logs link to one another;
- no `ref-repos/` content is tracked;
- each worklog records the validation actually performed.

For vault changes, verify that each committed credential file uses named
recipients, canonical OpenSSH public keys and SHA-512 key hashes in the
[encrypted record format](vault/README.md#record-format), and that its public
metadata omits credential values. Verify each key and name against the
recipient directory. Check relative links from knowledge and
worklogs to the credential file.

For todo changes, also verify complete and synchronized root/scope indexes,
valid statuses, unchanged project-scope navigation after removals, no examples
in real active lists, and no knowledge-to-todo links. For resolve or abandon,
verify that the worklog records the full commit hash that actually removed
each listed todo and that the worklog was committed after that removal.
Also check active todo references and blocking dependencies, including incoming
reference updates and any logged status changes when a prerequisite is removed.

Commit only intended repository-management changes. Do not include unrelated
project changes.
