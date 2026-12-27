import { useEffect, useRef } from "react";

export default function FilterDropdown({
  idPrefix,
  prefix,
  value,
  options,
  isOpen,
  onToggle,
  onClose,
  onSelect,
  wide = false,
}) {
  const containerRef = useRef(null);
  const triggerRef = useRef(null);
  const optionRefs = useRef([]);

  useEffect(() => {
    if (!isOpen) return;
    const selectedIndex = Math.max(0, options.indexOf(value));
    optionRefs.current[selectedIndex]?.focus();
  }, [isOpen, options, value]);

  function handleTriggerKeyDown(event) {
    if (event.key === "ArrowDown" || event.key === "ArrowUp") {
      event.preventDefault();
      if (!isOpen) onToggle();
    } else if (event.key === "Escape" && isOpen) {
      event.preventDefault();
      onClose();
    }
  }

  function handleMenuKeyDown(event) {
    const focusedIndex = optionRefs.current.indexOf(document.activeElement);
    if (event.key === "Escape") {
      event.preventDefault();
      onClose();
      triggerRef.current?.focus();
    } else if (event.key === "ArrowDown") {
      event.preventDefault();
      const next = (focusedIndex + 1 + options.length) % options.length;
      optionRefs.current[next]?.focus();
    } else if (event.key === "ArrowUp") {
      event.preventDefault();
      const prev = (focusedIndex - 1 + options.length) % options.length;
      optionRefs.current[prev]?.focus();
    } else if (event.key === "Home") {
      event.preventDefault();
      optionRefs.current[0]?.focus();
    } else if (event.key === "End") {
      event.preventDefault();
      optionRefs.current[options.length - 1]?.focus();
    } else if (event.key === "Tab") {
      onClose();
    }
  }

  function handleSelectOption(optionValue) {
    onSelect(optionValue);
    onClose();
    triggerRef.current?.focus();
  }

  return (
    <div
      ref={containerRef}
      className={`relative inline-flex filter-dropdown items-center text-xs${wide ? " filter-dropdown-wide" : ""}`}
      id={`dropdown${idPrefix}Container`}
    >
      <button
        ref={triggerRef}
        aria-expanded={isOpen ? "true" : "false"}
        aria-haspopup="listbox"
        aria-label={`${prefix}: ${value}`}
        aria-controls={`menu${idPrefix}`}
        className="bg-white border border-slate-200 text-slate-700 font-normal py-1.5 pl-3 pr-2.5 rounded-md hover:bg-slate-50 focus:outline-none focus:ring-1 focus:ring-blue-500 cursor-pointer flex items-center justify-between gap-3 shadow-sm transition-colors"
        id={`btnDropdown${idPrefix}`}
        type="button"
        onClick={(event) => {
          event.stopPropagation();
          onToggle();
        }}
        onKeyDown={handleTriggerKeyDown}
      >
        <span id={`label${idPrefix}`}>
          {prefix}: {value}
        </span>
        <svg
          className={`w-3.5 h-3.5 text-slate-400 transform transition-transform duration-200 dropdown-arrow${
            isOpen ? " rotate-180" : ""
          }`}
          fill="none"
          stroke="currentColor"
          strokeWidth="2"
          viewBox="0 0 24 24"
          aria-hidden="true"
        >
          <path
            d="M19 9l-7 7-7-7"
            strokeLinecap="round"
            strokeLinejoin="round"
          />
        </svg>
      </button>

      <div
        className={`${
          isOpen ? "" : "hidden "
        }absolute left-0 top-[calc(100%+4px)] z-50 filter-dropdown-menu overflow-hidden bg-white border border-slate-200 rounded-lg shadow-lg py-1.5 text-slate-700 text-xs`}
        id={`menu${idPrefix}`}
        role="listbox"
        aria-label={prefix}
        onKeyDown={handleMenuKeyDown}
      >
        {options.map((optionValue, index) => {
          const selected = optionValue === value;
          return (
            <button
              key={optionValue}
              ref={(el) => {
                optionRefs.current[index] = el;
              }}
              className={`w-full text-left px-3 py-2 hover:bg-slate-50 flex items-center justify-between gap-2 cursor-pointer focus-visible:outline focus-visible:outline-2 focus-visible:outline-offset-[-2px] focus-visible:outline-brand-600 ${
                selected
                  ? "font-medium text-blue-600 bg-blue-50/50"
                  : "text-slate-700"
              }`}
              data-value={optionValue}
              role="option"
              aria-selected={selected ? "true" : "false"}
              type="button"
              onClick={(event) => {
                event.stopPropagation();
                handleSelectOption(optionValue);
              }}
            >
              <span>{optionValue}</span>
              <svg
                className={`w-3.5 h-3.5 shrink-0 text-blue-600 checkmark${
                  selected ? "" : " hidden"
                }`}
                fill="none"
                stroke="currentColor"
                strokeWidth="2.5"
                viewBox="0 0 24 24"
                aria-hidden="true"
              >
                <path
                  d="M5 13l4 4L19 7"
                  strokeLinecap="round"
                  strokeLinejoin="round"
                />
              </svg>
            </button>
          );
        })}
      </div>
    </div>
  );
}
