# Static Site Patterns

Loaded from the `new-site` skill. Applies to static (Apache) sites only.

## Page Structure (Landscape/Image-Based Sites)

### Layout CSS (Core)

All landscape-based sites share this base `layout.css`:

```css
* {
    margin: 0;
    padding: 0;
    box-sizing: border-box;
    overflow: hidden;
    -webkit-touch-callout: none;
    -webkit-user-select: none;
    -moz-user-select: none;
    -ms-user-select: none;
    user-select: none;
}

.image-container {
    position: relative;
    width: 100vw;
    height: 100vh;
    display: flex;
    justify-content: center;
    align-items: center;
    overflow: hidden;
}

@media (min-aspect-ratio: 1.9) {
    .image-container {
        height: 100dvh;
    }
}

.image-container img {
    max-width: 100%;
    max-height: 100%;
    object-fit: contain;
}

.link {
    position: absolute;
    background: rgba(255, 255, 255, 0.0);
    cursor: pointer;
}
```

### Content Page Template

```html
<!DOCTYPE html>
<html lang="en">
<head>
    <meta charset="UTF-8">
    <meta name="viewport" content="width=device-width, initial-scale=1.0">
    <meta name="description" content="<description>"/>
    <meta name="author" content="Outside Worx"/>
    <meta name="robots" content="index, follow">
    <title><Site Name></title>
    <link rel="icon" type="image/x-icon" href="favicon.ico"/>
    <link rel="stylesheet" href="style/layout.css">
</head>
<body>
<div class="image-container">
    <img id="main-image" src="img/<background>.webp" alt="">
    <!-- Navigation links positioned over the background -->
    <a href="<target>.html" class="link" id="<name>"></a>
</div>
<script src="script/navigation/menu.js"></script>
</body>
</html>
```

### Background Color

Set `<body style="background-color: <color>">` to match the dominant color of the background image. This prevents white flash during load and fills letterboxing on ultra-wide screens.

Alternatively, use `body` background in a separate CSS file (e.g., `colors-<page>.css`):

```css
html, body {
    height: 100%;
    width: 100%;
    background-color: <color>;
    display: flex;
    justify-content: center;
    align-items: center;
}
```

## Navigation (Hotspot Positioning)

**Only applies to Pattern A (landscape/image-based) sites.**

Sites built entirely around full-bleed background images use invisible positioned `<a>` elements overlaid on the image as navigation. Standard sites (Pattern B and C) use regular HTML links, buttons, or nav elements — no hotspot positioning needed.

### menu.js Template

```javascript
function positionLinks() {
    const img = document.getElementById("main-image");

    const imgNaturalWidth = 1920;
    const imgNaturalHeight = 1080;
    const navigation = [
        {element: document.getElementById("<id>"), x: <X>, y: <Y>, width: <W>}
    ];

    const imgContainer = img.parentElement;
    const containerRect = imgContainer.getBoundingClientRect();

    const scale = Math.min(containerRect.width / imgNaturalWidth, containerRect.height / imgNaturalHeight);

    const displayedWidth = imgNaturalWidth * scale;
    const displayedHeight = imgNaturalHeight * scale;

    const offsetX = (containerRect.width - displayedWidth) / 2;
    const offsetY = (containerRect.height - displayedHeight) / 2;

    navigation.forEach(hs => {
        hs.element.style.left = `${offsetX + hs.x * scale}px`;
        hs.element.style.top = `${offsetY + hs.y * scale}px`;
        hs.element.style.width = `${(hs.width || 200) * scale}px`;
        hs.element.style.height = `${(hs.height || 200) * scale}px`;
    });
}

window.addEventListener("resize", positionLinks);
window.addEventListener("load", positionLinks);
```

- Coordinates are absolute pixel positions on the 1920×1080 source image
- Multiple navigation scripts can coexist (e.g., `menu.js` for main nav, `navigation.js` for back/forward)
- Each page gets its own navigation config (different hotspot positions)

## Orientation Script

### landscape.js Template

```javascript
function checkOrientation() {
    if (window.innerWidth > window.innerHeight) {
        window.location.href = "<content-page>";
    } else {
        document.getElementById("flipImgId").src = "img/flip.webp"
    }
}

window.addEventListener("load", checkOrientation);
window.addEventListener("resize", checkOrientation);
```

The redirect target is the main content page (e.g., `home.html`, `pages/home.html`).

## API Fetch Pattern (Sites with Backend)

Sites that call the API use jQuery `$.ajax`:

### Paginated Gallery Fetch

```javascript
function loadImages(category) {
    const urlParams = new URLSearchParams(window.location.search);
    const offset = Number(urlParams.get("offset") || 0);
    $.ajax({
        url: `/api/cache/<site-name>?category=${category}&offset=${offset}`,
        method: 'GET',
        success: function (response) {
            if (response && Array.isArray(response)) {
                if (response.length === 0 && offset !== 0) {
                    window.history.go(-1);
                }
                response.forEach((item, index) => {
                    // Populate DOM elements with response data
                });
                // Remove unused placeholder elements
            }
        },
        error: function (error) {
            console.error('Error fetching images:', error);
        }
    });
}
```

### Simple List Fetch (No Pagination)

```javascript
function loadItems() {
    $.ajax({
        url: "/api/<site-name>",
        method: "GET",
        success: function(items) {
            const container = $("#<container-id>");
            container.empty();
            items.forEach(item => {
                // Build and append DOM elements
            });
        },
        error: function(xhr, status, error) {
            console.error("Error loading items:", status, error);
        }
    });
}
$(document).ready(loadItems);
```

### Conventions

- jQuery (`$.ajax`) for all API calls — loaded from CDN
- Relative URLs (`/api/...`) — Apache proxy handles routing
- Empty response with non-zero offset → `window.history.go(-1)` (navigate back)
- Remove unused placeholder elements from DOM (don't just hide them)
- `console.error` on failure (no user-facing error UI unless the site has a callback modal)

## Script Directory Structure

```
script/
├── fetch/              # API calls (only for sites with backend)
│   └── images.js       # Or categories.js, details.js, callback.js
├── navigation/         # Hotspot positioning
│   ├── menu.js         # Main page navigation
│   └── navigation.js   # Sub-page back/forward
├── orientation/        # Device/viewport handling
│   ├── landscape.js    # Landscape gate
│   └── mobile.js       # Mobile size adjustments
└── effect/             # Optional visual effects
    └── <effect>.js     # Site-specific (e.g., lightning.js, mousedown.js)
```

Not all directories are needed — only include what the site uses.

## Image Assets

### Format

- Background images: `.webp`, 1920×1080 pixels (landscape)
- Flip image: `img/flip.webp` (portrait-mode instruction, shared design)
- Logos/icons: `.webp` or `.png`
- Favicon: `.ico` format at repo root

### Naming

- Backgrounds: descriptive name (`background_0.webp`, `art.webp`, `home.webp`)
- Numbered variants: `_0`, `_1` suffix for states (default vs. active)
- Per-page backgrounds: named after the page they serve

### Size Budget

Background images are typically 75KB–425KB each (webp compression). Favicons range 15KB–190KB.
