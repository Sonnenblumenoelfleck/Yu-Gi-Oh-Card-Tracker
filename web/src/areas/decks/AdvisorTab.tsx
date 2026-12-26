import { useQuery, useQueryClient } from "@tanstack/react-query";
import { Fragment, useDeferredValue, useState } from "react";

import { api, take } from "../../api/client";
import { messageOf } from "../../api/errors";
import { cardAddress, cardPicture } from "../../data/addresses";
import { useChange } from "../../data/change";
import { ALL_CARDS, type CardPool, limits } from "../../data/cardPool";
import { Button } from "../../ui/Button";
import { CardPoolFields } from "../../ui/CardPool";
import { CheckBox, Select, TextField } from "../../ui/Field";
import { Fold } from "../../ui/Fold";
import { Link } from "../../ui/Link";
import { LoadingRows } from "../../ui/Loading";
import { Note } from "../../ui/Note";
import { NotSavedNote } from "../../ui/NotSavedNote";
import { Empty } from "../../ui/Page";
import { List, Row, Thumb } from "../../ui/Row";
import { say } from "../../ui/say";
import {
  type AdvisorCards, type Analysis, analysisQuery, archetypesQuery, type Ask, askOf, chancesOf, type Choices, choicesQuery, compareDecks, type Comparison,
  measureHands, measuresOf, type OpeningHands, priceText, type Question, type Recommendation, recommendationsQuery, type RichText, scoreText,
  setAsideKey, setAsideQuery, statusQuery, swapped,
} from "./advisor";
import type { CountFrom, Place } from "./data";
import type { Cards, Section } from "./deck";

const PRICES = [undefined, 0.5, 1, 2, 5, 10, 20] as const;
const BUDGETS = [undefined, 5, 10, 25, 50, 100, 250] as const;
const LIMITS = [10, 30, 60, 100] as const;
const PLACEMENTS = [["all", "Main, Extra and Side"], ["main", "Main Deck"], ["extra", "Extra Deck"], ["side", "Side Deck"]] as const;
const RARITIES = ["Common", "Rare", "Super Rare", "Ultra Rare", "Secret Rare", "Ultimate Rare", "Ghost Rare", "Starlight Rare", "Quarter Century Secret Rare", "Collector's Rare"] as const;
const euro = (amount: number | undefined, none: string) => (amount === undefined ? none : `€${amount.toFixed(2)}`);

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
  onReplace: (remove: number, add: number, copies: number) => void;
}

