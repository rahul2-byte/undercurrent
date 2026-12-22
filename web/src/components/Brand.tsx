// The mark is one of the site's market pictures in small: sky, water, ground. The favicon in
// index.html is the same drawing.
export default function Brand() {
  return (
    <svg className="brand-mark" width="28" height="28" viewBox="0 0 28 28" aria-hidden="true">
      <path fill="#b9d1fa" d="M0 0h28v28H0z" />
      <path fill="#5a8df0" d="M0 13L9 10l8 5 11-7v20H0z" />
      <path fill="#1a56db" d="M0 22l10-3 9 3 9-4v10H0z" />
    </svg>
  );
}
