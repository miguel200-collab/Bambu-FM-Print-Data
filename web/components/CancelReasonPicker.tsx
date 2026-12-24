"use client";

import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import {
  CANCEL_REASON_NOTE_MAX,
  CANCEL_REASONS,
  type CancelReason,
} from "@/lib/labeling";

interface Props {
  selected: CancelReason | null;
  note: string;
  disabled: boolean;
  onPick: (reason: CancelReason) => void;
  onNoteChange: (note: string) => void;
  onSaveOther: () => void;
}

export function CancelReasonPicker({
  selected,
  note,
  disabled,
  onPick,
  onNoteChange,
  onSaveOther,
}: Props) {
  const noteReady = note.trim().length > 0 && note.trim().length <= CANCEL_REASON_NOTE_MAX;

  return (
    <div className="cancel-reason">
      <div className="cancel-reason-label">Why did it fail?</div>
      <div className="cancel-reason-choices">
        {CANCEL_REASONS.map((reason) => (
          <Button
            key={reason.code}
            variant={selected === reason.code ? "default" : "ghost"}
            size="sm"
            disabled={disabled}
            aria-pressed={selected === reason.code}
            onClick={() => onPick(reason.code)}
          >
            {reason.label}
          </Button>
        ))}
      </div>
      {selected === "other" && (
        <div className="field cancel-reason-other">
          <label htmlFor="cancel-reason-note">Short note (required)</label>
          <Input
            id="cancel-reason-note"
            type="text"
            maxLength={CANCEL_REASON_NOTE_MAX}
            value={note}
            disabled={disabled}
            onChange={(e) => onNoteChange(e.target.value)}
            autoComplete="off"
          />
          <Button size="sm" disabled={disabled || !noteReady} onClick={onSaveOther}>
            Save reason
          </Button>
        </div>
      )}
    </div>
  );
}
