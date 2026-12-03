/// <reference types="vite/client" />

interface ImportMetaEnv {
  /** Backend API base, e.g. http://127.0.0.1:8765/api/v1 */
  readonly VITE_API_BASE?: string;
}

interface ImportMeta {
  readonly env: ImportMetaEnv;
}
