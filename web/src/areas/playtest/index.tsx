import type { RouteObject } from "react-router";

export const routes: RouteObject[] = [
  { path: "/playtest", lazy: () => import("./PlaytestPage") },
  { path: "/playtest/engine", lazy: () => import("./EnginePage") },
  { path: "/playtest/engine/history", lazy: () => import("./EngineHistoryPage") },
];
