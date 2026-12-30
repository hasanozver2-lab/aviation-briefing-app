# Aviation Briefing web reader

The reader is the web app served by Vercel from `public/`. The root URL and manifest start URL remain unchanged. No data migration or change to the daily pipeline is needed. Keep the new stylesheet and photography together under `public/aviation/`. The Pages exporter copies them alongside the shell, and the service worker caches them for offline reading. The mobile release script copies the full public tree. The separate SwiftUI application is unchanged.

## Checks

Run `python -m pytest -q tests/test_reader_theme.py` with the project dependencies, Playwright and Chromium. For a manual check, run `python scripts/dev_server.py 3000`. Open the root page, save a story, reload after the service worker is ready, then go offline and open Saved. After a deployment, iOS may keep the old home screen icon until the shortcut is added again.

## Photography

The carousel uses illustrative aviation photos. The feed loads available HTTPS publisher images over local fallback photos. These illustrations do not identify a particular aircraft or incident. Images below are hosted locally under the [Unsplash License](https://unsplash.com/license).

- [gate.jpg](https://images.unsplash.com/photo-1542296332-2e4473faf563)
- [wing.jpg](https://images.unsplash.com/photo-1436491865332-7a61a109cc05)
- [sky.jpg](https://images.unsplash.com/photo-1570710891163-6d3b5c47248b)
- [sunset.jpg](https://images.unsplash.com/photo-1500835556837-99ac94a94552)
- [runway.jpg](https://images.unsplash.com/photo-1556388158-158ea5ccacbd)
- [engine.jpg](https://images.unsplash.com/photo-1524592714635-d77511a4834d)
