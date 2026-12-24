import { useState } from 'react';
import type { HiveMember } from '../api/types';
import { cx, initials } from '../lib/format';

/** At most seven cells fit the compact roster strip: four above, three nestled below. */
const MAX_CELLS = 7;

/**
 * A pointy-top honeycomb cluster. The first row is full width; every following
 * row is shifted by half a cell so its hexes nest into the gaps above. Counts
 * below seven use the same geometry with progressively smaller crowns.
 */
function rowsFor(count: number): number[] {
  switch (count) {
    case 1:
      return [1];
    case 2:
      return [1, 1];
    case 3:
      return [2, 1];
    case 4:
      return [2, 2];
    case 5:
      return [3, 2];
    case 6:
      return [3, 3];
    case 7:
      return [4, 3];
    default:
      return [];
  }
}

interface HiveCombProps {
  members: HiveMember[];
  className?: string;
}

/**
 * Members as a honeycomb instead of a list. Hovering or focusing a cell swaps
 * the short reading beside the comb to that member's name and responsibility;
 * the count stays put so the roster still answers "how many?" at rest.
 */
export default function HiveComb({ members, className }: HiveCombProps) {
  const [hovered, setHovered] = useState<number | null>(null);
  const [focused, setFocused] = useState<number | null>(null);
  const shown = members.slice(0, MAX_CELLS);
  const overflow = members.length - shown.length;
  const rows = rowsFor(shown.length);
  const activeIndex = hovered ?? focused;
  const active = activeIndex === null ? null : shown[activeIndex] ?? null;
  const countLabel = `${members.length} ${members.length === 1 ? 'member' : 'members'}`;

  if (members.length === 0) {
    return <p className={cx('hive-comb-empty', className)}>No members assigned yet.</p>;
  }

  let cursor = 0;
  return (
    <div className={cx('hive-comb-wrap', className)}>
      <div
        className="hive-comb"
        role="group"
        aria-label={`${countLabel}, shown as a honeycomb`}
        onPointerLeave={() => setHovered(null)}
      >
        {rows.map((rowSize, rowIndex) => {
          const rowStart = cursor;
          cursor += rowSize;
          return (
            <div
              key={rowIndex}
              className={cx('hive-comb-row', rowIndex % 2 === 1 && 'is-offset')}
            >
              {shown.slice(rowStart, rowStart + rowSize).map((member, offset) => {
                const index = rowStart + offset;
                const label = member.responsibility
                  ? `${member.agent} — ${member.responsibility}`
                  : member.agent;
                return (
                  <button
                    key={`${member.agent}-${index}`}
                    type="button"
                    className={cx('hive-hex', activeIndex === index && 'is-active')}
                    aria-label={label}
                    title={label}
                    onPointerEnter={() => setHovered(index)}
                    onFocus={() => setFocused(index)}
                    onBlur={() => setFocused((current) => (current === index ? null : current))}
                    onClick={() => setFocused(index)}
                  >
                    <span className="hive-hex-inner" aria-hidden="true">
                      {initials(member.agent)}
                    </span>
                  </button>
                );
              })}
            </div>
          );
        })}
      </div>

      <div className="hive-roster-text hive-comb-reading">
        <strong>{countLabel}</strong>
        <span aria-live="polite" className={active ? 'is-reading' : undefined}>
          {active
            ? `${active.agent}${active.responsibility ? ` · ${active.responsibility}` : ''}`
            : overflow > 0
              ? `Hover a cell · +${overflow} more`
              : 'Hover or focus a cell'}
        </span>
      </div>
    </div>
  );
}
