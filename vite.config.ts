import { defineConfig } from "vite";
import react from "@vitejs/plugin-react";
import cesium from "vite-plugin-cesium";
import type { Plugin as PostcssPlugin, Rule } from "postcss";

// Readable small text: the interface uses many 6-11px labels. Give each a floor so the
// smallest show at 10.5px and 10-12px text at about 11-12px; 13px and up is unchanged.
// SVG text is skipped (chart labels scale with their chart).
const SVG_SELECTOR = /(^|[\s>+~,(])(svg|text)(?=$|[\s.:#[,>+~)])/;
// PostCSS visits a changed declaration again; raise each one only once.
const raised = new WeakSet<object>();
const readableText: PostcssPlugin = {
  postcssPlugin: "flood-sim-readable-text",
  Declaration: {
    "font-size"(declaration) {
      const match = /^(\d*\.?\d+)px$/.exec(declaration.value.trim());
      if (!match) return;
      if (SVG_SELECTOR.test((declaration.parent as Rule | undefined)?.selector ?? "")) return;
      const px = Number(match[1]);
      const floor = 10.5 + Math.max(0, px - 8) * 0.35;
      if (raised.has(declaration)) return;
      raised.add(declaration);
      if (floor > px) declaration.value = `${+floor.toFixed(2)}px`;
    },
  },
};

// FLOOD_SIM_API_PORT points the dev proxy at another copy of the data service (default 8010).
const apiTarget = `http://127.0.0.1:${process.env.FLOOD_SIM_API_PORT ?? "8010"}`;

export default defineConfig({
  plugins: [react(), cesium({ devMinifyCesium: true })],
  css: { postcss: { plugins: [readableText] } },
  server: {
    port: 5174,
    strictPort: true,
    watch: {
      ignored: [
        "**/.venv/**",
        "**/workspace/**",
        "**/test-results/**",
        "**/playwright-report/**",
      ],
    },
    proxy: {
      "/api": apiTarget,
      "/outputs": apiTarget,
    },
  },
});
