import { useQuery, useQueryClient } from "@tanstack/react-query";
import { Fragment, useDeferredValue, useState } from "react";

import { api, take } from "../../api/client";
import { messageOf } from "../../api/errors";
import { cardAddress, cardPicture } from "../../data/addresses";
import { useChange } from "../../data/change";
import { Button } from "../../ui/Button";
import { CheckBox, Select } from "../../ui/Field";
import { Fold } from "../../ui/Fold";
import { Link } from "../../ui/Link";
import { LoadingRows } from "../../ui/Loading";
import { Note } from "../../ui/Note";
import { NotSavedNote } from "../../ui/NotSavedNote";
import { Empty } from "../../ui/Page";
import { List, Row, Thumb } from "../../ui/Row";
import { say } from "../../ui/say";
import {
  type AdvisorCards, type Analysis, analysisQuery, askOf, chancesOf, choicesQuery, priceText, type Question,
  type Recommendation, recommendationsQuery, type RichText, scoreText, setAsideKey, statusQuery,
} from "./advisor";
import type { CountFrom, Place } from "./data";
import type { Cards, Section } from "./deck";

const PRICES = [undefined, 0.5, 1, 2, 5, 10, 20] as const;
const LIMITS = [10, 30, 60, 100] as const;
const PLACEMENTS = [["all", "Main, Extra and Side"], ["main", "Main Deck"], ["extra", "Extra Deck"], ["side", "Side Deck"]] as const;

/** A text of the advisor with the cards it names as links. */
export function Words({ text, cards = {} }: { text: RichText; cards?: AdvisorCards | undefined }) {
  return (
    <>
      {text.map((part, at) => typeof part === "string"
        ? <Fragment key={at}>{part}</Fragment>
        : <Link key={at} to={cardAddress(part.card)}>{cards[String(part.card)]?.name ?? `Card ${part.card}`}</Link>)}
    </>
  );
}

interface AdvisorTabProps {
  cards: Cards;
  place: Place;
  from: CountFrom;
  banlist: string | undefined;
  locked: boolean;
  onAdd: (passcode: number, section: Section) => void;
}

/** Cards that fit this deck, and the deck as a whole (docs/DeckAdvisor.md). Nothing here changes the deck by itself. */
export function AdvisorTab({ cards, place, from, banlist, locked, onAdd }: AdvisorTabProps) {
  const { data: choices } = useQuery(choicesQuery);
  const { data: status, refetch: checkStatus } = useQuery(statusQuery);
  const [part, setPart] = useState<"cards" | "deck">("cards");
  const [mode, setMode] = useState<string>();
  const [ownership, setOwnership] = useState<Question["ownership"]>();
  const [maxPrice, setMaxPrice] = useState<number>();
  const [includeUnknown, setIncludeUnknown] = useState(false);
  const [preferOwned, setPreferOwned] = useState(false);
  const [category, setCategory] = useState("");
  const [placement, setPlacement] = useState<Question["placement"]>("all");
  const [limit, setLimit] = useState<number>();
  const deferred = useDeferredValue(cards);
  if (deferred.main.length + deferred.extra.length === 0) return <Empty icon="cards" title="Nothing to advise on yet">Put a few cards into the deck first.</Empty>;
  if (!choices) return <LoadingRows label="Loading the advisor" count={4} />;
  if (!choices.enabled) return <Note>The Deck Advisor is switched off in the settings.</Note>;
  const defaults = choices.defaults;
  const question: Question = {
    cards: deferred, place, from, banlist, mode: mode ?? defaults.mode, ownership: ownership ?? (defaults.ownership as Question["ownership"]),
    maxPrice: maxPrice ?? defaults.max_price ?? undefined, budget: defaults.budget ?? undefined, includeUnknown, preferOwned,
    category, placement, limit: limit ?? defaults.limit,
  };
  const ask = askOf(question);
  return (
    <div className="decks-advisor">
      {status && !status.present && (
        <Note kind="warn" action={<Button small busy={status.building} onClick={() => void take(api.POST("/api/v1/advisor/index", {})).then(() => checkStatus())}>Build it</Button>}>
          {status.building ? "The card relationship index is being built. This takes a few minutes." : "The card relationship index is not there yet."}
        </Note>
      )}
      <div className="decks-advisor-parts" role="group" aria-label="Show">
        <Button small look={part === "cards" ? "main" : undefined} aria-pressed={part === "cards"} onClick={() => setPart("cards")}>Cards that fit</Button>
        <Button small look={part === "deck" ? "main" : undefined} aria-pressed={part === "deck"} onClick={() => setPart("deck")}>The deck as a whole</Button>
      </div>
      <Fold title="Choices">
        <div className="decks-advisor-choices">
          <Select label="What counts most" value={question.mode} onChange={({ target }) => setMode(target.value)}>
            {choices.modes.map(({ key, label }) => <option key={key} value={key}>{label}</option>)}
          </Select>
          <Select label="Cards" value={question.ownership} disabled={from.collection === undefined}
            hint={from.collection === undefined ? "Choose where owned copies are counted on the Deck tab" : undefined}
            onChange={({ target }) => setOwnership(target.value as Question["ownership"])}>
            {choices.ownership.map(({ key, label }) => <option key={key} value={key}>{label}</option>)}
          </Select>
          <Select label="Highest price" value={String(question.maxPrice ?? "")} onChange={({ target }) => setMaxPrice(target.value ? Number(target.value) : undefined)}>
            {PRICES.map((price) => <option key={String(price)} value={price ?? ""}>{price === undefined ? "Any price" : `€${price.toFixed(2)}`}</option>)}
          </Select>
          <Select label="Kind" value={category} onChange={({ target }) => setCategory(target.value)}>
            <option value="">All kinds</option>
            {choices.categories.map(({ key, label }) => <option key={key} value={key}>{label}</option>)}
          </Select>
          <Select label="For" value={placement} onChange={({ target }) => setPlacement(target.value as Question["placement"])}>
            {PLACEMENTS.map(([value, label]) => <option key={value} value={value}>{label}</option>)}
          </Select>
          <Select label="How many" value={String(question.limit)} onChange={({ target }) => setLimit(Number(target.value))}>
            {[...new Set([...LIMITS, question.limit])].toSorted((a, b) => a - b).map((count) => <option key={count} value={count}>{count}</option>)}
          </Select>
          <CheckBox label="Also cards without a known price" checked={includeUnknown} disabled={question.maxPrice === undefined} onChange={({ target }) => setIncludeUnknown(target.checked)} />
          <CheckBox label="Owned cards first" checked={preferOwned} disabled={from.collection === undefined} onChange={({ target }) => setPreferOwned(target.checked)} />
        </div>
      </Fold>
      {part === "cards" ? <Suggestions question={question} ask={ask} locked={locked} onAdd={onAdd} /> : <Whole ask={ask} />}
    </div>
  );
}

