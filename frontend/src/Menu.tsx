import { useEffect, useRef } from "react";

export interface MenuItem {
  key: string;
  label: string;
  /** Section heading. It has no action. */
  heading?: boolean;
  /** A radio or check mark. */
  checked?: boolean;
  disabled?: boolean;
  /** Tooltip. It says why an item is disabled. */
  title?: string;
  /** Shortcut printed at the right. */
  hint?: string;
  run?: () => void;
}

export interface MenuButtonProps {
  label: string;
  title?: string;
  items: MenuItem[];
  open: boolean;
  onToggle(): void;
  onClose(): void;
  disabled?: boolean;
}

/** A button that opens a menu. Arrow keys move, Enter acts, Esc and an outside click close it. */
export function MenuButton({ label, title, items, open, onToggle, onClose, disabled }: MenuButtonProps) {
  const wrap = useRef<HTMLDivElement>(null);
  useEffect(() => {
    if (!open) return;
    const off = (e: PointerEvent) => {
      if (!wrap.current?.contains(e.target as Node)) onClose();
    };
    document.addEventListener("pointerdown", off);
    return () => document.removeEventListener("pointerdown", off);
  }, [open, onClose]);
  const move = (e: React.KeyboardEvent, dir: 1 | -1) => {
    const list = Array.from(wrap.current?.querySelectorAll<HTMLButtonElement>('[role^="menuitem"]:not(:disabled)') ?? []);
    if (list.length === 0) return;
    e.preventDefault();
    const i = list.indexOf(document.activeElement as HTMLButtonElement);
    list[(i + dir + list.length) % list.length].focus();
  };
  return (
    <div className="okasa-menuwrap" ref={wrap}>
      <button type="button" className="okasa-menubtn" onClick={onToggle} aria-haspopup="menu" aria-expanded={open} title={title ?? label} disabled={disabled}>
        {label}
        <span aria-hidden="true" className="okasa-menucaret">
          {" ▾"}
        </span>
      </button>
      {open ? (
        <ul
          className="okasa-menu"
          role="menu"
          aria-label={label}
          onKeyDown={(e) => {
            if (e.key === "ArrowDown") move(e, 1);
            else if (e.key === "ArrowUp") move(e, -1);
            else if (e.key === "Escape") {
              e.stopPropagation();
              onClose();
            }
          }}
        >
          {items.map((it) =>
            it.heading ? (
              <li key={it.key} role="presentation" className="okasa-menu-head">
                {it.label}
              </li>
            ) : (
              <li key={it.key} role="none">
                <button
                  type="button"
                  role={it.checked === undefined ? "menuitem" : "menuitemradio"}
                  aria-checked={it.checked}
                  disabled={it.disabled}
                  title={it.title}
                  onClick={() => {
                    onClose();
                    it.run?.();
                  }}
                >
                  <span className="okasa-menu-mark" aria-hidden="true">
                    {it.checked ? "✓" : ""}
                  </span>
                  <span>{it.label}</span>
                  {it.hint ? <kbd>{it.hint}</kbd> : null}
                </button>
              </li>
            ),
          )}
        </ul>
      ) : null}
    </div>
  );
}
