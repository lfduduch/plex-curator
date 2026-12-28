import { useEffect, useState } from 'react';
import { cn } from '../utils/cn';
import { CloseIcon } from './Icons';

export interface ToastItem {
  id: number;
  message: string;
  tone: 'success' | 'error';
}

type Listener = (items: ToastItem[]) => void;

let nextId = 1;
let currentToasts: ToastItem[] = [];
const listeners = new Set<Listener>();

function emit() {
  for (const listener of listeners) listener(currentToasts);
}

function pushToast(message: string, tone: 'success' | 'error') {
  const id = nextId++;
  currentToasts = [...currentToasts.slice(-2), { id, message, tone }];
  emit();
  window.setTimeout(() => {
    dismissToast(id);
  }, 3600);
}

export function dismissToast(id: number) {
  currentToasts = currentToasts.filter((t) => t.id !== id);
  emit();
}

export const toast = {
  success(message: string) {
    pushToast(message, 'success');
  },
  error(message: string) {
    pushToast(message, 'error');
  },
};

export function ToastViewport() {
  const [items, setItems] = useState<ToastItem[]>(currentToasts);

  useEffect(() => {
    listeners.add(setItems);
    return () => {
      listeners.delete(setItems);
    };
  }, []);

  if (items.length === 0) return null;

  return (
    <div
      aria-live="polite"
      className="pointer-events-none fixed bottom-5 right-5 z-50 flex w-full max-w-sm flex-col gap-2 px-4 sm:px-0"
    >
      {items.map((item) => (
        <div
          key={item.id}
          className={cn(
            'pointer-events-auto flex items-center justify-between gap-3 rounded-xl border bg-[#161626]/95 px-4 py-3 text-xs text-[#F4F4F8] shadow-2xl backdrop-blur-md',
            item.tone === 'error' ? 'border-rose-400/30' : 'border-white/[0.12]',
          )}
        >
          <span className="flex items-center gap-2.5 leading-snug">
            <span
              className={cn(
                'h-1.5 w-1.5 shrink-0 rounded-full',
                item.tone === 'error' ? 'bg-rose-400' : 'bg-[#7454FF]',
              )}
            />
            <span>{item.message}</span>
          </span>
          <button
            type="button"
            onClick={() => dismissToast(item.id)}
            aria-label="Fechar notificação"
            className="shrink-0 rounded p-1 text-[#6D7088] hover:text-white"
          >
            <CloseIcon className="h-3.5 w-3.5" />
          </button>
        </div>
      ))}
    </div>
  );
}
