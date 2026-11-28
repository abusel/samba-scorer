import { useId, useState } from "react";
import { Button, Spinner } from "./ui";

/**
 * "Something wrong? Tell us": the player describes what the reading got wrong in their own
 * words, and the scan is read again with that note.
 */
export function FeedbackBox({ prompt, placeholder, onSend, busy, error, waitHint }: {
  prompt: string;
  placeholder: string;
  onSend: (note: string) => Promise<unknown>;
  busy: boolean;
  error?: string | null;
  /** e.g. "This takes about half a minute." */
  waitHint?: string;
}) {
  const [open, setOpen] = useState(false);
  const [note, setNote] = useState("");
  const [sent, setSent] = useState(false);
  const id = useId();
  const ready = note.trim().length >= 3 && !busy;

  if (!open)
    return (
      <button
        type="button"
        onClick={() => {
          setOpen(true);
          setSent(false);
        }}
        className="h-11 self-start px-1 text-[13px] font-semibold text-accent-deep hover:text-ink"
      >
        {sent ? "Still wrong? Tell us again" : prompt}
      </button>
    );

  return (
    <form
      className="flex flex-col gap-2 rounded-xl border border-line p-3.5"
      onSubmit={async (e) => {
        e.preventDefault();
        if (!ready) return;
        try {
          await onSend(note.trim());
          setNote("");
          setSent(true);
          setOpen(false);
        } catch {
          /* the error is shown below; keep the note so it can be resent */
        }
      }}
    >
      <label htmlFor={id} className="text-sm font-semibold">
        What did we get wrong?
      </label>
      <textarea
        id={id}
        rows={3}
        maxLength={1000}
        value={note}
        placeholder={placeholder}
        onChange={(e) => setNote(e.target.value)}
        className="w-full rounded-[10px] border border-line px-3.5 py-2.5 text-base text-ink placeholder:text-subtle focus:border-ink focus:outline-2 focus:outline-offset-1 focus:outline-ink"
      />
      {busy && (
        <p role="status" className="flex items-center gap-2 text-[13px] text-subtle">
          <Spinner className="size-4" /> Reading it again with your note… {waitHint}
        </p>
      )}
      {error && !busy && (
        <p role="alert" className="text-sm text-heart">
          {error}
        </p>
      )}
      <div className="flex gap-2">
        <Button variant="light" className="h-11 flex-1" disabled={busy} onClick={() => setOpen(false)}>
          Cancel
        </Button>
        <Button type="submit" className="h-11 flex-[2] text-sm" disabled={!ready}>
          Read it again
        </Button>
      </div>
    </form>
  );
}
