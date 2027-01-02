# Karma Group website (karma-grp.com)

The public website: Karma Group, with Mr. Nuts as the main brand, in English and Arabic (RTL).
A separate service from the ERP, on its own server. Static HTML built by a small Python
generator (standard library only, no dependencies), served by Caddy.

- `src/build.py`: home page copy (EN + AR), flavor data, settings, page template, sitemap, robots.txt, llms.txt
- `src/pages_content.py`: copy for the inner pages
- `src/site.css`, `src/fonts.css`: styles (inlined into every page); `src/site.js`: interactions and GA4 events
- `src/check.py`: checks the built pages (one h1, alt text, structured data, broken links)
- `static/assets/`: images, video, fonts (with OFL licences), copied into the output as is
- `brand/`: Karma Group logo SVGs for use outside the site
- `site/`: build output, not committed
- `FLAGS.md`: content still needed

## Commands

Run from `website/`:
```sh
python3 src/build.py            # build site/ (production)
python3 src/build.py --todo     # same, with red "content needed" tags
python3 src/check.py            # check the built pages
python3 src/build.py --preview  # review copy in site-preview/: relative links, noindex, no analytics
scripts/docker-test.sh          # build the Docker image, start it, check real pages (same as CI)
docker run --rm -p 8080:80 karma-website:test   # then browse the image at http://localhost:8080
python3 -m http.server 8411 --directory site   # preview at http://localhost:8411
```

## Deploy

- `Dockerfile`: builds and checks the pages, then a Caddy image that serves them and handles TLS.
- `Caddyfile`: www to bare domain, caching, security headers, language-matched 404 pages. Redirects
  from the old Replit URLs go here before launch.
- `docker-compose.prod.yaml`: the stack on the website droplet.
- `.github/workflows/website-ci.yml`: on PRs touching `website/`: build, check, build the image.
- `.github/workflows/website-prod-deploy.yml`: on merge to main: push `ghcr.io/albardn2/karma-website`,
  then deploy over SSH. The deploy job is off until the repo variable `WEBSITE_DEPLOY_ENABLED` is `true`
  and the secrets `WEBSITE_PROD_DROPLET_HOST` and `WEBSITE_PROD_DROPLET_PASSWORD` exist.
- The ERP's `build-dev.yml` and `prod-deploy.yml` ignore website-only changes.

## Language switching
- English lives at `/`, Arabic at `/ar/`; hreflang tags tell search engines about both.
- First visit to `/` from a browser set to Arabic goes to `/ar/` once (script `LANG_REDIRECT` in `src/build.py`).
- Pressing عربي / EN saves the choice in the browser (`mrnuts-lang`, in `src/site.js`) and it wins from then on.
- No redirect for links with `#section` or `?query`, clicks from inside the site, or crawlers.

## Pages

Six pages per language, built from `src/build.py` (home) and `src/pages_content.py` (inner pages):
`/`, `/products/coated-peanuts/`, `/products/crunchy-corn/`, `/wholesale/`, `/export/`, `/private-label/`, each mirrored under `/ar/`.
The build also writes `404.html` and `ar/404.html` (noindex), `sitemap.xml` (all pages with en/ar/x-default pairs) and `robots.txt`.
Asset URLs are root-absolute (`/assets/...`), so serve `site/` at the domain root. Fonts are self-hosted in `static/assets/fonts/` (OFL licences included).
Set `GA4_ID` in build.py to turn on Google Analytics and the WhatsApp / phone / email / copy lead events.

## llms.txt

`site/llms.txt` is a plain-text summary for AI assistants, written by `llms_txt()` in `src/build.py` on every build (approved facts only). The Caddyfile serves it as UTF-8. If a CDN such as Cloudflare is put in front, make sure it does not block AI crawlers.
