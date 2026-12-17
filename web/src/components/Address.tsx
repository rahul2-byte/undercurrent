import { useState } from "react";
import { shorten } from "../format";

// Shortened hex (wallet or tx hash). Clicking copies the full value; the title shows it.
export default function Address({ value }: { value: string }) {
  const [copied, setCopied] = useState(false);
  const copy = () => {
    void navigator.clipboard.writeText(value).then(() => {
      setCopied(true);
      setTimeout(() => setCopied(false), 1200);
    });
  };
  return (
    <button type="button" className="addr" title={`${value} (click to copy)`} onClick={copy}>
      {copied ? "copied" : shorten(value)}
    </button>
  );
}
