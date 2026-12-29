# Build the documentation site

Edit the English, Russian and Simplified Chinese Markdown files under `docs/`. MkDocs renders the articles, resolves translated URLs and builds the search index. The site uses a custom HTML template and [COSS UI](https://coss.com/ui/docs) components. A reader needs only a browser.

## Preview locally

Use Python 3.12 or newer with venv, Node.js 24 and npm. The initial build needs network access to the package registries. Run these commands from the repository root on your workstation.

On Linux or WSL with Make, run

```bash
make docs
```

On Windows, use PowerShell or double-click `docs.bat`. The script creates `.venv-docs`. Set `DOCS_PYTHON` to the full path to `python.exe` if the Python launcher is unavailable.

```powershell
.\docs.bat
```

Open the address printed by MkDocs. English is the default. Use the language control to open the same guide in Russian or Simplified Chinese. Save a Markdown file to reload it. Press Ctrl+C to stop the server.

## Where to edit

| Path | Purpose |
| --- | --- |
| `docs/quick-start.md`, `docs/quick-start.ru.md` and `docs/quick-start.zh.md` | Sources for `/quick-start/`, `/ru/quick-start/` and `/zh/quick-start/` under the site root |
| `mkdocs.yml` | Navigation order, titles, translations, release link, icon names and exclusions |
| `overrides/main.html` | Static article, navigation, table of contents and links to translations |
| `docs-ui/src/ui/` | COSS UI registry components with local imports. License in `docs-ui/COSS-LICENSE` |
| `docs-ui/src/` | React controls, search, layout and typography |
| `docs/javascripts/` | Local command substitutions and worksheets |

Write language-neutral links such as `[Quick start](quick-start.md)` in all three languages. Raw HTML links bypass translation. Preserve machine identifiers and matching anchors. Use `[text](path.md#stable-id)` and add `{#stable-id}` to the destination heading in all three files for shared deep links.

After changing components or icons, rebuild the front end in a second terminal. The first preview installs dependencies from `docs-ui/package-lock.json`. Vite writes local fonts, styles, scripts, icons and license files into the ignored `docs/assets/ui/` directory. Never edit the generated files.

```bash
npm --prefix docs-ui run build
```

## Check before publication

- Linux or WSL — `make docs-build` installs dependencies, checks translation coverage and README links and builds all three languages in strict mode. The default output is `~/.local/share/solo-vps/docs-site`. To use the following browser check, run `make docs-build DOCS_SITE_DIR="$PWD/site"`.
- Windows — `.\docs.bat build` creates `site/`. Run `python scripts/validate_docs_i18n.py` for the language checks.

For the optional browser test, install Playwright and Chromium in a local Python environment. If Chrome is already installed, skip the browser download and append `--channel chrome` to the last command.

```bash
python -m pip install playwright
python -m playwright install chromium
python scripts/check_docs_routes.py site
```

The test serves the site at `/` and checks navigation on phones and desktops, search, language changes, themes, code tabs and worksheets. Keep the local build for preview. For the website and the release ZIP, use the `documentation-<commit>` artifact from the successful Documentation push run on `main` for the exact commit. It includes the licenses, source reference and revision marker. Publish that artifact to [the documentation domain](https://docs.solo-vps.smisla.net/). The workflow builds one site. Publication is a separate step. See the [publication checklist](../.github/DOCUMENTATION.md#publication).
