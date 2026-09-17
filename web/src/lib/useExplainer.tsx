import { useId, useState } from "react";

// Tap a chip, read why.
//
// Chips across the app carried their explanation in a `title` tooltip: the
// quoted evidence behind an interview step, why a term counts as a gap, what to
// do about a requirement. A tooltip does not exist on a phone and is read
// inconsistently by screen readers, so for most people that information was not
// there at all -- and some of it is the provenance the product promises to show.
//
// Each explainable chip becomes a button. Pressing it shows its explanation in
// one line under the row, one at a time, and pressing it again hides it. The
// line is always mounted so a screen reader announces it when it changes.

export function useExplainer() {
  const [open, setOpen] = useState<{ key: string; text: string } | null>(null);
  const regionId = useId();

  /** Props for a chip. Returns nothing when there is nothing to explain, so the
   *  caller can keep rendering a plain element. */
  const triggerProps = (key: string, text: string | null | undefined) =>
    text
      ? {
          type: "button" as const,
          "aria-expanded": open?.key === key,
          "aria-controls": regionId,
          onClick: () => setOpen((cur) => (cur?.key === key ? null : { key, text })),
        }
      : null;

  const panel = (
    <p
      id={regionId}
      role="status"
      className={open ? "text-2xs text-navy-600 mt-1.5 leading-relaxed" : "sr-only"}
    >
      {open?.text ?? ""}
    </p>
  );

  return { triggerProps, panel, isOpen: (key: string) => open?.key === key };
}

/** The reset a chip needs to become a button without changing how it looks. */
export const CHIP_BUTTON =
  "text-left cursor-pointer hover:brightness-95 focus:outline-none focus-visible:ring-2 " +
  "focus-visible:ring-beacon-500 rounded-sm";
