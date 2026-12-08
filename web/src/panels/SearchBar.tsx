/* "Find a product…" search (design 3.6). Lives in the top bar, "/" focuses it.
   Typing shows matching SKUs; choosing one opens the search drawer. */

import { useEffect, useMemo, useRef, useState } from "react";
import { Search } from "lucide-react";

interface Props {
  skus: string[];
  onSelectSku: (sku: string) => void;
}

export default function SearchBar({ skus, onSelectSku }: Props) {
  const [query, setQuery] = useState("");
  const [open, setOpen] = useState(false);
  const inputRef = useRef<HTMLInputElement>(null);

  useEffect(() => {
    function onKey(e: KeyboardEvent) {
      const target = e.target as HTMLElement;
      const typing =
        target.tagName === "INPUT" || target.tagName === "TEXTAREA" || target.isContentEditable;
      if (e.key === "/" && !typing) {
        e.preventDefault();
        inputRef.current?.focus();
      }
    }
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, []);

  const matches = useMemo(() => {
    const q = query.trim().toUpperCase();
    if (!q) return [];
    return skus.filter((s) => s.toUpperCase().includes(q)).slice(0, 6);
  }, [query, skus]);

  function choose(sku: string) {
    setOpen(false);
    setQuery("");
    onSelectSku(sku);
  }

  return (
    <div className="topbar-search">
      <Search
        size={20}
        color="var(--ink-muted)"
        style={{ position: "absolute", left: 12, top: 12, pointerEvents: "none" }}
      />
      <input
        ref={inputRef}
        className="search-input"
        type="text"
        placeholder="Find a product, e.g. MILO"
        aria-label="Find a product"
        value={query}
        onChange={(e) => {
          setQuery(e.target.value);
          setOpen(true);
        }}
        onFocus={() => setOpen(true)}
        onBlur={() => window.setTimeout(() => setOpen(false), 150)}
        onKeyDown={(e) => {
          if (e.key === "Enter" && matches.length > 0) choose(matches[0]);
          if (e.key === "Escape") setOpen(false);
        }}
      />
      {open && matches.length > 0 && (
        <div className="search-dropdown">
          {matches.map((sku) => (
            <button type="button" key={sku} onMouseDown={() => choose(sku)}>
              {sku}
            </button>
          ))}
        </div>
      )}
    </div>
  );
}