function Suggestions({ question, ask, locked, onAdd }: { question: Question; ask: ReturnType<typeof askOf>; locked: boolean; onAdd: (passcode: number, section: Section) => void }) {
  const client = useQueryClient();
  const { data, error, isFetching, refetch } = useQuery(recommendationsQuery(ask));
  const [open, setOpen] = useState<number>();
  const deck = setAsideKey(question.place);
  const setAside = useChange({
    send: (body: { deck: string; cards: number[] }, once) => take(api.PUT("/api/v1/advisor/set-aside", { body, headers: once })),
    refreshes: [],
    onSaved: () => void client.invalidateQueries({ queryKey: ["decks", "advisor", "recommend"] }),
  });
  if (!data) return error ? <Note kind="bad" action={<Button small onClick={() => void refetch()}>Try again</Button>}>{messageOf(error)}</Note> : <LoadingRows label="Looking for cards that fit" count={6} />;
  if (!data.ok) return <Note kind="warn">{data.error === "index_missing" ? "The card relationship index is not there yet." : `No advice: ${data.error ?? "unknown"}`}</Note>;
  const { recommendations = [], cards = {}, context, cost, hidden } = data;
  const leftOut = Object.entries(hidden ?? {}).filter(([, count]) => count > 0);
  return (
    <section aria-label="Cards that fit" aria-busy={isFetching}>
      {context.history && <Note>Card pool: {context.history}</Note>}
      {context.history_errors.map((text) => <Note key={text} kind="warn">{text}</Note>)}
      {recommendations.length === 0 ? (
        <Empty icon="cards" title="No card fits these choices">{leftOut.length > 0 ? `Left out: ${leftOut.map(([why, count]) => `${count} by ${why.replace("_", " ")}`).join(", ")}.` : "Try other choices."}</Empty>
      ) : (
        <List label="Cards that fit">
          {recommendations.map((one) => (
            <Fragment key={one.card_id}>
              <Row
                before={<Thumb picture={cardPicture(cards[String(one.card_id)]?.image_id ?? one.card_id)} />}
                title={cards[String(one.card_id)]?.name ?? `Card ${one.card_id}`}
                detail={detailOf(one, context.owned_known)}
                figure={<span className="decks-advisor-score" title="Score out of 100">{scoreText(one.score)}</span>}
                onOpen={() => setOpen(open === one.card_id ? undefined : one.card_id)}
                expanded={open === one.card_id}
                actions={(
                  <>
                    <Button small disabled={locked || one.max_copies === 0} onClick={() => {
                      onAdd(one.card_id, one.placement === "extra" ? "extra" : one.placement === "side" ? "side" : "main");
                      say(`${cards[String(one.card_id)]?.name ?? "Card"} added`);
                    }}>Add</Button>
                    <Button small look="quiet" busy={setAside.busy} onClick={() => setAside.run({ deck, cards: [...context.excluded, one.card_id] })}>Not for this deck</Button>
                  </>
                )}
              />
              {open === one.card_id && <Reasons one={one} cards={cards} />}
            </Fragment>
          ))}
        </List>
      )}
      <NotSavedNote change={setAside} />
      {context.excluded.length > 0 && (
        <p className="decks-advisor-small">
          {context.excluded.length} {context.excluded.length === 1 ? "card is" : "cards are"} set aside for this deck.{" "}
          <Button small look="quiet" onClick={() => setAside.run({ deck, cards: [] })}>Show them again</Button>
        </p>
      )}
      {cost && cost.known_cards > 0 && <p className="decks-advisor-small">To buy the missing copies of these cards: about €{cost.known_total.toFixed(2)}{cost.unknown_cards ? `, ${cost.unknown_cards} without a known price` : ""}.</p>}
    </section>
  );
}

