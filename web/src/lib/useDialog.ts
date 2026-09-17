import { useEffect, useId, useRef } from "react";

// What makes an overlay a dialog rather than a div that happens to cover the
// page, shared by every modal so none of them can get it half right.
//
// Before this the three modals closed on Escape and that was all. Tab walked
// straight out of the panel into the page hidden behind the backdrop, a screen
// reader was never told a dialog had opened, and closing one dropped focus at
// the top of the document -- so a keyboard user who opened a posting from
// halfway down the list had to tab back to where they were.
//
// Usage: spread `dialogProps` onto the panel element, put `titleId` on its
// heading.

const FOCUSABLE = [
  "a[href]",
  "button:not([disabled])",
  "input:not([disabled]):not([type='hidden'])",
  "select:not([disabled])",
  "textarea:not([disabled])",
  "[tabindex]:not([tabindex='-1'])",
].join(",");

export function useDialog(onClose: () => void) {
  const panelRef = useRef<HTMLDivElement>(null);
  const titleId = useId();

  // Latest onClose without re-running the effect: callers pass inline arrows,
  // and re-running would steal focus back into the panel on every render.
  const onCloseRef = useRef(onClose);
  onCloseRef.current = onClose;

  useEffect(() => {
    const opener = document.activeElement as HTMLElement | null;
    const panel = panelRef.current;
    panel?.focus();

    const onKey = (e: KeyboardEvent) => {
      if (e.key === "Escape") {
        e.stopPropagation();
        onCloseRef.current();
        return;
      }
      if (e.key !== "Tab" || !panel) return;

      const items = Array.from(panel.querySelectorAll<HTMLElement>(FOCUSABLE)).filter(
        (el) => el.offsetParent !== null,
      );
      if (items.length === 0) {
        e.preventDefault();
        panel.focus();
        return;
      }
      const first = items[0];
      const last = items[items.length - 1];
      const active = document.activeElement;
      if (e.shiftKey && (active === first || active === panel)) {
        e.preventDefault();
        last.focus();
      } else if (!e.shiftKey && active === last) {
        e.preventDefault();
        first.focus();
      }
    };

    document.addEventListener("keydown", onKey);
    return () => {
      document.removeEventListener("keydown", onKey);
      // Back to whatever opened the dialog, if it is still on the page.
      if (opener && document.contains(opener)) opener.focus();
    };
  }, []);

  return {
    titleId,
    dialogProps: {
      ref: panelRef,
      role: "dialog" as const,
      "aria-modal": true,
      "aria-labelledby": titleId,
      tabIndex: -1,
    },
  };
}
