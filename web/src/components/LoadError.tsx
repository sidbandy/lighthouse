// One way to say a page could not load, used everywhere.
//
// The message comes from the API client, which already knows whether the API
// was unreachable, answered with a server error, or refused the request -- so
// this never guesses at a cause. It used to: five pages said "Is the backend
// running on :8077?" for every failure, including a 500 from a server that was
// plainly up.

export function LoadError({ what, message }: { what: string; message: string }) {
  return (
    <div className="max-w-md mx-auto px-6 py-16 text-center text-sm" role="alert">
      <p className="text-bad">Could not load {what}.</p>
      <p className="text-2xs text-navy-500 mt-1.5 leading-relaxed">{message}</p>
    </div>
  );
}
