# CreatorOS Bundled Assets & Attributions

All rendering in CreatorOS operates **100% offline with zero runtime network requests**.

## Procedural 3D Geometry (`assets/geo/`)
- **`assets/geo/catalog.json`** (and procedural world/prop geometry in `src/creatoros/cartoon_visuals.py` & `src/creatoros/style_profiles.py`)
  - **Author:** CreatorOS
  - **License:** CC0 1.0 Universal (Public Domain Dedication)
  - **Notes:** Parametric low-poly Three.js prop blueprints (`vehicle`, `server_rack`, `firewall_gate`, `thermometer`, `ruler`, `oak_tree`, `street_lamp`, `house`, `hospital`, `school`, `bank_vault`, `clock_tower`, `story_card`, etc.) and 2D procedural canvas textures.

## Style Configuration (`assets/style_profiles.json`)
- **Author:** CreatorOS
- **License:** CC0 1.0 Universal
- **Notes:** Genre palette, lighting, particle, caption, music-mood, and character archetype profiles.

## Bundled Fonts (`assets/fonts/`)
- **`Montserrat-ExtraBold.ttf`**: SIL Open Font License 1.1 (Latin display captions)
- **`NotoSansDevanagari-Bold.ttf`**: SIL Open Font License 1.1 (Devanagari Hindi captions & props)

## Embedded 3D Runtime (`src/creatoros/vendor/`)
- **Three.js** (`three.min.js`): MIT License, bundled locally so Chromium Playwright renders offline without CDN access.
