# Maguire Lab Website

This is the website of our academic research group at Dalhousie University.

It is a Jekyll and Bootstrap website originally derived from the [Allan Lab](https://github.com/mpa139/allanlab) template (original MIT licensed copyright belongs to them!).

## Running locally

```bash
bundle install
bundle exec jekyll serve
```

Then open <http://127.0.0.1:4000>.

## Editing content

Most updates are data files, not templates:

| What | Where |
|---|---|
| News items | `_data/news.yml` (newest first) |
| Current members | `_data/team_members.yml` |
| Committee students | `_data/committees.yml` |
| Alumni | `_data/alumni.yml` |
| Publications | `_data/publist.yml` — **generated**, see below |

Team, committee and alumni entries all render through a single
`_includes/member_grid.html`, so a change to the card layout applies to all
three sections at once. Each person takes an `education:` list (any length):

```yaml
- name: Jane Bloggs
  photo: bloggsj.jpg          # in images/team/ (or images/committees/, images/team/alumni/)
  info: PhD student, started September 2026
  project: One-line description of what they work on. Markdown links work.
  email: jane.bloggs@dal.ca
  github: https://github.com/janebloggs
  education:
    - "MSc (Biology), Somewhere University"
    - "BSc (Genetics), Elsewhere University"
```

### Images

Photos are resized on the way in, not in CSS. Before committing a new one:

```bash
magick portrait.jpg -auto-orient -resize '600x600>' -strip -quality 85 images/team/bloggsj.jpg
```

Figures and carousel slides use `-resize '1600x1600>'`. The content column is
under 1000px wide, so anything larger is wasted bandwidth.

## Regenerating the publication list

`_data/publist.yml` is generated from the lab's Google Scholar profile, with
full author lists, venues and DOIs filled in from OpenAlex:

```bash
python3 scripts/update_publications.py            # rewrite _data/publist.yml
python3 scripts/update_publications.py --dry-run  # preview
python3 scripts/update_publications.py --refresh  # ignore the cached OpenAlex data
```

Requires `requests` and `pyyaml`.

Two fields in `_data/publist.yml` are safe to edit by hand and are preserved
across regeneration:

- `highlight: true` promotes a paper into the **Selected publications** section
  at the top of the page.
- `description:` adds a one-line note under a highlighted paper.

Everything else is overwritten. Run it occasionally rather than on a schedule —
Google Scholar has no API and will serve a captcha to anything that scrapes it
repeatedly. OpenAlex responses are cached in `scripts/.openalex_cache.json`
(gitignored), so reruns only hit Scholar.

## Stack notes

Bootstrap 5.3.3 is vendored at `css/bootstrap.min.css` and
`js/bootstrap.bundle.min.js` — there are no external CDN dependencies and no
jQuery. Custom styles live in `css/main.scss`. Icons are inline SVG.
