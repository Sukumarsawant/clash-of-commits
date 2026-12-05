# Vizzard website

Next.js 16 (App Router, React 19, TypeScript, Tailwind CSS 4) frontend for Vizzard. See the [main README](../README.md) for the whole project.

| Route | What |
|---|---|
| `/` | Landing page: what Vizzard does, how it works, the Android download (`/vizzard.apk`) and the GitHub project |
| `/war-room` | Live feed of the agent team while it plans (needs the backend running) |

```bash
npm install
npm run dev     # development server on http://localhost:3000
npm run lint
npm run build   # production build (also type-checks)
```

Set `NEXT_PUBLIC_API_URL` if the backend is not on `http://localhost:8000`.

## Notes

- **Images:** `public/` holds WebP images; the logo goes through `next/image` with alt text, and purely decorative art is hidden from assistive technology (`aria-hidden`).
- **Accessibility:** skip link, landmarks (`header`, `main`, `nav`, `footer`), visible focus rings, `aria-live` on the live feed, and `prefers-reduced-motion` support.
- **Animation:** the scroll reveal is pure CSS (scroll-driven animation) and falls back to plain content in browsers without support.
- **Font:** the display face is Lilita One (`app/font/`), the closest free match to Supercell's game lettering. Supercell's own font is proprietary and not included.
- **APK:** `python ../android/build_apk.py` rebuilds the app and copies it to `public/vizzard.apk`.
- **Hosting:** deploy `frontend/` on any Next.js host (for example Vercel with the root directory set to `frontend`). Only the War Room page needs a reachable backend.
