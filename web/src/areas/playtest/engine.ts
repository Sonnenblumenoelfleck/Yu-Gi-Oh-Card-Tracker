import { keepPreviousData, queryOptions } from "@tanstack/react-query";

import { api, take } from "../../api/client";
import type { components } from "../../api/schema";

type Schemas = components["schemas"];
export type EngineSetup = Schemas["EngineSetup"];
export type EngineView = Schemas["EngineDuelView"];
export type Panel = Schemas["Panel"];
export type Prompt = Schemas["Prompt"];
export type PanelAction = Schemas["PanelAction"];
export type EngineChoice = Schemas["EngineChoice"];
export type StartAsk = Schemas["StartAsk"];
export type DeckCheck = Schemas["DeckCheck"];
export type HistoryRow = Schemas["HistoryRow"];

/** The seat this browser plays: kept on the device, as the duel is. */
export interface Seat {
  id: string;
  token: string;
  mode: string;
}

export const engineSetupQuery = queryOptions({
  queryKey: ["decks", "engine-duel", "setup"],
  queryFn: ({ signal }): Promise<EngineSetup> => take(api.GET("/api/v1/engine-duels/setup", { signal })),
});

/** Asked again while the duel runs: the other side, the AI or the engine may move at any time. */
export const engineViewQuery = (seat: Seat) =>
  queryOptions({
    queryKey: ["decks", "engine-duel", "view", seat.id, seat.token],
    queryFn: ({ signal }): Promise<EngineView> =>
      take(api.GET("/api/v1/engine-duels/{duel_id}", { params: { path: { duel_id: seat.id }, query: { token: seat.token } }, signal })),
    refetchInterval: (query) => (query.state.data?.panel.status === "active" || !query.state.data ? 700 : false),
    placeholderData: keepPreviousData,
  });

export const historyQuery = queryOptions({
  queryKey: ["decks", "engine-duel", "history"],
  queryFn: async ({ signal }) => (await take(api.GET("/api/v1/engine-duels/history", { signal }))).duels,
});

export const startDuel = (body: StartAsk) => take(api.POST("/api/v1/engine-duels", { body }));
export const checkDecks = (format: string, decks: string[], collection?: string) =>
  take(api.POST("/api/v1/engine-duels/check", { body: { format, decks, collection: collection ?? null } }));
export const decide = (seat: Seat, seq: number, choice: EngineChoice) =>
  take(api.POST("/api/v1/engine-duels/{duel_id}/choice", { params: { path: { duel_id: seat.id } }, body: { token: seat.token, seq, choice } }));
export const giveUp = (seat: Seat) =>
  take(api.POST("/api/v1/engine-duels/{duel_id}/surrender", { params: { path: { duel_id: seat.id } }, body: { token: seat.token } }));
export const namesFor = (seat: Seat, q: string) =>
  take(api.GET("/api/v1/engine-duels/{duel_id}/names", { params: { path: { duel_id: seat.id }, query: { token: seat.token, q } } }));
export const checkReplay = (id: string) => take(api.POST("/api/v1/engine-duels/history/{duel_id}/replay", { params: { path: { duel_id: id } } }));

/** `3 min 20 s` */
export const duration = (seconds: number | null | undefined): string =>
  seconds === null || seconds === undefined ? "-" : `${Math.floor(seconds / 60)} min ${Math.round(seconds % 60)} s`;

/** The actions that belong to a card of the board. */
export const actionsOf = (prompt: Prompt | null | undefined, card: string): PanelAction[] =>
  (prompt?.actions ?? []).filter((action) => action.card === card);
