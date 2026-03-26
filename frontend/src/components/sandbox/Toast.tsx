/** Toast notification container component. */

import { useEffect, useState } from "react";
import { toastListeners, type ToastItem } from "../../lib/toast";

export function ToastContainer() {
  const [toasts, setToasts] = useState<ToastItem[]>([]);

  useEffect(() => {
    const handler = (toast: ToastItem) => {
      setToasts((prev) => [...prev, toast]);
      setTimeout(() => {
        setToasts((prev) => prev.filter((t) => t.id !== toast.id));
      }, 5000);
    };
    toastListeners.add(handler);
    return () => {
      toastListeners.delete(handler);
    };
  }, []);

  if (toasts.length === 0) return null;

  return (
    <div className="toast-container">
      {toasts.map((t) => (
        <div key={t.id} className={`toast toast--${t.type}`}>
          <span>{t.message}</span>
          <button
            className="toast__close"
            onClick={() => setToasts((prev) => prev.filter((x) => x.id !== t.id))}
          >
            &times;
          </button>
        </div>
      ))}
    </div>
  );
}
