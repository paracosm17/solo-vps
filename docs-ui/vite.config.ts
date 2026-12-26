import { readFileSync } from "node:fs";
import { createElement } from "react";
import { renderToStaticMarkup } from "react-dom/server";
import * as lucide from "lucide-react";
import { defineConfig } from "vite";
import tailwindcss from "@tailwindcss/vite";

// The static navigation uses the same icons as the React controls.
function sprite() {
  const config = readFileSync("../mkdocs.yml", "utf8");
  const names = new Set(["ChevronRight", "ArrowRight", "ArrowLeft", "Pencil", "List", "MessageCircle", "Menu", "BookOpen"]);
  for (const match of config.matchAll(/^    [\w-]+: ([A-Z]\w+)$/gm)) names.add(match[1]);
  return '<svg xmlns="http://www.w3.org/2000/svg">' + Array.from(names, name =>
    renderToStaticMarkup(createElement(lucide[name], { strokeWidth: 1.8 }))
      .replace('width="24" height="24"', "").replace("<svg ", `<symbol id="${name}" `).replace("</svg>", "</symbol>")
  ).join("") + "</svg>";
}

export default defineConfig({
  base: "./",
  plugins: [tailwindcss(), {
    name: "navigation-icons",
    generateBundle() {
      this.emitFile({ type: "asset", fileName: "icons.svg", source: sprite() });
      for (const [fileName, path] of Object.entries({
        coss: "COSS-LICENSE", inter: "node_modules/@fontsource-variable/inter/LICENSE",
        lucide: "node_modules/lucide-react/LICENSE"
      })) this.emitFile({ type: "asset", fileName: fileName + "-license.txt", source: readFileSync(path) });
    },
  }],
  build: {
    outDir: "../docs/assets/ui",
    emptyOutDir: true,
    rolldownOptions: {
      input: "src/main.tsx",
      onwarn(warning, warn) { if (warning.code !== "MODULE_LEVEL_DIRECTIVE") warn(warning) },
      output: { entryFileNames: "docs.js", assetFileNames: "[name][extname]" }
    }
  },
});
