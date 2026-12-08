import { forwardRef, useEffect, useId, useMemo, useState } from "react";
import { searchPayload, type Hit } from "./search";
import type { ViewPayload } from "./payload";

export interface SearchBoxProps {
  payload: ViewPayload;
  onPick(hit: Hit): void;
  disabled?: boolean;
  title?: string;
}

/** Search field with a result list. Arrow keys move, Enter picks, Esc closes. */
export const SearchBox = forwardRef<HTMLInputElement, SearchBoxProps>(function SearchBox({ payload, onPick, disabled, title }, ref) {
  const [query, setQuery] = useState("");
  const [open, setOpen] = useState(false);
  const [active, setActive] = useState(0);
  const listId = useId();
  const hits = useMemo(() => searchPayload(payload, query), [payload, query]);
  useEffect(() => setActive(0), [query]);
  const pick = (h: Hit | undefined) => {
    if (!h) return;
    onPick(h);
    setOpen(false);
  };
  return (
    <div className="okasa-search">
      <input
        ref={ref}
        type="search"
        role="combobox"
        aria-expanded={open && query.trim() !== ""}
        aria-controls={listId}
        aria-autocomplete="list"
        aria-activedescendant={open && hits[active] ? `${listId}-${active}` : undefined}
        aria-label="Search nodes, groups and dimensions"
        placeholder="Search  /"
        value={query}
        spellCheck={false}
        disabled={disabled}
        title={title}
        autoComplete="off"
        onChange={(e) => {
          setQuery(e.target.value);
          setOpen(true);
        }}
        onFocus={() => setOpen(true)}
        onBlur={() => setTimeout(() => setOpen(false), 120)}
        onKeyDown={(e) => {
          if (e.key === "ArrowDown") {
            e.preventDefault();
            setOpen(true);
            setActive((a) => Math.min(a + 1, Math.max(hits.length - 1, 0)));
          } else if (e.key === "ArrowUp") {
            e.preventDefault();
            setActive((a) => Math.max(a - 1, 0));
          } else if (e.key === "Enter") {
            e.preventDefault();
            pick(hits[active]);
          } else if (e.key === "Escape") {
            e.stopPropagation();
            if (open && query) setOpen(false);
            else if (query) setQuery("");
            else (e.target as HTMLInputElement).blur();
          }
        }}
      />
      {open && query.trim() !== "" ? (
        hits.length > 0 ? (
          <ul id={listId} role="listbox" className="okasa-search-list" aria-label="Search results">
            {hits.map((h, i) => (
              <li
                key={`${h.type}:${h.id}`}
                id={`${listId}-${i}`}
                role="option"
                aria-selected={i === active}
                className={i === active ? "is-active" : undefined}
                onMouseDown={(e) => {
                  e.preventDefault();
                  pick(h);
                }}
                onMouseEnter={() => setActive(i)}
              >
                <span className="okasa-hit-type">{h.type === "dim" ? "dim" : h.type}</span>
                <span className="okasa-hit-label">{h.label}</span>
                {h.detail ? <span className="okasa-hit-detail">{h.detail}</span> : null}
              </li>
            ))}
          </ul>
        ) : (
          <div id={listId} className="okasa-search-list okasa-search-empty" role="status">
            {`No result for "${query}"`}
          </div>
        )
      ) : null}
    </div>
  );
});
