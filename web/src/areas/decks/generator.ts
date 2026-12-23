import { queryOptions } from "@tanstack/react-query";

import { api, take } from "../../api/client";
import type { components } from "../../api/schema";

type Schemas = components["schemas"];
export type GeneratorAsk = Schemas["GeneratorAsk"];
export type GeneratorJob = Schemas["GeneratorJob"];
export type GeneratorResult = Schemas["GeneratorResult"];
export type Proposal = Schemas["Proposal"];
export type GeneratorChoices = Schemas["GeneratorChoices"];
export type GeneratorHands = Schemas["GeneratorHands"];
export type MechanicState = "allowed" | "required" | "forbidden";
export type GeneratedCards = NonNullable<GeneratorJob["cards"]>;

export const generatorChoicesQuery = queryOptions({
  queryKey: ["decks", "generator", "choices"],
  queryFn: ({ signal }) => take(api.GET("/api/v1/generator/choices", { signal })),
  staleTime: 5 * 60_000,
});

/** A job, asked again every second while it runs. */
export const generatorJobQuery = (id: string, run = 0) =>
  queryOptions({
    queryKey: ["decks", "generator", "job", id, run],
    queryFn: ({ signal }) => take(api.GET("/api/v1/generator/jobs/{job_id}", { params: { path: { job_id: id } }, signal })),
    refetchInterval: (query) => (query.state.data && !isRunning(query.state.data) ? false : 1000),
  });

export const isRunning = (job: Pick<GeneratorJob, "status">): boolean => job.status === "queued" || job.status === "running";

export const startGeneration = (body: GeneratorAsk) => take(api.POST("/api/v1/generator/jobs", { body }));
export const startUpgrade = (body: GeneratorAsk, deck: Pick<Proposal, "main" | "extra">, id: string) =>
  take(api.POST("/api/v1/generator/upgrades", { body: { ...body, deck: { main: deck.main, extra: deck.extra ?? [] }, deck_id: id } }));
export const testHands = (deck: Pick<Proposal, "main" | "extra" | "goal_key">) =>
  take(api.POST("/api/v1/generator/opening-hands", { body: { main: deck.main, extra: deck.extra ?? [], goal: deck.goal_key } }));
export const stopGeneration = (id: string) => take(api.DELETE("/api/v1/generator/jobs/{job_id}", { params: { path: { job_id: id } } }));
export const checkOwnership = (body: GeneratorAsk, deck: Proposal) =>
  take(api.POST("/api/v1/generator/check", { body: { ...body, deck: { main: deck.main, extra: deck.extra ?? [], side: deck.side ?? [] } } }));

/** `Optimise further`: more effort, variants of this proposal's archetype. */
export const furtherOf = (ask: GeneratorAsk, deck: Proposal): GeneratorAsk => ({
  ...ask, effort: "advanced", archetype: deck.primary_archetype || ask.archetype || null, count: Math.max(3, ask.count ?? 3),
  diversity: "variants", time_budget: Math.max(60, ask.time_budget ?? 60),
});
/** `Something different`: other strategies, around other cards than this proposal's core. */
export const differentOf = (ask: GeneratorAsk, deck: Proposal): GeneratorAsk => ({
  ...ask, archetype: null, diversity: "max", seed: (ask.seed ?? 1) + 1,
  avoid: (deck.explanation?.cards ?? []).slice(0, 8).map((card) => card.card_id),
});

/** `Main 40 · Extra 15 · Side 0` */
export const sizesText = ({ main, extra = [], side = [] }: Pick<Proposal, "main" | "extra" | "side">): string =>
  `Main ${main.length} · Extra ${extra.length} · Side ${side.length}`;

/** The cards of one area with their copies, in the order of the proposal. */
export function counted(ids: readonly number[]): { id: number; copies: number }[] {
  const out = new Map<number, number>();
  for (const id of ids) out.set(id, (out.get(id) ?? 0) + 1);
  return [...out].map(([id, copies]) => ({ id, copies }));
}

const COMPARED: [string, (deck: Proposal) => string][] = [
  ["Quality (estimate)", (deck) => deck.quality.quality.toFixed(1)],
  ["Synergy", (deck) => deck.quality.synergy.toFixed(1)],
  ["Starter in 5 cards", (deck) => (deck.quality.probabilities?.starter_5 === undefined ? "-" : `${deck.quality.probabilities.starter_5} %`)],
  ["Interaction", (deck) => `${deck.quality.interaction_density} %`],
  ["Main / Extra / Side", (deck) => `${deck.main.length} / ${deck.extra?.length ?? 0} / ${deck.side?.length ?? 0}`],
  ["Main archetype", (deck) => deck.primary_archetype || "-"],
  ["Mechanics", (deck) => (deck.mechanics ?? []).join(", ") || "-"],
];
export const comparedRows = (decks: readonly Proposal[]) => COMPARED.map(([label, value]) => ({ label, values: decks.map(value) }));
