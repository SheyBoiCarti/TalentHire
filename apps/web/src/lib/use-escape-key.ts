import { useEffect } from 'react';

/**
 * Reusable hook to handle Escape key press for dismissing modals, dialogs, and overlays.
 * Resolves DUP-007.
 *
 * @param onClose Callback to trigger when the Escape key is pressed.
 */
export function useEscapeKey(onClose: (() => void) | undefined) {
  useEffect(() => {
    if (!onClose) return;

    const handleKeyDown = (event: KeyboardEvent) => {
      if (event.key === 'Escape') {
        onClose();
      }
    };

    window.addEventListener('keydown', handleKeyDown);
    return () => {
      window.removeEventListener('keydown', handleKeyDown);
    };
  }, [onClose]);
}
