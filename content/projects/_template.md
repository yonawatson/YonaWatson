---
# Copy this file to add a project (files starting with _ are ignored).
title: Project name
when: 2027
role: What you did, or who it was with
order: 50                  # lower numbers show first
featured: false            # true puts it under "Selected work" on the homepage
summary: One or two sentences for the project card and for Google.
image: MyPhoto.jpg         # required: the card and page photo, from content/images
image_alt: What the photo shows
image_caption: Optional caption under the big photo
gallery:                   # optional extra photos at the bottom of the page
  - image: AnotherPhoto.jpg
    caption: What it shows
links:                     # optional
  - label: Code on GitHub
    url: https://github.com/yonawatson
draft: true                # remove this line to publish
---
The longer write-up that shows when someone clicks "Read more". Markdown works:

### A heading

- a list
- of things

Put photos between sections, one wide or two side by side:

[[photo: AnotherPhoto.jpg | Caption]]

[[pair: First.jpg | Caption || Second.jpg | Caption]]
