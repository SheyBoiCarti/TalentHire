'use client';

import { Dialog } from '@base-ui/react/dialog';
import type { ReactNode } from 'react';

export function WorkspaceDialog({
  label,
  onClose,
  size = 'max-w-4xl',
  dismissible = true,
  children,
}: {
  label: string;
  onClose?: () => void;
  size?: string;
  dismissible?: boolean;
  children: ReactNode;
}) {
  return (
    <Dialog.Root
      defaultOpen
      disablePointerDismissal
      onOpenChange={(open, event) => {
        if (!open && !dismissible) event.cancel();
      }}
      onOpenChangeComplete={(open) => {
        if (!open) onClose?.();
      }}
    >
      <Dialog.Portal>
        <Dialog.Backdrop className="fixed inset-0 z-50 bg-black/40" />
        <Dialog.Viewport className="fixed inset-0 z-50 flex items-center justify-center p-4">
          <Dialog.Popup aria-label={label} className={`relative flex max-h-[90dvh] w-full min-w-0 ${size} flex-col rounded-lg border border-[#e5ebe2] bg-white shadow-xl`}>
            {children}
          </Dialog.Popup>
        </Dialog.Viewport>
      </Dialog.Portal>
    </Dialog.Root>
  );
}
