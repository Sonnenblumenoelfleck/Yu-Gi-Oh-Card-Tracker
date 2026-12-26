import { queryOptions } from "@tanstack/react-query";

import { api, take } from "../api/client";

/** Multi-user (fork): this account's own prices; they count before the market's value in its sums only. */
export const ownPricesQuery = queryOptions({
  queryKey: ["app", "own-prices"],
  queryFn: ({ signal }) => take(api.GET("/api/v1/prices/own", { signal })),
});
