import { useEffect, useRef, useState } from "react";

// A quiet row of links to the parts of a long page. It stays under the tabs while you read and
// marks the part you are in, so a reader can move around without scrolling back to the top.
// Plain anchor links: they work with the keyboard and can be copied.
const READING_LINE = 180; // px from the top of the window: the part under it is "where you are"

export default function JumpNav({ label, items }: { label: string; items: [id: string, text: string][] }) {
  const [current, setCurrent] = useState("");
  const ids = items.map(([id]) => id).join(" ");
  const row = useRef<HTMLElement>(null);

  // On a phone the row scrolls sideways: keep the current link in view.
  useEffect(() => {
    const on = row.current?.querySelector<HTMLElement>("[aria-current]");
    if (row.current) row.current.scrollLeft = on ? on.offsetLeft - 24 : 0;
  }, [current]);

  useEffect(() => {
    let frame = 0;
    const find = () => {
      frame = 0;
      let here = "";
      for (const id of ids.split(" ")) {
        const top = document.getElementById(id)?.getBoundingClientRect().top;
        if (top !== undefined && top <= READING_LINE) here = id;
      }
      setCurrent(here);
    };
    const onScroll = () => {
      frame ||= requestAnimationFrame(find);
    };
    find();
    window.addEventListener("scroll", onScroll, { passive: true });
    return () => {
      window.removeEventListener("scroll", onScroll);
      cancelAnimationFrame(frame);
    };
  }, [ids]);

  return (
    <nav ref={row} className="jump" aria-label={label}>
      {items.map(([id, text]) => (
        <a key={id} href={`#${id}`} aria-current={current === id ? "location" : undefined}>
          {text}
        </a>
      ))}
    </nav>
  );
}
