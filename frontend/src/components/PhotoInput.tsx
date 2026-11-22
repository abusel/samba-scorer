import { forwardRef } from "react";

/**
 * Hidden file input. No `capture` attribute on purpose: phones then show their own
 * "Take Photo / Photo Library / Choose File" sheet, so we never build a picker.
 * Open it with ref.current.click() from a real <button>.
 */
export const PhotoInput = forwardRef<HTMLInputElement, { onPick: (file: File) => void; label: string }>(
  function PhotoInput({ onPick, label }, ref) {
    return (
      <input
        ref={ref}
        type="file"
        accept="image/*"
        aria-label={label}
        tabIndex={-1}
        className="sr-only"
        onChange={(e) => {
          const file = e.target.files?.[0];
          e.target.value = ""; // picking the same file again should still fire
          if (file) onPick(file);
        }}
      />
    );
  },
);
