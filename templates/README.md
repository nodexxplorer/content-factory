# Carousel templates

Add a design by creating `templates/carousel_<name>.html`. The file `carousel_slide.html` is the template named `slide`.
Check it with `python preview_template.py <name>` (output in `output/_preview/<name>/`, no API calls).

Page size is 1080 x 1350 px. Each slide is one full page (use `page-break-after`), and the same file is used for the PDF and the JPGs.

## Variables
`slides` (list), `pillar`, `total_slides`, `author_name`, `author_handle`, `author_tagline`, `author_avatar_uri`, `logo_uri`, `logo_light_uri`, `logo_dark_uri`

Each slide: `slide_number`, `slide_type` (cover / insight / cta), `eyebrow`, `headline`, `body`, `key_takeaway`, and `image_uri` + `image_alt` only when an image was made. Always handle the no-image case.

## Choosing which one is used
- `CAROUSEL_TEMPLATE`: a name, or `rotate` (default)
- `CAROUSEL_ROTATE_EVERY`: `day` (default), `week`, `month`, `post`
- `CAROUSEL_TEMPLATES`: optional comma list to limit or order the rotation

If a template errors, the run falls back to `slide`.
