// The project's own components, a module render.py writes beside the plan (renderer/remotion.config.ts).
declare module "cutroom-components" {
  import type React from "react";
  // eslint-disable-next-line @typescript-eslint/no-explicit-any
  export const OWN: Record<string, React.FC<any>>;
}