/** Cards that fit this deck, and the deck as a whole (docs/DeckAdvisor.md). Nothing here changes the deck by itself. */
export function AdvisorTab({ cards, place, from, banlist, locked, onAdd, onReplace }: AdvisorTabProps) {
  const { data: choices } = useQuery(choicesQuery);
  const { data: status, refetch: checkStatus } = useQuery(statusQuery);
  const [part, setPart] = useState<"cards" | "deck">("cards");
  const [mode, setMode] = useState<string>();
  const [ownership, setOwnership] = useState<Question["ownership"]>();
  const [maxPrice, setMaxPrice] = useState<number | null>();
  const [budget, setBudget] = useState<number | null>();
  const [includeUnknown, setIncludeUnknown] = useState(false);
  const [preferOwned, setPreferOwned] = useState(false);
  const [preferCheap, setPreferCheap] = useState(false);
  const [category, setCategory] = useState("");
  const [placement, setPlacement] = useState<Question["placement"]>("all");
  const [limit, setLimit] = useState<number>();
  const [weights, setWeights] = useState<Record<string, number>>();
  const [rarity, setRarity] = useState("");
  const [editions, setEditions] = useState("");
  const [seed, setSeed] = useState<string>();
  const [pool, setPool] = useState<CardPool>();
  const keepPool = useChange({
    send: (body: { advisor_history: CardPool }, once) => take(api.PATCH("/api/v1/settings/deck-tools", { body, headers: once })),
    refreshes: [],
  });
  const deferred = useDeferredValue(cards);
  if (!choices) return <LoadingRows label="Loading the advisor" count={4} />;
  if (!choices.enabled) return <Note>The Deck Advisor is switched off in the settings.</Note>;
  const defaults = choices.defaults;
  const isEmpty = deferred.main.length + deferred.extra.length === 0;
  const question: Question = {
    cards: deferred, place, from, banlist, mode: mode ?? defaults.mode, ownership: ownership ?? (defaults.ownership as Question["ownership"]),
    maxPrice: maxPrice === null ? undefined : maxPrice ?? defaults.max_price ?? undefined,
    budget: budget === null ? undefined : budget ?? defaults.budget ?? undefined,
    includeUnknown, preferOwned, preferCheap, category, placement, limit: limit ?? defaults.limit,
    weights: weights ?? defaults.weights, rarity, editions: editions.split(";").map((name) => name.trim()).filter(Boolean),
    seedArchetype: isEmpty ? seed : undefined, history: pool ?? defaults.history ?? null,
  };
  const shownPool: CardPool = { ...ALL_CARDS, ...(pool ?? defaults.history) };
  const ask = askOf(question);
  return (
    <div className="decks-advisor">
      {status && !status.present && (
        <Note kind="warn" action={<Button small busy={status.building} onClick={() => void take(api.POST("/api/v1/advisor/index", {})).then(() => checkStatus())}>Build it</Button>}>
          {status.building ? "The card relationship index is being built. This takes a few minutes." : "The card relationship index is not there yet."}
        </Note>
      )}
      {isEmpty && <StartFrom seed={seed} onSeed={setSeed} />}
      {(!isEmpty || seed) && (
        <>
          <div className="decks-advisor-parts" role="group" aria-label="Show">
            <Button small look={part === "cards" ? "main" : undefined} aria-pressed={part === "cards"} onClick={() => setPart("cards")}>Cards that fit</Button>
            <Button small look={part === "deck" ? "main" : undefined} aria-pressed={part === "deck"} disabled={isEmpty} onClick={() => setPart("deck")}>The deck as a whole</Button>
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
              <Select label="Highest price per card" value={String(question.maxPrice ?? "")} onChange={({ target }) => setMaxPrice(target.value ? Number(target.value) : null)}>
                {PRICES.map((price) => <option key={String(price)} value={price ?? ""}>{euro(price, "Any price")}</option>)}
              </Select>
              <Select label="Budget for the missing copies" value={String(question.budget ?? "")} onChange={({ target }) => setBudget(target.value ? Number(target.value) : null)}>
                {BUDGETS.map((amount) => <option key={String(amount)} value={amount ?? ""}>{euro(amount, "No budget")}</option>)}
              </Select>
              <Select label="Kind" value={category} onChange={({ target }) => setCategory(target.value)}>
                <option value="">All kinds</option>
                {choices.categories.map(({ key, label }) => <option key={key} value={key}>{label}</option>)}
              </Select>
              <Select label="For" value={placement} onChange={({ target }) => setPlacement(target.value as Question["placement"])}>
                {PLACEMENTS.map(([value, label]) => <option key={value} value={value}>{label}</option>)}
              </Select>
              <Select label="Rarity" value={rarity} onChange={({ target }) => setRarity(target.value)}>
                <option value="">Any rarity</option>
                {RARITIES.map((one) => <option key={one} value={one}>{one}</option>)}
              </Select>
              <TextField label="Only from these sets" hint="Set names, separated by ;" value={editions} onChange={({ target }) => setEditions(target.value)} />
              <Select label="How many" value={String(question.limit)} onChange={({ target }) => setLimit(Number(target.value))}>
                {[...new Set([...LIMITS, question.limit])].toSorted((a, b) => a - b).map((count) => <option key={count} value={count}>{count}</option>)}
              </Select>
              <CheckBox label="Also cards without a known price" checked={includeUnknown} disabled={question.maxPrice === undefined && question.budget === undefined} onChange={({ target }) => setIncludeUnknown(target.checked)} />
              <CheckBox label="Owned cards first" checked={preferOwned} disabled={from.collection === undefined} onChange={({ target }) => setPreferOwned(target.checked)} />
              <CheckBox label="Cheaper cards first" checked={preferCheap} onChange={({ target }) => setPreferCheap(target.checked)} />
            </div>
          </Fold>
          <Fold title={limits(shownPool) ? "Card pool (limited)" : "Card pool"}>
            <CardPoolFields value={shownPool} onChange={(next) => {
              setPool(next);
              keepPool.run({ advisor_history: next }); // the default for the next visit, as the older pages kept it
            }} />
            <NotSavedNote change={keepPool} />
          </Fold>
          <Weights choices={choices} weights={question.weights} onChange={setWeights} />
          {part === "cards" || isEmpty
            ? <Suggestions question={question} ask={ask} locked={locked} onAdd={onAdd} />
            : <Whole ask={ask} main={deferred.main} locked={locked} onReplace={onReplace} />}
        </>
      )}
    </div>
  );
}

