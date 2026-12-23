import { queryOptions } from "@tanstack/react-query";

import { api, take } from "../../api/client";
import type { components } from "../../api/schema";
import { ALL_COLLECTIONS, type CountFrom, type Place } from "./data";
import type { Cards } from "./deck";

type Schemas = components["schemas"];
export type Ask = Schemas["AdvisorAsk"];
export type Recommendations = Schemas["Recommendations"];
export type Recommendation = Schemas["Recommendation"];
export type Analysis = Schemas["Analysis"];
export type AdvisorCards = NonNullable<Recommendations["cards"]>;
export type RichText = Schemas["Evidence"]["text"];
export type Choices = Schemas["AdvisorChoices"];
export type Comparison = Schemas["Comparison"];
export type SetAside = Schemas["SetAside"];
export type OpeningHands = Schemas["OpeningHands"];

/** The key the advisor keeps set-aside cards under; the same as the older pages used (`main/Fire`). */
export const setAsideKey = ({ folder, filename }: Place): string => `${folder}/${filename.replace(/\.ydk$/i, "")}`;

/** What the page asks about: the cards as they are now, counted where the deck page counts. */
export interface Question {
  cards: Cards;
  place: Place;
  from: CountFrom;
  banlist: string | undefined;
  mode: string;
  ownership: NonNullable<Ask["ownership"]>;
  maxPrice: number | undefined;
  budget: number | undefined;
  includeUnknown: boolean;
  preferOwned: boolean;
  category: string;
  placement: NonNullable<Ask["placement"]>;
  limit: number;
  weights: Record<string, number>;
  preferCheap: boolean;
  rarity: string;
  editions: string[];
  seedArchetype: string | undefined;
  history: Ask["history"];
}

export function askOf(question: Question): Ask {
  const { cards, place, from, banlist } = question;
  return {
    main: [...cards.main], extra: [...cards.extra], side: [...cards.side], deck: setAsideKey(place),
    collection: from.collection === undefined ? null : from.collection === ALL_COLLECTIONS ? "*" : from.collection,
    storage: from.storage ?? null, banlist: banlist ?? null, mode: question.mode,
    ownership: from.collection === undefined ? "all" : question.ownership,
    max_price: question.maxPrice ?? null, budget: question.budget ?? null, include_unknown_price: question.includeUnknown,
    prefer_owned: question.preferOwned, prefer_cheap: question.preferCheap, category: question.category, placement: question.placement,
    limit: question.limit, weights: question.weights, rarity: question.rarity, editions: question.editions,
    seed_archetype: question.seedArchetype ?? null, history: question.history ?? null,
  };
}

export const choicesQuery = queryOptions({
  queryKey: ["decks", "advisor", "choices"],
  queryFn: ({ signal }) => take(api.GET("/api/v1/advisor/choices", { signal })),
  staleTime: 5 * 60_000,
});
export const statusQuery = queryOptions({
  queryKey: ["decks", "advisor", "status"],
  queryFn: ({ signal }) => take(api.GET("/api/v1/advisor/status", { signal })),
});
export const archetypesQuery = queryOptions({
  queryKey: ["decks", "advisor", "archetypes"],
  queryFn: async ({ signal }) => (await take(api.GET("/api/v1/advisor/archetypes", { signal }))).archetypes,
  staleTime: 10 * 60_000,
});
export const setAsideQuery = (deck: string) =>
  queryOptions({
    queryKey: ["decks", "advisor", "set-aside", deck],
    queryFn: ({ signal }) => take(api.GET("/api/v1/advisor/set-aside", { params: { query: { deck } }, signal })),
  });
export const measureHands = (main: readonly number[], extra: readonly number[], after?: number[]) =>
  take(api.POST("/api/v1/advisor/opening-hands", { body: { main: [...main], extra: [...extra], after: after ? { main: after, extra: [...extra] } : null, hands: 200 } }));
export const compareDecks = (ask: Ask, after: { main: number[] }) => take(api.POST("/api/v1/advisor/compare", { body: { ...ask, after } }));

/** The main deck after a swap: `copies` of `remove` out, as many of `add` in. */
export function swapped(main: readonly number[], remove: number, add: number, copies: number): number[] {
  const out = [...main];
  let taken = 0;
  for (let at = out.length - 1; at >= 0 && taken < copies; at--) {
    if (out[at] === remove) {
      out.splice(at, 1);
      taken++;
    }
  }
  return [...out, ...Array.from({ length: taken }, () => add)];
}

const MEASURES: [string, string][] = [["starter_5", "Starter in 5 cards (%)"], ["interruption_5", "Interruption in 5 cards (%)"], ["synergy", "Synergy"], ["starters", "Starters"], ["interruptions", "Interruptions"]];
/** Before and after, measure by measure. */
export const measuresOf = ({ before, after }: Comparison): { label: string; before: number; after: number }[] =>
  MEASURES.filter(([key]) => key in before && key in after).map(([key, label]) => ({ label, before: before[key]!, after: after[key]! }));

export const recommendationsQuery = (ask: Ask) =>
  queryOptions({
    queryKey: ["decks", "advisor", "recommend", ask],
    queryFn: ({ signal }) => take(api.POST("/api/v1/advisor/recommend", { body: ask, signal })),
    placeholderData: (before) => before,
  });
export const analysisQuery = (ask: Ask) =>
  queryOptions({
    queryKey: ["decks", "advisor", "analysis", ask],
    queryFn: ({ signal }) => take(api.POST("/api/v1/advisor/analysis", { body: ask, signal })),
    placeholderData: (before) => before,
  });

/** `45`, the score out of 100 */
export const scoreText = (score: number): string => String(Math.round(score));

/** `€0.17`, or `price unknown` */
export const priceText = (price: number | null | undefined): string =>
  price === null || price === undefined ? "price unknown" : `€${price.toFixed(2)}`;

const PROBABILITIES: [string, string][] = [
  ["starter_5", "A starter in 5 cards"], ["starter_6", "A starter in 6 cards"], ["two_starters_5", "Two starters in 5 cards"],
  ["interruption_5", "An interruption in 5 cards"],
];
/** The chances of the analysis that are known, in words. */
export const chancesOf = (probabilities: Analysis["probabilities"] = {}): { label: string; value: string }[] =>
  PROBABILITIES.filter(([key]) => typeof probabilities[key] === "number").map(([key, label]) => ({ label, value: `${probabilities[key]} %` }));
