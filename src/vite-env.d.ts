/// <reference types="vite/client" />

interface ImportMetaEnv {
  readonly VITE_CESIUM_ION_TOKEN?: string;
  readonly VITE_LOCAL_TERRAIN_URL?: string;
  /** Where the separate FloodSim 3D app is served (default http://127.0.0.1:5173/). */
  readonly VITE_FLOODSIM_URL?: string;
}

interface ImportMeta {
  readonly env: ImportMetaEnv;
}
