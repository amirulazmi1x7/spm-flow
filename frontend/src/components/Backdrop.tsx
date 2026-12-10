// The page background behind every screen: dark base, a still glow image, and a
// scrim that keeps text readable. Rendered once in App.tsx, outside <Suspense>.
//
// How /brand/glow.webp was made (reuse these steps for the animated version):
// copy the shader and startGlow() from docs/mockups/html/visuals/library.html into
// a scratch page, create the WebGL context with { preserveDrawingBuffer: true },
// size the canvas 1920×1200 at device pixel ratio 1, fix time = 8 and
// mouse = [.5, .5], draw one frame, then canvas.toDataURL("image/webp", .8).
export function Backdrop() {
  return (
    <div className="backdrop" aria-hidden="true">
      <div className="glow" />
      <div className="scrim" />
    </div>
  );
}
