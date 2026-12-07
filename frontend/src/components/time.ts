// Times from the API are UTC without an offset ("2026-12-06T02:52:00"); without a "Z" the browser
// would read them as local time.

export const utc = (s: string) => new Date(/[zZ]|[+-]\d\d:\d\d$/.test(s) ? s : `${s}Z`);

/** "6 Dec, 10:52" */
export const shortDateTime = (d: Date) =>
  d.toLocaleString("en-GB", { day: "numeric", month: "short", hour: "2-digit", minute: "2-digit" });

/** "6 Dec" */
export const shortDate = (d: Date) => d.toLocaleDateString("en-GB", { day: "numeric", month: "short" });
