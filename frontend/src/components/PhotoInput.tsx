import { forwardRef } from "react";

/**
 * Hidden file input. No `capture` attribute on purpose: phones then show their own
 * "Take Photo / Photo Library / Choose File" sheet, so we never build a picker. With
 * `multiple`, the photo library lets the player pick several at once; they're sent together
 * and read in one go. Open it with ref.current.click() from a real <button>.
 */
export const PhotoInput = forwardRef<
  HTMLInputElement,
  { onPick: (files: File[]) => void; label: string; multiple?: boolean }
>(function PhotoInput({ onPick, label, multiple = true }, ref) {
  return (
    <input
      ref={ref}
      type="file"
      accept="image/*"
      multiple={multiple}
      aria-label={label}
      tabIndex={-1}
      className="sr-only"
      onChange={(e) => {
        const files = Array.from(e.target.files ?? []);
        e.target.value = ""; // picking the same file again should still fire
        if (files.length) onPick(files);
      }}
    />
  );
});