/** An empty deck: suggestions start from an archetype. */
function StartFrom({ seed, onSeed }: { seed: string | undefined; onSeed: (seed: string | undefined) => void }) {
  const { data: archetypes, error } = useQuery(archetypesQuery);
  if (error) return <Note kind="bad">{messageOf(error)}</Note>;
  return (
    <section aria-label="Start from an archetype" className="decks-advisor-start">
      <p>The deck is still empty. Choose an archetype, and the advisor suggests cards to start with.</p>
      <Select label="Archetype" value={seed ?? ""} disabled={!archetypes} onChange={({ target }) => onSeed(target.value || undefined)}>
        <option value="">{archetypes ? "Choose an archetype" : "Loading…"}</option>
        {(archetypes ?? []).map((name) => <option key={name} value={name}>{name}</option>)}
      </Select>
    </section>
  );
}

/** Each criterion between 0 (left out) and 2 (counts twice). */
function Weights({ choices, weights, onChange }: { choices: Choices; weights: Record<string, number>; onChange: (weights: Record<string, number>) => void }) {
  const changed = Object.values(weights).some((value) => value !== 1);
  return (
    <Fold title={changed ? "Weight of each criterion (changed)" : "Weight of each criterion"}>
      <div className="decks-advisor-weights">
        {choices.criteria.map(({ key, label }) => {
          const value = weights[key] ?? 1;
          return (
            <label key={key} className="decks-advisor-weight">
              <span>{label}</span>
              <input type="range" min={0} max={2} step={0.1} value={value} aria-valuetext={`${value.toFixed(1)} times`}
                onChange={({ target }) => onChange({ ...weights, [key]: Number(target.value) })} />
              <output>{value.toFixed(1)}×</output>
            </label>
          );
        })}
        {changed && <Button small look="quiet" onClick={() => onChange({})}>All back to 1×</Button>}
      </div>
    </Fold>
  );
}

function Suggestions({ question, ask, locked, onAdd }: { question: Question; ask: Ask; locked: boolean; onAdd: (passcode: number, section: Section) => void }) {
  const client = useQueryClient();
  const { data, error, isFetching, refetch } = useQuery(recommendationsQuery(ask));
  const [open, setOpen] = useState<number>();
  const deck = setAsideKey(question.place);
  const setAside = useChange({
    send: (body: { deck: string; cards: number[] }, once) => take(api.PUT("/api/v1/advisor/set-aside", { body, headers: once })),
    refreshes: [],
    onSaved: () => void client.invalidateQueries({ queryKey: ["decks", "advisor"] }),
  });
  if (!data) return error ? <Note kind="bad" action={<Button small onClick={() => void refetch()}>Try again</Button>}>{messageOf(error)}</Note> : <LoadingRows label="Looking for cards that fit" count={6} />;
  if (!data.ok) return <Note kind="warn">{data.error === "index_missing" ? "The card relationship index is not there yet." : `No advice: ${data.error ?? "unknown"}`}</Note>;
  const { recommendations = [], cards = {}, context, cost, hidden } = data;
  const leftOut = Object.entries(hidden ?? {}).filter(([, count]) => count > 0);
  return (
    <section aria-label="Cards that fit" aria-busy={isFetching}>
      {context.history && <Note>Card pool: {context.history}</Note>}
      {(context.history_errors ?? []).map((text) => <Note key={text} kind="warn">{text}</Note>)}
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
                    <Button small look="quiet" busy={setAside.busy} onClick={() => setAside.run({ deck, cards: [...(context.excluded ?? []), one.card_id] })}>Not for this deck</Button>
                  </>
                )}
              />
              {open === one.card_id && <Reasons one={one} cards={cards} />}
            </Fragment>
          ))}
        </List>
      )}
      <NotSavedNote change={setAside} />
      {(context.excluded ?? []).length > 0 && <SetAsideList deck={deck} onChange={(next) => setAside.run({ deck, cards: next })} busy={setAside.busy} />}
      {cost && cost.known_cards > 0 && <p className="decks-advisor-small">To buy the missing copies of these cards: about €{cost.known_total.toFixed(2)}{cost.unknown_cards ? `, ${cost.unknown_cards} without a known price` : ""}.</p>}
    </section>
  );
}

