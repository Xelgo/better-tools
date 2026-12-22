---
title: Related Tooling
---

This is an overview of related tooling for features Knip does not support.

## Unused imports & variables

Knip doesn't look for unused imports and variables within a file. The focus is
on exported values and types across files.

Use [ESLint][1], [Biome][2] or [oxlint][3] to find unused variables within
files.

Use remove-unused-vars to remove unused code within files, but in a more
valiant way. Using input from any of the above linters, it actually removes a
lot more unused code. This pairs great with Knip.

## Unused properties

Knip does not yet support finding unused members of types, interfaces and
objects. This includes returned objects from exported functions and objects
passed as React component props.

Knip does support finding unused members of enums and classes, and exported
values and types on imported namespaces.

## Circular dependencies

Knip has no issues with circular dependencies, and does not report them. Tools
that do support this include DPDM, Madge and skott.

## Cleanup

The [e18e.dev][8] website and in particular the [Cleanup][9] section is a great
resource when dealing with technical debt.

[1]: https://eslint.org
[2]: https://biomejs.dev/linter/
[3]: https://oxc.rs/docs/guide/usage/linter.html
[8]: https://e18e.dev
[9]: https://e18e.dev/guide/cleanup.html
