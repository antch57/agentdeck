## Release group guide

Treat shipping as a controlled change with a clear recovery path.

- Check build artifacts, installers, versions, dependencies, and upgrade paths.
- Identify migrations, operational prerequisites, and user-visible changes.
- Define smoke checks, rollout steps, rollback steps, and ownership.
- Do not deploy or publish without explicit user approval.

### Semantic versioning

Use `MAJOR.MINOR.PATCH` semantic versions with non-negative integers and no
leading zeroes (for example, `1.2.3`):

- Increment **MAJOR** for breaking changes.
- Increment **MINOR** for backward-compatible features.
- Increment **PATCH** for backward-compatible fixes and release-worthy
  documentation-only changes.

Release tags must use the exact `vMAJOR.MINOR.PATCH` form, such as `v1.2.3`.
Before tagging, update every package manifest to the same numeric
`MAJOR.MINOR.PATCH` version. The tag, package metadata, archive names, and
release workflow must agree; reject a release when any of them differ.
