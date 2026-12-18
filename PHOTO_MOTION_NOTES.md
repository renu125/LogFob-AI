LOGFOB AI — PHOTO AND MOTION UPDATE

What changed
- Replaced the existing repeated/small logistics images with separate, high-resolution, photorealistic generated logistics photographs.
- Kept the existing image filenames so the existing React components and page layout continue to use the same image slots.
- Added loading="lazy" and decoding="async" to the in-page photography; login hero uses high fetch priority.
- Added slow Ken Burns-style drift to the existing wide module photos and login background, plus a very subtle light sweep on the existing wide photo containers.
- Hovering pauses the relevant photo movement. Reduced-motion preferences disable all added movement.

What did NOT change
- No navigation, page layout, cards, spacing, typography, theme, color, form or module structure was redesigned.
- These are generated illustrative photographs, not proof of a real facility, carrier, or shipment.

Files replaced in frontend/public
- hero-global-logistics.jpg
- warehouse-operations.jpg
- shipping-port.jpg
- fleet-transport.jpg
- inventory-scanning.jpg
- logistics-analytics.jpg
- login-logistics.jpg

Code changed
- frontend/src/App.tsx: descriptive alt text and image loading/decoding hints only.
- frontend/src/style.css: photo-only motion effects and reduced-motion handling.
