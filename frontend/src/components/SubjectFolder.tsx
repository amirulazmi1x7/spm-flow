// A subject as a glass folder (DESIGN.md §4.9, §5.6): papers peek out of the back, and on
// hover or keyboard focus the glass front tilts back and the papers fan up. The front opens the
// subject; each paper is its own link. A "coming soon" folder is the same shape, greyed, with no
// papers and no links. Shapes and motion come from docs/mockups/html/a24/textbook-folder.html.
import { useEffect, useRef } from "react";
import type { CSSProperties, ReactNode } from "react";
import { Link } from "react-router";

export type FolderSheet = {
  key: string | number;
  to: string;
  /** Accessible name, e.g. "Continue SPM Flow demo 2026". */
  label: string;
  /** Small text, top left, e.g. "PERCUBAAN SPM 2026". */
  head: string;
  /** Serif title lines, e.g. ["BIOLOGI", "Kertas 2"]. */
  title: string[];
  /** Muted line under the title, e.g. the paper's source. */
  meta: string;
  /** Red pen progress, top right, e.g. "3/8". */
  pen?: string;
};

const BACK_PATH = "M0 56A22 22 0 0 1 22 34L146 34C170 34 172 0 198 0L318 0A22 22 0 0 1 340 22L340 250A22 22 0 0 1 318 272L22 272A22 22 0 0 1 0 250Z";
const FRONT_PATH = "M0 22A22 22 0 0 1 22 0L118 0C144 0 146 32 172 32L318 32A22 22 0 0 1 340 54L340 176A22 22 0 0 1 318 198L22 198A22 22 0 0 1 0 176Z";
// Small fixed offsets so a stack of papers looks hand-placed, not machine-aligned.
const JITTER: [number, number][] = [[-3, -0.9], [2, 0.6], [-1, -0.3], [3, 0.8], [-2, -0.5]];
const LINES = [[92, 86, 64], [88, 94, 52], [90, 70, 86], [84, 62, 90], [76, 88, 58]];

export function SubjectFolder({
  title,
  meta,
  to,
  label,
  sheets = [],
  more = 0,
  soon = false,
}: {
  title: string;
  meta: ReactNode;
  /** Where the glass front goes; leave out for a coming-soon folder. */
  to?: string;
  /** Accessible name for the front link. */
  label?: string;
  sheets?: FolderSheet[];
  /** Papers not shown in the fan ("+N more"). */
  more?: number;
  soon?: boolean;
}) {
  const n = sheets.length;
  return (
    // The older papers fan up and to the left; shift the fan right by half its spread so it stays
    // over the folder instead of running off the page edge (a quarter: half would push the
    // newest paper onto the next folder).
    <div
      className={`gf-root${soon ? " gf-soon" : ""}`}
      aria-disabled={soon || undefined}
      style={{ "--gf-shift": Math.max(0, n - 1) / 4 } as CSSProperties}
    >
      <div className="gf-stage">
        <div className="gf-shadow" aria-hidden="true" />
        <div className="gf-back" aria-hidden="true">
          {!soon && <FolderArt />}
          <div className="gf-back-sheen" />
        </div>
        <svg className="gf-rim gf-back-rim" viewBox="0 0 340 272" aria-hidden="true">
          <path d={BACK_PATH} />
        </svg>
        {n > 0 && (
          <ul className="gf-files" aria-label={`${title} papers`}>
            {sheets.map((s, i) => {
              // Oldest at the back (deepest), newest in front; spread evenly around the middle.
              const depth = i;
              const slot = (n - 1) / 2 - i;
              const [jx, jr] = JITTER[i % JITTER.length];
              const style = {
                "--gf-slot": slot,
                "--gf-depth": depth,
                "--gf-jx": `${jx}px`,
                "--gf-jr": `${jr}deg`,
                zIndex: n - i,
              } as CSSProperties;
              return (
                <li key={s.key} style={{ display: "contents" }}>
                  <Link className="gf-sheet" to={s.to} style={style} aria-label={s.label}>
                    <span className="gf-sheet-head" aria-hidden="true">
                      <span className="gf-sheet-name">{s.head}</span>
                      {s.pen && <span className="gf-sheet-pen">{s.pen}</span>}
                    </span>
                    <span className="gf-sheet-title" aria-hidden="true">
                      {s.title.map((t) => (
                        <span key={t}>{t}</span>
                      ))}
                    </span>
                    <span className="gf-sheet-meta" aria-hidden="true">
                      {s.meta}
                    </span>
                    <span className="gf-lines" aria-hidden="true">
                      {LINES[i % LINES.length].map((w, j) => (
                        <i key={j} style={{ width: `${w}%` }} />
                      ))}
                    </span>
                  </Link>
                </li>
              );
            })}
          </ul>
        )}
        <div className="gf-front">
          <div className="gf-tint" aria-hidden="true" />
          <div className="gf-spec" aria-hidden="true" />
          <svg className="gf-rim gf-front-rim" viewBox="0 0 340 198" aria-hidden="true">
            <defs>
              <linearGradient id={`gf-rim-${title}`} x1="0" y1="0" x2="0" y2="1">
                <stop offset="0" stopColor="#fff" stopOpacity="0.95" />
                <stop offset="0.35" stopColor="#fff" stopOpacity="0.35" />
                <stop offset="1" stopColor="#fff" stopOpacity="0.12" />
              </linearGradient>
            </defs>
            <path d={FRONT_PATH} stroke={`url(#gf-rim-${title})`} />
          </svg>
          {to && <Link className="gf-hit" to={to} aria-label={label ?? title} />}
          <div className="gf-label">
            <span className="gf-title">{title}</span>
            <span className="gf-meta">{meta}</span>
            {more > 0 && <span className="gf-more">+{more} more</span>}
          </div>
        </div>
      </div>
    </div>
  );
}

