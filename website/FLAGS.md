# Karma Group / Mr. Nuts site: content still needed

`python3 src/build.py --todo` shows each item as a red dashed tag on the page. Copy is in `src/build.py` and `src/pages_content.py`.

| # | Where | What I need | Now |
|---|-------|-------------|-----|
| 8 | Social | Not needed for now. Section stays hidden (SHOW_SOCIAL = False). | Hidden |
| 11 | SEO | Confirmed: the site replaces karma-grp.com. | SITE_URL = https://karma-grp.com |
| 14 | Analytics | GA4 ID G-JDQ9FDVTRC is set in build.py; lead-click events are on. EU/Canada consent choice needed before week 10. | Consent banner still open |
| 15 | Products | Official GS1 codes added for 4 peanut packs and Corn Cheese. Corn Barbecue, Ketchup and Salt have no official code yet; add to GTIN in build.py when registered. GS1 lists the corn as "Roasted Corn"; consider renaming it "Crunchy Corn" in the GS1 portal. | 5 of 8 packs have a barcode in product data |
| 16 | Company | Factory street address (optional). Delivery is all of Syria (on the site). No export documents yet; no hours or founding year needed. | Address shown as Damascus only |

Closed 2026-12-20: names are Cheese and Crunchy Corn; Arabic reviewed; exhibition details, photo permission and factory photos not needed.

Closed 2026-12-20: Karma Group logo traced to SVG from the official PNG (static/assets/karma-logo.svg; copies in brand/). Header, footer and Google company data use it. No standalone Mr. Nuts logo file exists.