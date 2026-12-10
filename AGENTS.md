# Client repository rules

This repository is the single source for the installable `atrium-client`
package and `atrium` command. The gateway implementation belongs in the
separate Atrium repository. Keep gateway operator controls out of this
consumer package.

Before editing, inspect `git status` and work on a named `experiment/*` or
`cleanup/*` branch in a separate worktree. Do not edit a checkout used by an
installed client. Keep experimental scripts, raw traces, credentials, machine
paths and generated `build/` or `dist/` files outside this source tree. Commit
coherent changes with their tests and rollback commit. Merge into `main` only
after code review and relevant tests pass; leave failed experiments on their
branches.

`source-layout.json` is the inventory of shipped modules, resources and tests.
When adding or retiring one, update that inventory in the same commit. Delete
retired files from the active tree; Git history retains them. Run
`python scripts/check_source_truth.py` and
`python -m unittest discover -s tests -q` before promotion. CI runs both on
pull requests and pushes. The boundary check rejects undeclared files, build
artifacts, entry-point drift and machine-specific paths.

The simple OpenCode session API owns a restricted local tool policy. The raw
session API passes through OpenCode's native tools and permissions. Preserve
both contracts; do not copy OpenCode's protocol into another client module.