function SetAsideList({ deck, onChange, busy }: { deck: string; onChange: (cards: number[]) => void; busy: boolean }) {
  const { data } = useQuery(setAsideQuery(deck));
  const ids = data?.cards ?? [];
  if (ids.length === 0) return null;
  return (
    <Fold title={`${ids.length} ${ids.length === 1 ? "card is" : "cards are"} set aside for this deck`}>
      <List label="Set aside for this deck">
        {ids.map((id) => (
          <Row key={id} title={data?.named?.[String(id)]?.name ?? `Card ${id}`} to={cardAddress(id)}
            actions={<Button small look="quiet" busy={busy} onClick={() => onChange(ids.filter((other) => other !== id))}>Suggest again</Button>} />
        ))}
      </List>
      <Button small look="quiet" busy={busy} onClick={() => onChange([])}>Suggest them all again</Button>
    </Fold>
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
  const text = cards[String(one.card_id)]?.text;
  return (
    <li className="decks-advisor-reasons">
      <ul aria-label="Why">{one.evidence.map((why, at) => <li key={at}><Words text={why.text} cards={cards} /> <small>({why.criterion}, {why.confidence})</small></li>)}</ul>
      {one.warnings.length > 0 && <ul aria-label="But" className="decks-advisor-warnings">{one.warnings.map((warning, at) => <li key={at}><Words text={warning.text} cards={cards} /></li>)}</ul>}
      {text && <p className="decks-advisor-text" aria-label="Card text">{text}</p>}
    </li>
  );
}

function Whole({ ask, main, locked, onReplace }: { ask: Ask; main: readonly number[]; locked: boolean; onReplace: (remove: number, add: number, copies: number) => void }) {
  const { data, error, isFetching, refetch } = useQuery(analysisQuery(ask));
  if (!data) return error ? <Note kind="bad" action={<Button small onClick={() => void refetch()}>Try again</Button>}>{messageOf(error)}</Note> : <LoadingRows label="Looking at the deck" count={5} />;
  if (!data.ok) return <Note kind="warn">{data.error === "index_missing" ? "The card relationship index is not there yet." : `No analysis: ${data.error ?? "unknown"}`}</Note>;
  return <WholeDeck analysis={data} busy={isFetching} ask={ask} main={main} locked={locked} onReplace={onReplace} />;
}

function WholeDeck({ analysis, busy, ask, main, locked, onReplace }: { analysis: Analysis; busy: boolean; ask: Ask; main: readonly number[]; locked: boolean; onReplace: (remove: number, add: number, copies: number) => void }) {
  const { cards = {}, notes = [], roles = {}, probabilities, problems = [], swaps = [], archetypes = [] } = analysis;
  const chances = chancesOf(probabilities);
  const [compared, setCompared] = useState<{ key: string; result?: Comparison; error?: string }>();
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
      <MeasuredHands ask={ask} main={main} swaps={swaps} cards={cards} />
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
          <ul className="decks-advisor-swaps">
            {swaps.map((swap) => {
              const key = `${swap.remove}-${swap.add}`;
              const shown = compared?.key === key ? compared : undefined;
              return (
                <li key={key}>
                  <Words text={swap.text} cards={cards} />
                  <span className="decks-advisor-line">
                    <Button small onClick={() => {
                      setCompared({ key });
                      compareDecks(ask, { main: swapped(main, swap.remove, swap.add, swap.copies) })
                        .then((result) => setCompared({ key, result }), (error: unknown) => setCompared({ key, error: messageOf(error) }));
                    }}>Compare</Button>
                    <Button small look="main" disabled={locked} onClick={() => onReplace(swap.remove, swap.add, swap.copies)}>Replace {swap.copies}×</Button>
                  </span>
                  {shown?.error && <Note kind="bad">{shown.error}</Note>}
                  {shown?.result && (
                    <table className="decks-advisor-compare" aria-label="Before and after">
                      <thead><tr><th scope="col">Measure</th><th scope="col">Now</th><th scope="col">After</th></tr></thead>
                      <tbody>{measuresOf(shown.result).map(({ label, before, after }) => <tr key={label}><th scope="row">{label}</th><td>{before}</td><td>{after}</td></tr>)}</tbody>
                    </table>
                  )}
                </li>
              );
            })}
          </ul>
        </>
      )}
    </section>
  );
}

