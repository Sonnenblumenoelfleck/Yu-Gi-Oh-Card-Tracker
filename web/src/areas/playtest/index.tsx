import { lazy } from "react";
import type { RouteObject } from "react-router";

export { isGuestAddress } from "./guestAddress";

export const routes: RouteObject[] = [
  { path: "/playtest", lazy: () => import("./PlaytestPage") },
  { path: "/playtest/engine", lazy: () => import("./EnginePage") },
  { path: "/playtest/engine/history", lazy: () => import("./EngineHistoryPage") },
];

/** Pages without signing in (the guest of an engine duel room, the duel engine's licences); the frame shows them instead of the app. */
export const GuestApp = lazy(() => import("./GuestPage").then((page) => ({ default: page.GuestApp })));
