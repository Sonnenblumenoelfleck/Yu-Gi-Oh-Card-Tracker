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

/** How a page reaches its seat: by the duel's own token (at this device, the host of a room) or through a room (the guest). */
type Key = readonly ["decks", ...unknown[]];

export interface SeatLink {
  key: Key;
  view: (signal?: AbortSignal) => Promise<EngineView>;
  decide: (seq: number, choice: EngineChoice) => Promise<unknown>;
  giveUp: () => Promise<unknown>;
  names: (q: string) => Promise<{ names: { code: number; name: string }[] }>;
}

export const seatLink = (seat: Seat): SeatLink => ({
  key: ["decks", "engine-duel", "view", seat.id, seat.token],
  view: (signal) => take(api.GET("/api/v1/engine-duels/{duel_id}", { params: { path: { duel_id: seat.id }, query: { token: seat.token } }, signal })),
  decide: (seq, choice) => take(api.POST("/api/v1/engine-duels/{duel_id}/choice", { params: { path: { duel_id: seat.id } }, body: { token: seat.token, seq, choice } })),
  giveUp: () => take(api.POST("/api/v1/engine-duels/{duel_id}/surrender", { params: { path: { duel_id: seat.id } }, body: { token: seat.token } })),
  names: (q) => take(api.GET("/api/v1/engine-duels/{duel_id}/names", { params: { path: { duel_id: seat.id }, query: { token: seat.token, q } } })),
});

export const guestLink = (code: string, token: string): SeatLink => ({
  key: ["decks", "engine-duel", "guest", code, token],
  view: (signal) => take(api.GET("/api/v1/duel-public/rooms/{code}/duel", { params: { path: { code }, query: { token } }, signal })),
  decide: (seq, choice) => take(api.POST("/api/v1/duel-public/rooms/{code}/choice", { params: { path: { code } }, body: { token, seq, choice } })),
  giveUp: () => take(api.POST("/api/v1/duel-public/rooms/{code}/surrender", { params: { path: { code } }, body: { token } })),
  names: (q) => take(api.GET("/api/v1/duel-public/rooms/{code}/names", { params: { path: { code }, query: { token, q } } })),
});

/** Asked again while the duel runs: the other side, the AI or the engine may move at any time. */
export const engineViewQuery = (link: SeatLink) =>
  queryOptions({
    queryKey: link.key,
    queryFn: ({ signal }): Promise<EngineView> => link.view(signal),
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
export const checkReplay = (id: string) => take(api.POST("/api/v1/engine-duels/history/{duel_id}/replay", { params: { path: { duel_id: id } } }));

/** `3 min 20 s` */
export const duration = (seconds: number | null | undefined): string =>
  seconds === null || seconds === undefined ? "-" : `${Math.floor(seconds / 60)} min ${Math.round(seconds % 60)} s`;

/** The actions that belong to a card of the board. */
export const actionsOf = (prompt: Prompt | null | undefined, card: string): PanelAction[] =>
  (prompt?.actions ?? []).filter((action) => action.card === card);

// Multiplayer rooms. The host's routes need its session; the guest's are public and know only its token.
export type RoomState = Schemas["RoomState"];
export type RoomAsk = Schemas["RoomAsk"];
export type RoomCreated = Schemas["RoomCreated"];

export interface RoomLink {
  key: Key;
  role: "host" | "guest";
  state: (signal?: AbortSignal) => Promise<RoomState>;
  rename: (name: string) => Promise<unknown>;
  deck: (body: { deck?: string | null; ydk?: string | null }) => Promise<DeckCheck>;
  ready: (ready: boolean) => Promise<{ duel?: string | null }>;
  seat: (duel: string) => SeatLink;
}

export const hostRoom = (code: string, token: string): RoomLink => ({
  key: ["decks", "engine-duel", "room", code, token],
  role: "host",
  state: (signal) => take(api.GET("/api/v1/engine-duels/rooms/{code}", { params: { path: { code }, query: { token } }, signal })),
  rename: (name) => take(api.PATCH("/api/v1/engine-duels/rooms/{code}", { params: { path: { code } }, body: { token, name } })),
  deck: (body) => take(api.PUT("/api/v1/engine-duels/rooms/{code}/deck", { params: { path: { code } }, body: { token, ...body } })),
  ready: (ready) => take(api.POST("/api/v1/engine-duels/rooms/{code}/ready", { params: { path: { code } }, body: { token, ready } })),
  seat: (duel) => seatLink({ id: duel, token, mode: "multiplayer" }),
});

export const guestRoom = (code: string, token: string): RoomLink => ({
  key: ["decks", "engine-duel", "guest-room", code, token],
  role: "guest",
  state: (signal) => take(api.GET("/api/v1/duel-public/rooms/{code}", { params: { path: { code }, query: { token } }, signal })),
  rename: (name) => take(api.PATCH("/api/v1/duel-public/rooms/{code}", { params: { path: { code } }, body: { token, name } })),
  deck: (body) => take(api.PUT("/api/v1/duel-public/rooms/{code}/deck", { params: { path: { code } }, body: { token, ...body } })),
  ready: (ready) => take(api.POST("/api/v1/duel-public/rooms/{code}/ready", { params: { path: { code } }, body: { token, ready } })),
  seat: () => guestLink(code, token),
});

export const roomQuery = (link: RoomLink) =>
  queryOptions({ queryKey: link.key, queryFn: ({ signal }) => link.state(signal), refetchInterval: 1000 });

export const openRoom = (body: RoomAsk): Promise<RoomCreated> => take(api.POST("/api/v1/engine-duels/rooms", { body }));
export const closeRoom = (code: string, token: string) => take(api.DELETE("/api/v1/engine-duels/rooms/{code}", { params: { path: { code }, query: { token } } }));
export const inviteOf = (code: string, guestToken: string) => `${window.location.origin}/duel/join/${code}?t=${encodeURIComponent(guestToken)}`;

export const licensesQuery = queryOptions({
  queryKey: ["decks", "engine-duel", "licenses"],
  queryFn: ({ signal }) => take(api.GET("/api/v1/duel-public/licenses", { signal })),
});
