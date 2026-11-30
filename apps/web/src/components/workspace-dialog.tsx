'use client';

import { Dialog } from '@base-ui/react/dialog';
import { X } from 'lucide-react';
import type { ReactNode, RefObject } from 'react';
import { Button } from '@/components/ui/button';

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

export function WorkspaceDialogHeader({
  title,
  description,
  closeLabel = 'Close',
  disabled = false,
}: {
  title: ReactNode;
  description?: ReactNode;
  closeLabel?: string;
  disabled?: boolean;
}) {
  return (
    <div className="flex items-start justify-between gap-3 border-b border-border px-[22px] py-4">
      <div className="min-w-0">
        <Dialog.Title className="text-[17px] leading-6 font-semibold text-foreground [overflow-wrap:anywhere]">
          {title}
        </Dialog.Title>
        {description && (
          <Dialog.Description className="mt-1 text-xs text-secondary">
            {description}
          </Dialog.Description>
        )}
      </div>
      <Dialog.Close
        render={
          <Button
            type="button"
            variant="ghost"
            size="icon-sm"
            aria-label={closeLabel}
            title={closeLabel}
            disabled={disabled}
          />
        }
      >
        <X className="size-4 text-icon" strokeWidth={1.65} aria-hidden="true" />
      </Dialog.Close>
    </div>
  );
}

export function WorkspaceDialogFooter({
  children,
  className = '',
}: {
  children: ReactNode;
  className?: string;
}) {
  return (
    <div className={`flex flex-wrap items-center justify-end gap-2 border-t border-border px-[22px] py-[15px] ${className}`}>
      {children}
    </div>
  );
}
