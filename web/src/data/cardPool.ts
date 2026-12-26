import { queryOptions } from "@tanstack/react-query";

import { api, take } from "../api/client";
import type { components } from "../api/schema";

export type CardPool = components["schemas"]["HistoryPool"];
export type Edition = components["schemas"]["Edition"];
export type PoolMeaning = components["schemas"]["PoolMeaning"];

/** Every card: no historical limit. */
export const ALL_CARDS: CardPool = { mode: "all", region: "eu", eligibility: "logical", editions: [], exclude_editions: [], era_only: false, allow_inferred: true, allow_unknown: false };

/** Whether a pool limits the cards at all. */
export const limits = (pool: CardPool | null | undefined): boolean =>
  !!pool && ((pool.mode ?? "all") !== "all" || (pool.exclude_editions ?? []).length > 0);

export type EditionChoices = components["schemas"]["EditionChoices"];
export const editionChoicesQuery = queryOptions({
  queryKey: ["decks", "editions", "choices"],
  queryFn: ({ signal }): Promise<EditionChoices> => take(api.GET("/api/v1/editions/choices", { signal })),
  staleTime: 60_000,
});

/** Every edition of a region with its date there, oldest first (the list is searched on the page). */
export const editionsQuery = (region: "eu" | "na" | "ocg") =>
  queryOptions({
    queryKey: ["decks", "editions", "list", region],
    queryFn: async ({ signal }) => (await take(api.GET("/api/v1/editions", { params: { query: { region, limit: 3000 } }, signal }))).editions,
    staleTime: 10 * 60_000,
  });

export const poolMeaningQuery = (pool: CardPool) =>
  queryOptions({
    queryKey: ["decks", "editions", "pool", pool],
    queryFn: ({ signal }): Promise<PoolMeaning> => take(api.POST("/api/v1/editions/pool", { body: pool, signal })),
  });
