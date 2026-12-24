import { queryOptions } from "@tanstack/react-query";

import { api, take } from "../api/client";

/** Friends, requests, blocked accounts and privacy of this account (fork, docs/Social.md). */
export const friendsQuery = queryOptions({
  queryKey: ["settings", "social"],
  queryFn: ({ signal }) => take(api.GET("/api/v1/social", { signal })),
});

export const notificationsQuery = queryOptions({
  queryKey: ["settings", "social", "notifications"],
  queryFn: ({ signal }) => take(api.GET("/api/v1/social/notifications", { signal })),
});

export const myShares = queryOptions({
  queryKey: ["settings", "social", "shares"],
  queryFn: ({ signal }) => take(api.GET("/api/v1/social/shares", { signal })),
});

export const sharedWithMe = queryOptions({
  queryKey: ["settings", "social", "shared-with-me"],
  queryFn: ({ signal }) => take(api.GET("/api/v1/social/shared-with-me", { signal })),
});

export const myOffersQuery = queryOptions({
  queryKey: ["settings", "social", "offers"],
  queryFn: ({ signal }) => take(api.GET("/api/v1/social/trades/offers", { signal })),
});

export const proposalsQuery = queryOptions({
  queryKey: ["settings", "social", "proposals"],
  queryFn: ({ signal }) => take(api.GET("/api/v1/social/trades/proposals", { signal })),
});
