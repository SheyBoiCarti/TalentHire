'use client';

import { Dialog } from '@base-ui/react/dialog';
import type { ReactNode } from 'react';

export function WorkspaceDialog({
  label,
  onClose,
  size = 'max-w-4xl',
  dismissible = true,
  fullHeightOnPhone = false,
  className = '',
  children,
}: {
  label: string;
  onClose?: () => void;
  size?: string;
  dismissible?: boolean;
  fullHeightOnPhone?: boolean;
  className?: string;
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
        <Dialog.Viewport className={`fixed inset-0 z-50 flex items-center justify-center ${fullHeightOnPhone ? 'md:p-4' : 'p-4'}`}>
          <Dialog.Popup aria-label={label} className={`workspace-dialog relative flex w-full min-w-0 ${size} flex-col border border-border bg-surface ${fullHeightOnPhone ? 'max-md:h-dvh max-md:max-h-dvh max-md:rounded-none' : ''} ${className}`}>
            {children}
          </Dialog.Popup>
        </Dialog.Viewport>
      </Dialog.Portal>
    </Dialog.Root>
  );
}
