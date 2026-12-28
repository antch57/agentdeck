# How releases ship

Releases are cut by workflows from Conventional Commits.

## Releases

Releases are automated from Conventional Commits; nothing is tagged by hand.

1. **Release pull request.** Every push to `main` runs
   `.github/workflows/semantic-version.yml`. It reads the commits since the
   last release tag and picks the bump:

   - `feat` -> MINOR
   - `fix`, `perf`, `refactor`, `revert`, and release-worthy `docs` -> PATCH
   - `!` or a `BREAKING CHANGE:` footer -> MAJOR
   - other types, such as `chore`, `ci`, `test`, and `style`, do not release

   When something is release-worthy it opens (or refreshes) a
   `chore/release-vMAJOR.MINOR.PATCH` pull request that bumps the version in
   all four manifests: `plugin.json`, `.claude-plugin/plugin.json`,
   `.claude-plugin/marketplace.json` and `.github/plugin/marketplace.json`.
   They must stay at the same `MAJOR.MINOR.PATCH` version.
2. **Tag.** Merging that pull request runs `tag-release.yml`, which checks the
   manifests and pushes the matching annotated `vMAJOR.MINOR.PATCH` tag. A tag pushed with the
   workflow's `GITHUB_TOKEN` does not start other workflows, so the same job
   then starts `release.yml` for that tag with `gh workflow run` (this needs the
   `actions: write` permission).
3. **GitHub Release.** The tag triggers `release.yml`, which builds the
   reproducible `.tar.gz` and `.zip` source archives and publishes them with
   the repository's `GITHUB_TOKEN`. Repository settings must allow GitHub
   Actions to create releases.
4. **Homebrew tap pull request.** After a successful release the same workflow
   downloads the tarball, computes its SHA-256 and opens a pull request in
   `antch57/homebrew-tap` that updates `agentdeck.rb`. It needs a
   fine-grained `HOMEBREW_TAP_TOKEN` secret with Contents and Pull requests
   read/write on that repository; no token is stored in the repository. Once
   the tap pull request is merged, `brew upgrade agentdeck` picks the release
   up.

Preview the next release without changing anything, and run the packaging
checks locally:

```sh
python3 scripts/release_version.py --dry-run
python3 scripts/package.py --check
python3 scripts/package.py --check --tag v0.7.1
python3 scripts/package.py --output-dir dist
```

If the GitHub Release is already published but the Homebrew job needs a retry,
use the `release.yml` **Run workflow** action and enter the existing
`release_tag` (for example, `v0.7.1`). That path skips GitHub Release
publication, downloads only that tagged asset, and opens or updates the
formula pull request.

## Homebrew formula

`agentdeck.rb` in this repository is only the seed for the tap: the workflow
copies it to `antch57/homebrew-tap/agentdeck.rb` when the tap has none, then
rewrites its URL and checksum on every release. The formula is excluded from
the release archives because it belongs in the tap. It installs the archive
under `libexec`, exposes `bin/agentdeck`, and its `test` block checks that the
launcher runs. For a local checksum of an archive built from the same commit,
use `shasum -a 256 dist/agentdeck-<version>.tar.gz`; the tap update verifies
the downloaded release asset on its own.
