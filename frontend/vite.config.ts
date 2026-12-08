import { mkdirSync, readFileSync, writeFileSync } from "node:fs";
import { fileURLToPath } from "node:url";
import react from "@vitejs/plugin-react";
import { defineConfig } from "vitest/config";

const here = fileURLToPath(new URL(".", import.meta.url));
const pkg = JSON.parse(readFileSync(new URL("./package.json", import.meta.url), "utf8")) as {
  version: string;
};

/** Records the module ids that end up in the bundle, for the license file. */
function recordModules() {
  return {
    name: "okasa-record-modules",
    generateBundle(_: unknown, bundle: Record<string, { type: string; modules?: Record<string, unknown> }>) {
      const ids = new Set<string>();
      for (const item of Object.values(bundle)) {
        if (item.type === "chunk" && item.modules) for (const id of Object.keys(item.modules)) ids.add(id);
      }
      mkdirSync(`${here}.build`, { recursive: true });
      writeFileSync(`${here}.build/modules.json`, JSON.stringify([...ids].sort(), null, 1));
    },
  };
}

export default defineConfig(({ mode }) => ({
  plugins: [react(), recordModules()],
  define: mode === "test" ? { __VIEWER_VERSION__: JSON.stringify(pkg.version) } : {
    "process.env.NODE_ENV": JSON.stringify("production"),
    __VIEWER_VERSION__: JSON.stringify(pkg.version),
  },
  server: { fs: { allow: ["..", "../.."] } },
  build: {
    outDir: "../src/okasa/_static/viewer",
    emptyOutDir: true,
    target: "es2022",
    sourcemap: false,
    minify: false,
    cssMinify: true,
    rolldownOptions: { output: { minify: true } },
    cssCodeSplit: false,
    lib: {
      entry: "src/index.ts",
      formats: ["es"],
      fileName: () => "viewer.js",
      cssFileName: "viewer",
    },
  },
  test: {
    environment: "jsdom",
    include: ["tests/**/*.test.ts", "tests/**/*.test.tsx"],
    // Mount tests run ELK on the main thread. Under a full parallel run they need more than the default 5 s.
    testTimeout: 15000,
    maxWorkers: 6,

  },
}));
