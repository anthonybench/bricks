# Publishing

`sleepybricks` is published to [PyPI](https://pypi.org/project/sleepybricks/)
automatically by GitHub Actions. A manual fallback with
[Poetry](https://python-poetry.org/) is described below.

## Automatic (GitHub Actions)

[`.github/workflows/publish.yml`](../.github/workflows/publish.yml) runs on every
push to `main`:

1. **test** — `uv run --extra dev pytest` (a failure stops the release).
2. **build** — `uv build` produces the wheel and sdist in `dist/` using the
   Poetry backend declared in `pyproject.toml`.
3. **publish** — uploads with `pypa/gh-action-pypi-publish`, authenticated by the
   `PYPI_API_TOKEN` repository secret, with `skip-existing: true`.

Because existing versions are skipped, **a push only releases when the version
changed**. To cut a release:

1. Bump `version` in `pyproject.toml` (PyPI rejects re-uploading a version), e.g.
   with `poetry version patch` (or `minor` / `major` / `<explicit-version>`), or
   by editing it directly.
2. Commit and push (or merge) to `main`.
3. Watch the `publish` workflow run, then verify:

   ```sh
   uv tool upgrade sleepybricks
   sleepybricks --version
   ```

Pushes to `main` that don't touch the version still run the tests and build, and
then publish nothing.

## Manual (Poetry)

Use this if CI is unavailable, or to smoke-test on TestPyPI first.

### Prerequisites

- Poetry installed (`uv tool install poetry`).
- A PyPI account with maintainer access to the `sleepybricks` project.
- A PyPI API token, configured once:

  ```sh
  poetry config pypi-token.pypi <your-token>
  ```

### Release

1. Bump the version:

   ```sh
   poetry version patch   # or: minor | major | <explicit-version>
   ```

2. Build the wheel and sdist into `dist/`:

   ```sh
   poetry build
   ```

3. (Optional) Smoke-test on TestPyPI:

   ```sh
   poetry config repositories.testpypi https://test.pypi.org/legacy/
   poetry publish -r testpypi
   ```

4. Publish to PyPI:

   ```sh
   poetry publish
   ```

   Steps 2 and 4 can be combined with `poetry publish --build`.

5. Verify the release:

   ```sh
   uv tool upgrade sleepybricks
   ```
