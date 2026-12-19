# Photo quality and motion patch

This patch intentionally changes **only the existing photo assets and photo rendering behavior**. It does not redesign the app or alter its layout, theme, navigation, spacing, typography, cards, tables, authentication flow, or module structure.

## What changes

- The existing image filenames are retained so the existing React components keep their current locations and layout.
- Hero: separate 1672×941 container-port / freight-truck image.
- Warehouse and shipment sections: separate 1440×810 images.
- Login background: freight-truck image; the login form and its layout remain unchanged.
- Wide module photos gently pan/zoom over 32 seconds.
- Login background gently pans/zooms over 38 seconds.
- A faint light pass moves over wide photos every 22 seconds.
- Hovering pauses the relevant motion.
- `prefers-reduced-motion: reduce` disables the added photo animations.

## Main CSS added to `frontend/src/style.css`

```css
.wide-visual { isolation: isolate; }
.wide-visual img {
  transform: scale(1.035);
  transform-origin: center center;
  animation: logfob-photo-drift 32s ease-in-out infinite alternate;
  will-change: transform;
}
.wide-visual:hover img {
  animation-play-state: paused;
  transform: scale(1.105);
  transition: transform 1.2s ease;
}
.wide-visual::after {
  content: "";
  position: absolute;
  inset: 0;
  pointer-events: none;
  background: linear-gradient(112deg, transparent 0%, rgba(255,255,255,.06) 38%, rgba(255,255,255,.18) 50%, rgba(255,255,255,.04) 61%, transparent 100%);
  background-size: 220% 100%;
  background-position: 130% 0;
  animation: logfob-photo-sweep 22s ease-in-out infinite;
}
.auth-photo {
  transform: scale(1.035);
  transform-origin: 52% 48%;
  animation: logfob-login-photo-drift 38s ease-in-out infinite alternate;
  will-change: transform;
}
.auth-visual:hover .auth-photo { animation-play-state: paused; }
@keyframes logfob-photo-drift {
  0% { transform: scale(1.035) translate3d(-.45%,0,0); }
  100% { transform: scale(1.105) translate3d(.45%,-.35%,0); }
}
@keyframes logfob-login-photo-drift {
  0% { transform: scale(1.035) translate3d(-.35%,0,0); }
  100% { transform: scale(1.09) translate3d(.35%,-.25%,0); }
}
@keyframes logfob-photo-sweep {
  0%,18% { background-position: 130% 0; }
  68%,100% { background-position: -130% 0; }
}
@media (prefers-reduced-motion: reduce) {
  .wide-visual img, .wide-visual::after, .auth-photo {
    animation: none !important;
    transform: none !important;
    will-change: auto;
  }
}
```

## Note on image authenticity

The replacement photos are generated illustrative assets. They are intended to look photorealistic but do not depict a verified company, facility, route, carrier, or shipment.
