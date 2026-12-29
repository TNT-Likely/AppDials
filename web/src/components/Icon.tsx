const paths = {
  check: "m5 12 4.5 4.5L19 7",
  prev: "m15 6-6 6 6 6",
  next: "m9 6 6 6-6 6",
  calendar: "M5 5h14q2 0 2 2v12q0 2-2 2H5q-2 0-2-2V7q0-2 2-2ZM8 3v4m8-4v4M3 10h18M8 14h2m4 0h2M8 17h2",
  clock: "M21 12a9 9 0 1 1-18 0 9 9 0 1 1 18 0ZM12 7v5l3 2",
  inbox: "M4 5h16l2 10v4H2v-4ZM2 14h6l2 3h4l2-3h6",
  search: "M17 10a7 7 0 1 1-14 0 7 7 0 1 1 14 0Zm-2 5 6 6",
  upload: "M12 16V3M6.5 8.5 12 3l5.5 5.5M4 15v4q0 2 2 2h12q2 0 2-2v-4",
  apps: "M4 9h11v11H4ZM9 4h11v11",
  overview: "M3 3h7v7H3ZM14 3h7v7h-7ZM3 14h7v7H3ZM14 14h7v7h-7Z",
  releases: "M12 3 2 8l10 5 10-5ZM2 12.5l10 5 10-5M2 17l10 5 10-5",
  reports: "M14 3H6Q4 3 4 5v14q0 2 2 2h12q2 0 2-2V9ZM14 3v6h6M8 13h8m-8 4h5",
  sidebar: "M5 4h14q2 0 2 2v12q0 2-2 2H5q-2 0-2-2V6q0-2 2-2ZM9 4v16",
  open: "M5.5 18.5 18 6M6 6h12v12",
  close: "M5 5l14 14M19 5 5 19",
  table: "M4 4h16v16H4ZM4 9h16M4 14h16M10 9v11",
  more: "M4 6h16M4 12h16M4 18h16",
  health: "M2 12h4l3-8 5 16 3-8h5",
  settings: "M4 6h4m4 0h8M4 12h9m4 0h3M4 18h3m4 0h9M12 6a2 2 0 1 1-4 0 2 2 0 1 1 4 0M17 12a2 2 0 1 1-4 0 2 2 0 1 1 4 0M11 18a2 2 0 1 1-4 0 2 2 0 1 1 4 0",
  logout: "M10 4H5v16h5M9 12h12m-5-5 5 5-5 5",
  moon: "M20.5 14A9 9 0 0 1 10 3.5 9 9 0 1 0 20.5 14Z",
  sun: "M16 12a4 4 0 1 1-8 0 4 4 0 1 1 8 0M12 2v2m0 16v2M2 12h2m16 0h2M5 5l1.5 1.5m11 11L19 19M5 19l1.5-1.5m11-11L19 5",
  chevron: "M6 9l6 6 6-6",
  info: "M12 22a10 10 0 1 1 0-20 10 10 0 0 1 0 20ZM12 11v5m0-8h.01",
  sliders: "M4 21v-7m0-4V3m8 18v-9m0-4V3m8 18v-5m0-4V3M2 14h4m4-6h4m4 8h4",
};

export function Icon({ name, size = 17 }: { name: keyof typeof paths; size?: number }) {
  return (
    <svg aria-hidden="true" width={size} height={size} viewBox="0 0 24 24" fill="none"
      stroke="currentColor" strokeWidth="1.8" strokeLinecap="round" strokeLinejoin="round">
      <path d={paths[name]} />
    </svg>
  );
}
