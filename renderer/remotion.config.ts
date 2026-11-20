import path from "path";
import { Config } from "@remotion/cli/config";

Config.setVideoImageFormat("jpeg");
Config.setOverwriteOutput(true);

// A plan may name components of its own, each a file in its project's folder (the plan's `components`). render.py
// writes a module beside the plan that imports them and names it in CUTROOM_COMPONENTS; the renderer imports it as
// `cutroom-components` (src/kit/index.tsx), else src/kit/none.ts. A component file outside this folder finds react
// and remotion in this folder's node_modules.
Config.overrideWebpackConfig((config) => ({
  ...config,
  resolve: {
    ...config.resolve,
    alias: {
      ...(config.resolve?.alias ?? {}),
      "cutroom-components$": process.env.CUTROOM_COMPONENTS || path.join(process.cwd(), "src", "kit", "none.ts"),
    },
    modules: [...(config.resolve?.modules ?? ["node_modules"]), path.join(process.cwd(), "node_modules")],
  },
}));