const HAND_MEASURES: { key: "any_legal_play" | "starter_legal_play" | "no_legal_play" | "avg_legal_cards"; label: string; unit: string }[] = [
  { key: "any_legal_play", label: "Hands with a legal play", unit: "%" },
  { key: "starter_legal_play", label: "Hands where a starter can be used", unit: "%" },
  { key: "no_legal_play", label: "Hands with nothing but a Set", unit: "%" },
  { key: "avg_legal_cards", label: "Playable cards on average", unit: "" },
];

/** Opening hands dealt and checked by the rules engine (needs the duel engine), optionally against one swap on the same seeds. */
function MeasuredHands({ ask, main, swaps, cards }: { ask: Ask; main: readonly number[]; swaps: Analysis["swaps"]; cards: AdvisorCards }) {
  const [against, setAgainst] = useState("");
  const [measured, setMeasured] = useState<{ result?: OpeningHands; error?: string; busy?: boolean }>();
  const options = (swaps ?? []).map((swap) => ({ key: `${swap.remove}-${swap.add}-${swap.copies}`, swap,
    label: `${swap.copies}× ${cards[String(swap.remove)]?.name ?? swap.remove} → ${cards[String(swap.add)]?.name ?? swap.add}` }));
  const measure = () => {
    const chosen = options.find(({ key }) => key === against)?.swap;
    setMeasured({ busy: true });
    measureHands(main, ask.extra ?? [], chosen ? swapped(main, chosen.remove, chosen.add, chosen.copies) : undefined)
      .then((result) => setMeasured({ result }), (error: unknown) => setMeasured({ error: messageOf(error) }));
  };
  const result = measured?.result;
  return (
    <div className="decks-advisor-measure">
      <h2>Measured with the rules engine</h2>
      <div className="decks-advisor-line">
        {options.length > 0 && (
          <Select label="Against" value={against} onChange={({ target }) => setAgainst(target.value)}>
            <option value="">Only this deck</option>
            {options.map(({ key, label }) => <option key={key} value={key}>{label}</option>)}
          </Select>
        )}
        <Button busy={measured?.busy} onClick={measure}>Measure 200 opening hands</Button>
      </div>
      {measured?.error && <Note kind="bad">{measured.error}</Note>}
      {result && !result.ok && <Note kind="warn">{result.error}</Note>}
      {result?.ok && result.before && (
        <>
          <table className="decks-advisor-compare" aria-label="Measured opening hands">
            <thead><tr><th scope="col">Measure</th><th scope="col">Now</th>{result.after && <th scope="col">After</th>}</tr></thead>
            <tbody>
              {HAND_MEASURES.map(({ key, label, unit }) => (
                <tr key={key}><th scope="row">{label}</th><td>{result.before?.[key] ?? "-"}{unit}</td>{result.after && <td>{result.after[key] ?? "-"}{unit}</td>}</tr>
              ))}
            </tbody>
          </table>
          <p className="decks-advisor-small">Dealt and checked by the rules engine on {result.hands} identical seeds, going first. A starter is what the advisor reads as one.</p>
        </>
      )}
    </div>
  );
}
