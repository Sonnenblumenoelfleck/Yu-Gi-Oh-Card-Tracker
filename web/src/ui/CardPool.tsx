import "./CardPool.css";

import { keepPreviousData, useQuery } from "@tanstack/react-query";
import { useEffect } from "react";

import { messageOf } from "../api/errors";
import { type CardPool, type Edition, type EditionChoices, editionChoicesQuery, editionsQuery, poolMeaningQuery, type PoolMeaning } from "../data/cardPool";
import { Button } from "./Button";
import { Combobox } from "./Combobox";
import { CheckBox, DateField, Select } from "./Field";
import { Note } from "./Note";
import { useDay } from "./useReadField";

type Region = "eu" | "na" | "ocg";
const EDITION_MODES = new Set(["upto", "from", "between"]);
const DATE_MODES = new Set(["before_date", "date_range"]);

/**
 * Which cards a deck may use by their release (docs/DeckGenerator.md#historical-card-pool): up to, from or between
 * editions, by date, by era, only or without chosen editions. It says what the pool means and what is wrong with it.
 * The cards keep their current texts, rules and ban lists: it is a card pool, not a historical tournament format.
 */
export function CardPoolFields({ value, onChange }: { value: CardPool; onChange: (pool: CardPool) => void }) {
  const asked = useQuery(editionChoicesQuery);
  const choices: EditionChoices | undefined = asked.data;
  const error = asked.error;
  const region = (value.region ?? "eu") as Region;
  const mode = value.mode ?? "all";
  const needsEditions = EDITION_MODES.has(mode) || mode === "only" || mode === "exclude" || (value.exclude_editions ?? []).length > 0;
  const editions: Edition[] | undefined = useQuery({ ...editionsQuery(region), enabled: !!choices?.present && needsEditions }).data;
  const meaning: PoolMeaning | undefined = useQuery({ ...poolMeaningQuery(value), placeholderData: keepPreviousData }).data;
  const set = (more: Partial<CardPool>) => onChange({ ...value, ...more });
  if (!choices) return error ? <Note kind="bad">{messageOf(error)}</Note> : null;
  const options = (editions ?? []).map((edition) => ({ value: edition.id, label: edition.label, detail: edition.date ?? "date unknown" }));
  const nameOf = (id: string) => editions?.find((edition) => edition.id === id)?.label ?? id;
  return (
    <div className="card-pool">
      <div className="card-pool-grid">
        <Select label="Card pool" value={mode} onChange={({ target }) => set({ mode: target.value })}>
          {choices.modes.map(({ key, label }) => <option key={key} value={key}>{label}</option>)}
        </Select>
        <Select label="Region" value={region} onChange={({ target }) => set({ region: target.value })}>
          {choices.regions.map(({ key, label }) => <option key={key} value={key}>{label}</option>)}
        </Select>
        <Select label="Eligibility" value={value.eligibility ?? "logical"} onChange={({ target }) => set({ eligibility: target.value })}>
          {choices.eligibility.map(({ key, label }) => <option key={key} value={key}>{label}</option>)}
        </Select>
      </div>
      {!choices.present && mode !== "all" && <Note kind="warn">The edition index is not there yet{choices.building ? "; it is being built" : ""}. Historical pools cannot be applied until then.</Note>}
      {EDITION_MODES.has(mode) && (
        <div className="card-pool-grid">
          <Combobox label={mode === "upto" ? "Up to and including" : "From"} options={options} value={value.edition_a ?? null} onChange={(id) => set({ edition_a: id })} placeholder="Choose an edition" />
          {mode === "between" && <Combobox label="Until" options={options} value={value.edition_b ?? null} onChange={(id) => set({ edition_b: id })} placeholder="Choose an edition" />}
        </div>
      )}
      {DATE_MODES.has(mode) && (
        <div className="card-pool-grid">
          {mode === "date_range" && <Day label="From" start={value.date_a ?? undefined} onDay={(day) => set({ date_a: day })} />}
          <Day label={mode === "before_date" ? "On or before" : "Until"} start={(mode === "before_date" ? value.date_a : value.date_b) ?? undefined}
            onDay={(day) => set(mode === "before_date" ? { date_a: day } : { date_b: day })} />
        </div>
      )}
      {mode === "era" && (
        <div className="card-pool-grid">
          <Select label="Era" value={value.era ?? ""} onChange={({ target }) => set({ era: target.value || null })}>
            <option value="">Choose an era</option>
            {choices.eras.map(({ key, label }) => <option key={key} value={key}>{label}</option>)}
          </Select>
          <CheckBox label="Only cards first released in the era" checked={!!value.era_only} onChange={({ target }) => set({ era_only: target.checked })} />
        </div>
      )}
      {(mode === "only" || mode === "exclude") && (
        <EditionList label={mode === "only" ? "Only these editions" : "Without these editions"} ids={(mode === "only" ? value.editions : value.exclude_editions) ?? []}
          options={options} nameOf={nameOf} onChange={(ids) => set(mode === "only" ? { editions: ids } : { exclude_editions: ids })} />
      )}
      {mode !== "all" && mode !== "exclude" && (
        <EditionList label="Leave out these editions" ids={value.exclude_editions ?? []} options={options} nameOf={nameOf} onChange={(ids) => set({ exclude_editions: ids })} />
      )}
      {mode !== "all" && (
        <div className="card-pool-grid">
          <CheckBox label="Allow dates inferred from the North American release (≈)" checked={value.allow_inferred !== false} onChange={({ target }) => set({ allow_inferred: target.checked })} />
          <CheckBox label="Allow cards without a known date" checked={!!value.allow_unknown} onChange={({ target }) => set({ allow_unknown: target.checked })} />
        </div>
      )}
      {meaning && <p className="card-pool-meaning" aria-live="polite">{meaningText(meaning)}</p>}
      {(meaning?.errors ?? []).map((text: string) => <Note key={text} kind="warn">{text}</Note>)}
    </div>
  );
}

/** `Released up to and including LOB (European TCG) · 3,214 cards · …` */
function meaningText({ description, eligible_cards: cards, active }: PoolMeaning): string {
  return [description, typeof cards === "number" ? `${cards.toLocaleString("en-US")} cards` : undefined,
    active ? "Current card texts, rules and ban lists: a card pool, not a historical tournament format." : undefined].filter(Boolean).join(" · ");
}

function Day({ label, start, onDay }: { label: string; start: string | undefined; onDay: (day: string | null) => void }) {
  const day = useDay({ past: true, start, optional: true });
  useEffect(() => {
    if (day.value !== (start ?? null)) onDay(day.value); // only a new day: the pool then has it as its start
  }, [day.value, start, onDay]);
  return <DateField label={label} {...day.props} />;
}

function EditionList({ label, ids, options, nameOf, onChange }: {
  label: string; ids: readonly string[]; options: { value: string; label: string; detail?: string }[]; nameOf: (id: string) => string; onChange: (ids: string[]) => void;
}) {
  return (
    <fieldset className="card-pool-editions">
      <legend>{label}</legend>
      {ids.length > 0 && (
        <ul>
          {ids.map((id) => <li key={id}><span>{nameOf(id)}</span><Button small look="quiet" onClick={() => onChange(ids.filter((one) => one !== id))}>Remove</Button></li>)}
        </ul>
      )}
      <Combobox label="Add an edition" options={options.filter((option) => !ids.includes(option.value))} value={null} onChange={(id) => id && onChange([...ids, id])} placeholder="Search by code, name or year" />
    </fieldset>
  );
}
