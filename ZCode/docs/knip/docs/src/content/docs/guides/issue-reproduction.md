---
title: Issue Reproduction
sidebar:
  order: 4
---

If you encounter an issue or false positives when using Knip, you can open an
issue on GitHub. This will help you in your project, and will also improve
Knip for everyone else!

Think of Knip as a kitchen sink, it handles a large amount of projects and
configurations, and your project is different from all others. Many factors may
influence the issue at hand, such as:

- Code syntax, import and export structure in source files
- Dependencies, scripts and entry files in `package.json`
- TypeScript configuration in `tsconfig.json`
- Enabled plugins and related configuration files
- Dependent or depending workspaces in a monorepo
- Knip configuration in `knip.json`

## Keep it minimal

Create the minimum of source code and configuration with a few files to
reproduce and demonstrate the issue. Having this as a basis has many benefits:

- Minimize barriers and unrelated contextual overhead
- Optimize shared understanding of the situation
- Serves as a "contract" to fix the actual issue
- Files serve as a fixture to the project

Providing this with an issue description will help us help you and improve the
chances the issue can be looked into efficiently and in a timely manner.

Useful **complements** to a minimal reproduction might include:

- Screenshots, videos, code snippets or log output
- Links to an existing project repository
- Applications scaffolded by tools like Angular or Svelte CLI

## Before opening an issue

Before opening an issue, please make sure you:

- are using the latest version
- have read the relevant documentation
- have searched existing issues
- have checked the list of [known issues][2]

Please file only a single issue at a time, so each of them can be labeled and
tracked separately.

There is no need to open an issue if you're going to submit a pull request to
close it right away anyway. In that case it's preferred to keep things central
in either an issue or pull request.

## Templates

Use a small project or a minimal monorepo. Share it through [CodeSandbox][7] or
[StackBlitz][8] and include the commands needed to reproduce the issue.

## Alternatives

Other solutions to share a minimal and reproducible case may work well too,
including:

- A public repository on e.g. GitHub or GitLab.
- A pull request with a new test and/or fixture folder.

The goal is to have an easy and common understanding and reproduction. If you're
unable to create a reproduction using one of the methods described then please
clearly explain this in the issue or [contact me][11].

## Pull Request

The optimal way is to add fixtures and failing tests to the Knip repository, and
open a pull request to discuss the issue! Also see instructions for
development.

[2]: https://knip.dev/reference/known-issues
[7]: https://codesandbox.io
[8]: https://stackblitz.com
[11]: https://github.com/webpro
