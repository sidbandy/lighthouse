// App-wide signals between components that no longer share a parent.
//
// Dispatched on window: the header is rendered once by the layout route, so it
// cannot take a callback from whichever page happens to be showing.

/** A postings refresh finished; anything showing postings should reload. */
export const POSTINGS_REFRESHED = "lighthouse:postings-refreshed";

/** A corpus fact was added from somewhere other than the corpus page. */
export const CORPUS_CHANGED = "lighthouse:corpus-changed";

/** A résumé version was saved, renamed or deleted. */
export const RESUME_VERSIONS_CHANGED = "lighthouse:resume-versions-changed";

export function announcePostingsRefreshed(): void {
  window.dispatchEvent(new Event(POSTINGS_REFRESHED));
}
