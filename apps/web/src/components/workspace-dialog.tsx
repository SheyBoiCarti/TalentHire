'use client';

import { Dialog } from '@base-ui/react/dialog';
import type { ReactNode, RefObject } from 'react';

export function WorkspaceDialog({
  label,
  onClose,
  size = 'max-w-[760px]',
  placement = 'center',
  initialFocus,
  dismissible = true,
  fullHeightOnPhone = false,
  className = '',
  children,
}: {
  label: string;
  onClose?: () => void;
  size?: string;
  placement?: 'center' | 'workspace';
  initialFocus?: RefObject<HTMLElement | null>;
  dismissible?: boolean;
  fullHeightOnPhone?: boolean;
  className?: string;
  children: ReactNode;
}) {
  const isWorkspace = placement === 'workspace';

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
        <Dialog.Backdrop className={`fixed inset-0 z-50 ${isWorkspace ? 'match-backdrop bg-surface' : 'bg-[var(--overlay)]'}`} />
        <Dialog.Viewport
          className={
            isWorkspace
              ? 'match-viewport fixed inset-0 z-50 flex'
              : `fixed inset-0 z-50 flex items-center justify-center ${fullHeightOnPhone ? 'md:p-6' : 'p-6 max-sm:p-3'}`
          }
        >
          <Dialog.Popup
            aria-label={label}
            initialFocus={initialFocus}
            className={
              isWorkspace
                ? `match-popup relative flex w-full min-w-0 flex-col bg-surface ${className}`
                : `workspace-dialog relative flex w-full min-w-0 ${size} flex-col border border-border bg-surface ${fullHeightOnPhone ? 'workspace-dialog-phone' : ''} ${className}`
            }
          >
            {children}
          </Dialog.Popup>
        </Dialog.Viewport>
      </Dialog.Portal>
    </Dialog.Root>
  );
}
