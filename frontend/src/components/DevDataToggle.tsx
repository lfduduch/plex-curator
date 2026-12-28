import { useState } from 'react';
import { cn } from '../utils/cn';
import type { DevDatasetMode } from '../domain/worstCaseFixture';

interface DevDataToggleProps {
  mode: DevDatasetMode;
  onChange: (mode: DevDatasetMode) => void;
}

const MODES: { id: DevDatasetMode; label: string }[] = [
  { id: 'live', label: 'Demo' },
  { id: 'worst', label: 'Worst case' },
  { id: 'empty', label: 'Empty' },
  { id: 'one', label: 'One' },
  { id: 'huge', label: '1.000 rows' },
];

export function DevDataToggle({ mode, onChange }: DevDataToggleProps) {
  const [expanded, setExpanded] = useState(mode !== 'live');

  if (!import.meta.env.DEV) return null;

  if (!expanded) {
    return (
      <button
        type="button"
        onClick={() => setExpanded(true)}
        aria-label="Abrir seletor de dados QA"
        className="fixed bottom-4 left-4 z-40 rounded-full border border-white/12 bg-[#12141A]/90 px-3 py-1.5 font-mono-tech text-[10px] uppercase tracking-wider text-[#6E7585] shadow-xl backdrop-blur-md hover:border-white/25 hover:text-[#F3F4F6]"
      >
        QA
      </button>
    );
  }

  return (
    <aside
      aria-label="Dev dataset mode"
      className="fixed bottom-4 left-4 z-40 flex max-w-[calc(100vw-2rem)] items-center gap-1 overflow-x-auto rounded-full border border-white/15 bg-[#12141A]/95 p-1 text-[11px] shadow-2xl backdrop-blur-md"
    >
      <button
        type="button"
        onClick={() => setExpanded(false)}
        title="Recolher barra QA"
        className="px-2 font-mono-tech text-[10px] uppercase tracking-wider text-[#6E7585] hover:text-[#F3F4F6]"
      >
        QA ×
      </button>
      {MODES.map((item) => {
        const active = mode === item.id;
        return (
          <button
            key={item.id}
            type="button"
            onClick={() => onChange(item.id)}
            className={cn(
              'rounded-full px-2.5 py-1 whitespace-nowrap font-medium',
              active
                ? 'bg-[#E5A93B] text-[#0B0C0F]'
                : 'text-[#A1A7B5] hover:bg-white/[0.06] hover:text-[#F3F4F6]',
            )}
          >
            {item.label}
          </button>
        );
      })}
    </aside>
  );
}
