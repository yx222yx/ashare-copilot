import { useEffect, useId, useRef, type ReactNode } from "react";
import { X } from "lucide-react";

interface ModalDialogProps {
  open: boolean;
  onClose: () => void;
  title: string;
  subtitle?: string;
  children: ReactNode;
}

export function ModalDialog({ open, onClose, title, subtitle, children }: ModalDialogProps) {
  const ref = useRef<HTMLDialogElement>(null);
  const titleId = useId();

  useEffect(() => {
    const dialog = ref.current;
    if (!dialog) return;
    if (open && !dialog.open) {
      dialog.showModal();
    } else if (!open && dialog.open) {
      dialog.close();
    }
  }, [open]);

  useEffect(() => {
    const dialog = ref.current;
    if (!dialog) return;
    const handleClose = () => {
      dialog.returnValue = "";
      onClose();
    };
    dialog.addEventListener("close", handleClose);
    return () => dialog.removeEventListener("close", handleClose);
  }, [onClose]);

  return (
    <dialog ref={ref} className="v-dialog" aria-labelledby={titleId}>
      {open && (
        <div className="p-5 sm:p-6">
          <div className="flex items-start justify-between gap-4 pb-4" style={{ borderBottom: "1px solid var(--v-rule)" }}>
            <div>
              <h2 id={titleId} className="m-0 text-lg font-semibold" style={{ color: "var(--v-ink)" }}>
                {title}
              </h2>
              {subtitle && (
                <p className="m-0 mt-1 text-xs" style={{ color: "var(--v-ink-2)" }}>
                  {subtitle}
                </p>
              )}
            </div>
            <button
              type="button"
              onClick={onClose}
              className="v-btn v-btn--neutral"
              style={{ padding: "6px 8px" }}
              aria-label="关闭弹窗"
            >
              <X size={16} />
            </button>
          </div>
          <div className="pt-4">{children}</div>
        </div>
      )}
    </dialog>
  );
}