// --- back art ------------------------------------------------------------------------------------
// A generated marbled pattern in the brand palette, painted once and reused as an image.

let artUrl: string | null = null;

function FolderArt() {
  const ref = useRef<HTMLImageElement>(null);
  useEffect(() => {
    if (!artUrl) {
      const c = document.createElement("canvas");
      c.width = 182;
      c.height = 148;
      paintArt(c);
      artUrl = c.toDataURL("image/png");
    }
    if (ref.current) ref.current.src = artUrl;
  }, []);
  return <img ref={ref} className="gf-art" alt="" />;
}

function paintArt(el: HTMLCanvasElement) {
  const ctx = el.getContext("2d");
  if (!ctx) return;
  const w = el.width;
  const h = el.height;
  let s = 7 >>> 0;
  const r = () => {
    s = (s + 0x6d2b79f5) >>> 0;
    let t = s;
    t = Math.imul(t ^ (t >>> 15), t | 1);
    t ^= t + Math.imul(t ^ (t >>> 7), t | 61);
    return ((t ^ (t >>> 14)) >>> 0) / 4294967296;
  };
  const perm = new Uint8Array(512);
  const grad = new Float32Array(512);
  const p: number[] = [];
  for (let i = 0; i < 256; i++) p.push(i);
  for (let i = 255; i > 0; i--) {
    const j = Math.floor(r() * (i + 1));
    [p[i], p[j]] = [p[j], p[i]];
  }
  for (let i = 0; i < 512; i++) perm[i] = p[i & 255];
  for (let i = 0; i < 256; i++) {
    const a = r() * Math.PI * 2;
    grad[i * 2] = Math.cos(a);
    grad[i * 2 + 1] = Math.sin(a);
  }
  const noise = (x: number, y: number) => {
    const xi = Math.floor(x), yi = Math.floor(y), xf = x - xi, yf = y - yi, X = xi & 255, Y = yi & 255;
    const h00 = perm[X + perm[Y]] * 2, h10 = perm[X + 1 + perm[Y]] * 2;
    const h01 = perm[X + perm[Y + 1]] * 2, h11 = perm[X + 1 + perm[Y + 1]] * 2;
    const d00 = grad[h00] * xf + grad[h00 + 1] * yf;
    const d10 = grad[h10] * (xf - 1) + grad[h10 + 1] * yf;
    const d01 = grad[h01] * xf + grad[h01 + 1] * (yf - 1);
    const d11 = grad[h11] * (xf - 1) + grad[h11 + 1] * (yf - 1);
    const u = xf * xf * xf * (xf * (xf * 6 - 15) + 10);
    const v = yf * yf * yf * (yf * (yf * 6 - 15) + 10);
    return d00 + u * (d10 - d00) + v * (d01 - d00 + u * (d11 - d01 - d10 + d00));
  };
  const fbm = (x: number, y: number, o: number) => {
    let sum = 0, amp = 0.5;
    for (let i = 0; i < o; i++) {
      sum += amp * noise(x, y);
      const nx = 1.6 * x + 1.2 * y + 7.1;
      y = -1.2 * x + 1.6 * y + 3.3;
      x = nx;
      amp *= 0.5;
    }
    return sum;
  };
  const colors = ["#05060a", "#0f1a3d", "#1e3a8a", "#4f74ff", "#d3ddff", "#161a2c", "#ff5a47"];
  const stops = colors.map((c, i) => ({
    t: i / (colors.length - 1),
    c: [parseInt(c.slice(1, 3), 16), parseInt(c.slice(3, 5), 16), parseInt(c.slice(5, 7), 16)],
  }));
  const F = new Float32Array(w * h);
  const m = Math.min(w, h);
  const ang = -0.5, ca = Math.cos(ang), sa = Math.sin(ang), sc = 0.7, warp = 3.2;
  for (let y = 0; y < h; y++) {
    for (let x = 0; x < w; x++) {
      const u = (x - w / 2) / m, v = (y - h / 2) / m;
      const px = (u * ca - v * sa) * sc + 11, py = (u * sa + v * ca) * sc + 23;
      const qx = fbm(px, py, 3), qy = fbm(px + 5.2, py + 1.3, 3);
      const rx = fbm(px + warp * qx + 1.7, py + warp * qy + 9.2, 3);
      const ry = fbm(px + warp * qx + 8.3, py + warp * qy + 2.8, 3);
      F[y * w + x] = fbm(px + warp * rx, py + warp * ry, 4);
    }
  }
  const sample = Array.from(F).sort((a, b) => a - b);
  const lo = sample[Math.floor(sample.length * 0.02)], hi = sample[Math.floor(sample.length * 0.98)];
  const k = 1 / (hi - lo || 1);
  const slope = k * m * 0.024;
  const img = ctx.createImageData(w, h);
  const px = img.data;
  for (let y = 0; y < h; y++) {
    for (let x = 0; x < w; x++) {
      const i = y * w + x;
      let t = (F[i] - lo) * k;
      t = t < 0 ? 0 : t > 1 ? 1 : t;
      let j = 1;
      while (j < stops.length - 1 && stops[j].t < t) j++;
      const a = stops[j - 1], b = stops[j];
      let f = (t - a.t) / (b.t - a.t || 1);
      f = f < 0 ? 0 : f > 1 ? 1 : f;
      f = f * f * (3 - 2 * f);
      const gx = (F[x < w - 1 ? i + 1 : i] - F[x > 0 ? i - 1 : i]) * slope;
      const gy = (F[y < h - 1 ? i + w : i] - F[y > 0 ? i - w : i]) * slope;
      const nd = (gx * 0.55 + gy * 0.65 + 0.52) / Math.sqrt(gx * gx + gy * gy + 1);
      const spec = Math.pow(nd > 0 ? nd : 0, 24) * 0.5 * 255;
      const lit = 0.82 + 0.28 * nd;
      px[i * 4] = (a.c[0] + (b.c[0] - a.c[0]) * f) * lit + spec;
      px[i * 4 + 1] = (a.c[1] + (b.c[1] - a.c[1]) * f) * lit + spec;
      px[i * 4 + 2] = (a.c[2] + (b.c[2] - a.c[2]) * f) * lit + spec;
      px[i * 4 + 3] = 255;
    }
  }
  ctx.putImageData(img, 0, 0);
}
