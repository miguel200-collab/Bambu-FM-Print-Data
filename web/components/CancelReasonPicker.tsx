"use client";

import { useEffect, useRef, useState } from "react";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import {
  CANCEL_REASON_NOTE_MAX,
  CANCEL_REASONS,
  type CancelReason,
} from "@/lib/labeling";

interface Props {
  groupId: string;
  selected: CancelReason | null;
  note: string;
  disabled: boolean;
  onPick: (reason: CancelReason) => void;
  onNoteChange: (note: string) => void;
  onSaveOther: () => void;
}

export function CancelReasonPicker({
  groupId,
  selected,
  note,
  disabled,
  onPick,
  onNoteChange,
  onSaveOther,
}: Props) {
  const headingId = `${groupId}-heading`;
  const noteId = `${groupId}-note`;
  const noteReady = note.trim().length > 0 && note.trim().length <= CANCEL_REASON_NOTE_MAX;
  const buttons = useRef<Array<HTMLButtonElement | null>>([]);
  const selectedIndex = CANCEL_REASONS.findIndex((reason) => reason.code === selected);
  const [focusIndex, setFocusIndex] = useState(selectedIndex >= 0 ? selectedIndex : 0);

  useEffect(() => {
    if (selectedIndex >= 0) setFocusIndex(selectedIndex);
  }, [selectedIndex]);

  function move(from: number, key: string) {
    const last = CANCEL_REASONS.length - 1;
    let next = from;
    if (key === "ArrowRight" || key === "ArrowDown") next = from === last ? 0 : from + 1;
    else if (key === "ArrowLeft" || key === "ArrowUp") next = from === 0 ? last : from - 1;
    else if (key === "Home") next = 0;
    else if (key === "End") next = last;
    else return false;
    setFocusIndex(next);
    buttons.current[next]?.focus();
    return true;
  }

  return (
    <div className="cancel-reason" role="radiogroup" aria-labelledby={headingId}>
      <div id={headingId} className="cancel-reason-label">
        Why did it fail?
      </div>
      <div className="cancel-reason-choices">
        {CANCEL_REASONS.map((reason, index) => (
          <Button
            key={reason.code}
            ref={(node) => {
              buttons.current[index] = node;
            }}
            variant={selected === reason.code ? "default" : "ghost"}
            size="sm"
            disabled={disabled}
            role="radio"
            aria-checked={selected === reason.code}
            tabIndex={index === focusIndex ? 0 : -1}
            onClick={() => onPick(reason.code)}
            onKeyDown={(event) => {
              if (move(index, event.key)) {
                event.preventDefault();
                return;
              }
              if (event.key === "Enter" || event.key === " ") {
                event.preventDefault();
                onPick(reason.code);
              }
            }}
          >
            {reason.label}
          </Button>
        ))}
      </div>
      {selected === "other" && (
        <div className="field cancel-reason-other">
          <label htmlFor={noteId}>Short note (required)</label>
          <Input
            id={noteId}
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
