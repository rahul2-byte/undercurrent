import { useState } from "react";
import { Link } from "react-router";
import { shorten } from "../format";

// Shortened hex. A wallet address (0x + 40 hex digits) links to its wallet page, with a small
// button beside it to copy; any other hex (a transaction hash) is one button that copies.
// `link={false}` shows a wallet with its copy button only, for the wallet's own page.
const WALLET = /^0x[0-9a-fA-F]{40}$/;

export default function Address({ value, link = true }: { value: string; link?: boolean }) {
  const [copied, setCopied] = useState(false);
  const copy = () => {
    void navigator.clipboard.writeText(value).then(() => {
      setCopied(true);
      setTimeout(() => setCopied(false), 1200);
    });
  };
  if (WALLET.test(value)) {
    return (
      <span className="addr-wrap">
        {link ? (
          <Link className="addr-link mono" to={`/wallets/${value.toLowerCase()}`} title={`${value} (open wallet page)`}>
            {shorten(value)}
          </Link>
        ) : (
          <span className="addr-link mono" title={value}>
            {shorten(value)}
          </span>
        )}
        <button type="button" className={`addr-copy${copied ? " done" : ""}`} title={copied ? "Copied" : "Copy address"} aria-label={copied ? "Copied" : "Copy address"} onClick={copy}>
          <svg width="14" height="14" viewBox="0 0 14 14" fill="none" stroke="currentColor" strokeWidth="1.3" aria-hidden="true">
            {copied ? <path d="M2.5 7.5 5.5 10.5 11.5 3.5" /> : <path d="M4.5 4.5h7v7h-7zM9.5 4.5v-2h-7v7h2" />}
          </svg>
        </button>
      </span>
    );
  }
  return (
    <button type="button" className="addr" title={`${value} (click to copy)`} onClick={copy}>
      {copied ? "copied" : shorten(value)}
    </button>
  );
}
