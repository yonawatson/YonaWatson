// /notes/new/: turns the form into a markdown file and opens GitHub's editor with it, ready to commit.
(() => {
  const cfg = JSON.parse(document.getElementById('compose-cfg').textContent);
  const form = document.getElementById('compose'), status = document.getElementById('status');
  const KEY = 'compose-draft', gh = `https://github.com/${cfg.repo}`;
  const f = name => form.elements[name];

  // keep what's typed in this browser, so closing the tab loses nothing
  const saved = JSON.parse(localStorage.getItem(KEY) || '{}');
  for (const [k, v] of Object.entries(saved)) {
    if (k === 'section') form.querySelector(`[name=section][value=${v}]`)?.click();
    else if (f(k)) f(k).value = v;
  }
  if (!f('date').value) f('date').value = new Date().toLocaleDateString('en-CA');
  const remember = () => localStorage.setItem(KEY, JSON.stringify({
    section: f('section').value, title: f('title').value, date: f('date').value,
    summary: f('summary').value, body: f('body').value }));
  form.addEventListener('input', remember);

  const slugify = s => s.toLowerCase().normalize('NFKD').replace(/[\u0300-\u036f]/g, '')
    .replace(/['’]/g, '').replace(/[^a-z0-9]+/g, '-').replace(/^-+|-+$/g, '').slice(0, 60) || 'untitled';

  form.addEventListener('submit', async e => {
    e.preventDefault();
    const section = f('section').value, title = f('title').value.trim();
    let slug = slugify(title), n = 2;
    const taken = new Set(cfg.existing.map(x => x.path));
    taken.add('content/notes/new.md').add('content/writing/new.md');  // /notes/new/ is this page; /writing/new/ points to it
    while (taken.has(`content/${section}/${slug}.md`)) slug = `${slugify(title)}-${n++}`;
    const q = s => JSON.stringify(s.replace(/\s+/g, ' ').trim());  // a JSON string is valid YAML
    const text = '---\n' + `title: ${q(title)}\n`
      + (f('date').value ? `date: ${f('date').value}\n` : '')
      + (f('summary').value.trim() ? `summary: ${q(f('summary').value)}\n` : '')
      + '---\n' + f('body').value.replace(/\r\n/g, '\n').trim() + '\n';
    const base = `${gh}/new/${cfg.branch}/content/${section}?filename=${encodeURIComponent(slug + '.md')}`;
    const full = `${base}&value=${encodeURIComponent(text)}`;
    if (full.length < 7000) {
      window.open(full, '_blank', 'noopener');
      status.textContent = `GitHub opened with content/${section}/${slug}.md filled in. Press Commit changes there.`;
    } else {  // too long for a link: hand it over through the clipboard instead
      try { await navigator.clipboard.writeText(text); } catch { status.textContent = 'Copy failed: select the text and copy it yourself.'; return; }
      window.open(base, '_blank', 'noopener');
      status.textContent = `The piece is long, so it's on your clipboard. In GitHub, click in the big box, paste (⌘V), then Commit changes.`;
    }
  });

  document.getElementById('clear').addEventListener('click', () => {
    if (!form.querySelector('[name=title]').value && !f('body').value) return;
    localStorage.removeItem(KEY); form.reset();
    f('date').value = new Date().toLocaleDateString('en-CA'); status.textContent = 'Cleared.';
  });

  const list = document.getElementById('existing');
  for (const x of cfg.existing) {
    const li = document.createElement('li'), a = document.createElement('a');
    a.href = `${gh}/edit/${cfg.branch}/${x.path}`; a.target = '_blank'; a.rel = 'noopener';
    a.textContent = x.title;
    li.append(a, ` (${x.section === 'notes' ? 'Notes' : 'Writing'})`);
    list.append(li);
  }
  if (!cfg.existing.length) list.innerHTML = '<li>Nothing yet.</li>';
})();
