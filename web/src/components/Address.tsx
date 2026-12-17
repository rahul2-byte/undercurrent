import { useState } from "react";
import { Link } from "react-router";
import { shorten } from "../format";

// Shortened hex. A wallet address (0x + 40 hex digits) links to its wallet page, with a small
// button beside it to copy; any other hex (a transaction hash) is one button that copies.
// `link={false}` gives the copy-only button for a wallet (used in the wallet page header).
const WALLET = /^0x[0-9a-fA-F]{40}$/;

export default function Address({ value, link = true }: { value: string; link?: boolean }) {
  const [copied, setCopied] = useState(false);
  const copy = () => {
    void navigator.clipboard.writeText(value).then(() => {
      setCopied(true);
      setTimeout(() => setCopied(false), 1200);
    });
  };
  if (link && WALLET.test(value)) {
    return (
      <span className="addr-wrap">
        <Link className="addr-link mono" to={`/wallets/${value.toLowerCase()}`} title={`${value} (open wallet page)`}>
          {shorten(value)}
        </Link>
        <button type="button" className="addr-copy" title="Copy address" aria-label="Copy address" onClick={copy}>
          {copied ? "copied" : "copy"}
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
