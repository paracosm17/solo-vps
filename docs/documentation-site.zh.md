# 构建文档站点

每篇公开指南在 `docs/` 下都包含英文、俄文和简体中文三个 Markdown 文件。MkDocs 渲染文章、处理不同语言的链接并生成搜索索引。界面采用自定义 HTML 模板和 [COSS UI](https://coss.com/ui/docs) 组件。读者只需要浏览器。

## 本地预览

在工作站上准备 Python 3.12 或更高版本、venv、Node.js 24 和 npm。首次构建需要访问软件包仓库。请在项目根目录执行命令。

在安装了 Make 的 Linux 或 WSL 上运行以下命令。

```bash
make docs
```

在 Windows 上使用 PowerShell 或双击 `docs.bat`。脚本会创建 `.venv-docs`。若无法使用 Python 启动器，请将 `DOCS_PYTHON` 设为 `python.exe` 的完整路径。

```powershell
.\docs.bat
```

打开 MkDocs 输出的地址。网站默认显示英文。用语言菜单可以在同一篇文章的三个版本间切换。保存 Markdown 后页面自动刷新。按 Ctrl+C 停止预览。

## 修改文件

| 路径 | 内容 |
| --- | --- |
| `docs/quick-start.md`、`docs/quick-start.ru.md`、`docs/quick-start.zh.md` | 站点根目录下的 `/quick-start/`、`/ru/quick-start/` 和 `/zh/quick-start/` |
| `mkdocs.yml` | 导航顺序、标题、翻译、版本链接、图标名称和排除规则 |
| `overrides/main.html` | 静态文章、导航、本页目录和语言链接 |
| `docs-ui/src/ui/` | 使用本地导入路径的 COSS UI 组件，许可证见 `docs-ui/COSS-LICENSE` |
| `docs-ui/src/` | React 控件、搜索、布局和排版 |
| `docs/javascripts/` | 命令参数替换和交互式计算工具 |

三种语言的链接都使用无语言后缀的路径，如 `[快速入门](quick-start.md)`。原生 HTML 链接不会自动切换语言。保留命令标识符和共用锚点。要链接特定章节，请使用 `[文字](path.md#stable-id)`，并在三个版本的目标标题后添加 `{#stable-id}`。

首次预览会按 `docs-ui/package-lock.json` 安装依赖。修改组件或图标后，在另一个终端中重新构建前端。Vite 将本地字体、样式、脚本、图标和许可证写入 Git 忽略的 `docs/assets/ui/` 目录。不要直接修改生成的文件。

```bash
npm --prefix docs-ui run build
```

## 发布前检查

- 在 Linux 或 WSL 上，`make docs-build` 安装依赖、检查翻译覆盖率和 README 链接，并以严格模式构建三种语言的站点。默认输出到 `~/.local/share/solo-vps/docs-site`。要执行下面的浏览器检查，请运行 `make docs-build DOCS_SITE_DIR="$PWD/site"`。
- 在 Windows 上，`.\docs.bat build` 输出到 `site/`。运行 `python scripts/validate_docs_i18n.py` 检查语言版本。

可选的浏览器检查需要在本地 Python 环境安装 Playwright 和 Chromium。如果已安装 Chrome，可以跳过浏览器下载，在最后一条命令后加上 `--channel chrome`。

```bash
python -m pip install playwright
python -m playwright install chromium
python scripts/check_docs_routes.py site
```

此测试通过 `/` 路径访问站点，验证桌面和移动端导航、搜索、语言切换、主题、代码选项卡及计算工具。本地构建仅供预览。发布网站和发行版 ZIP 时，请使用目标提交推送到 `main` 后由成功运行的 Documentation 工作流生成的 `documentation-<commit>` 制品。该制品包含许可证、源码链接和版本标记。将制品内容发布到[文档域名](https://docs.solo-vps.smisla.net/zh/)。GitHub Pages 仅保留旧书签的跳转页。请参阅[发布清单](../.github/DOCUMENTATION.md#publication)。
