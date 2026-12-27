# yonawatson.com

A small multi-page site with the same look as the original: home, Projects, Writing, Notes (each with its own
"Read more" page), Art and Practices. You write content in plain text files, and `build.py` turns
them into static pages and resized images for GitHub Pages.

## Edit or add things

Everything you'd normally change is in `content/`:

| To change…                          | Edit                                     |
|-------------------------------------|------------------------------------------|
| Name, links, Google text            | `content/site.yml`                       |
| Text under your photo on the home page | `content/home.md`                     |
| Writing ("Why I Made This"…)        | `content/writing/<name>.md`             |
| Notes (creative writing)            | `content/notes/<name>.md`               |
| Photography                         | `content/photography.yml`               |
| Work experience                     | `content/experience.yml`                 |
| A project and its "Read more" page  | `content/projects/<name>.md`             |
| Art                                 | `content/art.yml`                        |
| Practices                           | `content/practices/<name>.md`            |
| Images                              | drop the original into `content/images/` |

- **New project:** copy `content/projects/_template.md`, give it a photo (`image:`), a short
  `summary:` for the card, and write the longer story below the `---`. Add `gallery:` photos at the end, or put photos between sections with
  `[[photo: File.jpg | caption]]` or `[[pair: A.jpg | caption || B.jpg | caption]]`. `featured: true` puts it under "Selected work" on the homepage.
- **Writing from the website:** go to yonawatson.com/notes/new/ (the Notes page links to it as "Add a note";
  search engines are told to skip it). Pick Notes or Writing, write, and press Save to GitHub: GitHub opens with
  the file filled in, you press Commit changes, and `.github/workflows/build.yml` rebuilds the site within a
  couple of minutes. The same page links to GitHub's editor for anything already up. Only people with
  write access to the repo can commit. Text only: add photos from your computer, so they get cleaned first.
- **New practice:** copy `content/practices/_template.md`.
- **New art piece:** put the photo in `content/images/` and add a few lines to `content/art.yml`.
- **Drafts:** anything with `draft: true` shows only in the local preview, never on the live site.
  Two practices are waiting as drafts.

Images can be full-size phone photos; the build rotates them, resizes them and makes WebP and JPEG copies.

## Preview and build

```
pip3 install markdown pyyaml pillow   # once
python3 build.py serve                # preview with drafts at http://localhost:8000, rebuilds on save
python3 build.py                      # build the real site into this folder before committing
```

## Layout

- `content/`: what you edit
- `src/`: page template and stylesheet
- `build.py`: the builder
- Generated, don't edit by hand: `index.html`, `about/`, `experience/`, `projects/`, `art/`, `practices/`, `img/`,
  `style.css`, `404.html`, `sitemap.xml`, `robots.txt`, `favicon.svg`, and `about.html` /
  `projects.html` / `art.html` (redirects so old links keep working)
- `_preview/`: local preview output (not committed)
