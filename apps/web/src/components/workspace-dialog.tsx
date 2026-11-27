'use client';

import { Dialog } from '@base-ui/react/dialog';
import type { ReactNode, RefObject } from 'react';

export function WorkspaceDialog({
  label,
  onClose,
  size = 'max-w-4xl',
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
  placement?: 'center' | 'end';
  initialFocus?: RefObject<HTMLElement | null>;
  dismissible?: boolean;
  fullHeightOnPhone?: boolean;
  className?: string;
  children: ReactNode;
}) {
  const isEnd = placement === 'end';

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
        <Dialog.Backdrop className="fixed inset-0 z-50 bg-[#111827]/35" />
        <Dialog.Viewport
          className={
            isEnd
              ? 'fixed inset-0 z-50 flex items-stretch justify-end p-0'
              : `fixed inset-0 z-50 flex items-center justify-center ${fullHeightOnPhone ? 'md:p-4' : 'p-4'}`
          }
        >
          <Dialog.Popup
            aria-label={label}
            initialFocus={initialFocus}
            className={
              isEnd
                ? `workspace-drawer relative flex h-dvh w-full max-w-[490px] min-w-0 flex-col overflow-x-hidden overflow-y-auto rounded-none border-l border-border bg-surface ${className}`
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
