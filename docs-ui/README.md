# Solo VPS docs UI

Use [the site guide](../docs/documentation-site.md) for preview and browser checks. The production site is static. MkDocs supplies the localized article, links and navigation. Vite bundles the interactive controls and local assets for English, Russian and Simplified Chinese.

The components in `src/ui/` come from the [COSS UI registry](https://coss.com/ui/docs). Each file corresponds to the same registry name under `https://coss.com/ui/r/{name}.json`. The imports point to local components and `src/utils.ts`. The [MIT notice](COSS-LICENSE) accompanies the source and the built site. Review registry changes as source changes. The build never fetches registry components.

To iterate after the first install, run `npm run build` here and rebuild the site. The icon sprite reads the names in `mkdocs.yml`. The search dialog loads the generated index on demand and filters entries to the current locale.
