import { useState } from "react";
import { copyText, useViewer } from "./parts";

export function CopyButton({ text, label }: { text: string; label: string }) {
  const [done, setDone] = useState(false);
  const { announce } = useViewer();
  return (
    <button
      type="button"
      className="dn-copy"
      aria-label={`Copy ${label}`}
      title={`Copy ${label}`}
      onClick={() => {
        void copyText(text).then((ok) => {
          setDone(ok);
          announce(ok ? `Copied ${label}` : `Could not copy ${label}`);
          setTimeout(() => setDone(false), 1200);
        });
      }}
    >
      {done ? "copied" : "copy"}
    </button>
  );
}