function detailOf(one: Recommendation, ownedKnown: boolean): string {
  return [
    one.category.replace("_", " "),
    `${one.suggested_copies}${one.max_copies > one.suggested_copies ? ` to ${one.max_copies}` : ""} ${one.suggested_copies === 1 && one.max_copies <= 1 ? "copy" : "copies"}`,
    ownedKnown ? (one.owned ? `${one.owned} owned` : "not owned") : undefined,
    priceText(one.price),
    one.banlist || undefined,
  ].filter(Boolean).join(" · ");
}

function Reasons({ one, cards }: { one: Recommendation; cards: AdvisorCards }) {
  return (
    <li className="decks-advisor-reasons">
      <ul aria-label="Why">{one.evidence.map((why, at) => <li key={at}><Words text={why.text} cards={cards} /></li>)}</ul>
      {one.warnings.length > 0 && <ul aria-label="But" className="decks-advisor-warnings">{one.warnings.map((warning, at) => <li key={at}><Words text={warning.text} cards={cards} /></li>)}</ul>}
    </li>
  );
}

function Whole({ ask }: { ask: ReturnType<typeof askOf> }) {
  const { data, error, isFetching, refetch } = useQuery(analysisQuery(ask));
  if (!data) return error ? <Note kind="bad" action={<Button small onClick={() => void refetch()}>Try again</Button>}>{messageOf(error)}</Note> : <LoadingRows label="Looking at the deck" count={5} />;
  if (!data.ok) return <Note kind="warn">{data.error === "index_missing" ? "The card relationship index is not there yet." : `No analysis: ${data.error ?? "unknown"}`}</Note>;
  return <WholeDeck analysis={data} busy={isFetching} />;
}

function WholeDeck({ analysis, busy }: { analysis: Analysis; busy: boolean }) {
  const { cards = {}, notes = [], roles = {}, probabilities, problems = [], swaps = [], archetypes = [] } = analysis;
  const chances = chancesOf(probabilities);
  return (
    <section aria-label="The deck as a whole" aria-busy={busy} className="decks-advisor-whole">
      {notes.map((note, at) => <Note key={at} kind={note.level === "error" ? "bad" : note.level === "warning" ? "warn" : "plain"}><Words text={note.text} cards={cards} /></Note>)}
      {archetypes.length > 0 && <p>Archetypes: {archetypes.map(({ name, cards: count }) => `${name} (${count})`).join(", ")}</p>}
      {chances.length > 0 && (
        <>
          <h2>Opening hand</h2>
          <dl className="decks-advisor-facts">{chances.map(({ label, value }) => <Fragment key={label}><dt>{label}</dt><dd>{value}</dd></Fragment>)}</dl>
          <p className="decks-advisor-small">Exact chances for the advisor's reading of the cards' roles, not a measured game.</p>
        </>
      )}
      <h2>Roles</h2>
      <dl className="decks-advisor-facts">
        {Object.entries(roles).map(([key, role]) => (
          <Fragment key={key}><dt>{role.label}</dt><dd>{role.copies} {role.copies === 1 ? "copy" : "copies"}: {role.cards.map((id) => cards[String(id)]?.name ?? `Card ${id}`).join(", ") || "none"}</dd></Fragment>
        ))}
      </dl>
      {problems.length > 0 && (
        <>
          <h2>Problems</h2>
          <ul>{problems.map((problem, at) => <li key={at}><Words text={problem.text} cards={cards} /></li>)}</ul>
        </>
      )}
      {swaps.length > 0 && (
        <>
          <h2>Possible swaps</h2>
          <ul>{swaps.map((swap) => <li key={`${swap.remove}-${swap.add}`}><Words text={swap.text} cards={cards} /></li>)}</ul>
        </>
      )}
    </section>
  );
}
