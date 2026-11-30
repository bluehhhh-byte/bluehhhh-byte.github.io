/* 습작들 — 차례로 여는 문집. 데이터: books.js(작품) + book-stats.js(읽기·듣기 시간, 첫 문장, 장 제목 — tools/build-pages.mjs가 만듦)
   무음 원칙: 소리는 리더에서만. 19 작품도 구분 없이 함께 보여 준다 */
(() => {
  'use strict';
  const STATS = window.BOOK_STATS || {};
  const BOOKS = (window.BOOKS || []).map((b) => {
    const s = STATS[b.id] || {};
    return { ...b, first: b.firstLine || s.firstLine || '', chapterTitles: s.chapters || [], read: s.read, listen: s.listen };
  });
  const $ = (id) => document.getElementById(id);
  const esc = (s) => String(s).replace(/[&<>"]/g, (c) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;' }[c]));
  const store = {
    get(k) { try { return localStorage.getItem(k); } catch (e) { return null; } },
    set(k, v) { try { localStorage.setItem(k, v); } catch (e) {} }
  };

  // 리더가 남긴 진도 {chapterTitle, pageIndex, totalPages, updatedAt} — 끝 페이지에 닿으면 finishedAt
  function progress(b) {
    try {
      const p = JSON.parse(localStorage.getItem(b.key) || 'null');
      if (p && p.finishedAt) return { done: true, at: p.finishedAt };
      if (!p || !p.totalPages || !(p.pageIndex > 0)) return null;
      return { pct: Math.min(99, Math.round(((p.pageIndex + 1) / p.totalPages) * 100)), where: p.chapterTitle || '', at: p.updatedAt || 0 };
    } catch (e) { return null; }
  }

  let query = '';
  let fast = { audio: false, format: null };
  let tag = null;
  const open = new Set();

  function visible() {
    const q = query.replace(/\s+/g, '').toLowerCase();
    return BOOKS.filter((b) => {
      if (fast.audio && !b.audio) return false;
      if (fast.format === 'novel' && b.format !== '단편소설') return false;
      if (fast.format === 'script' && b.format !== '단편 시나리오') return false;
      if (tag && !b.tags.includes(tag)) return false;
      if (q) {
        const hay = [b.title, b.subtitle, b.first, b.synopsis, b.genre, b.format, ...b.tags, ...b.chapterTitles].join(' ').replace(/\s+/g, '').toLowerCase();
        if (!hay.includes(q)) return false;
      }
      return true;
    });
  }

  function renderResume() {
    const last = BOOKS
      .map((b) => ({ b, p: progress(b) })).filter((x) => x.p && !x.p.done)
      .sort((x, y) => y.p.at - x.p.at)[0];
    $('resume').innerHTML = last ? `
      <div class="resume"><span class="mark" aria-hidden="true">❘</span><span>읽던 자리</span><b>「${esc(last.b.title)}」</b>
      <span>${esc(last.p.where)} · ${last.p.pct}%</span><a href="${last.b.url}">이어 읽기 →</a></div>` : '';
  }

  // 다 읽은 뒤 이어 읽을 한 편 — 작가가 고른 연결(books.js next)
  function nextLine(b) {
    const n = b.next && BOOKS.find((x) => x.id === b.next.id);
    if (!n) return '';
    return `<p class="next"><span>다음 한 편</span> ${esc(b.next.line)} <a href="#${n.id}">「${esc(n.title)}」 →</a></p>`;
  }

  function work(b, i) {
    const isOpen = open.has(b.id);
    const pr = progress(b);
    const meta = [b.format, b.genre, `${b.chapters}장`, b.read ? `읽기 ${b.read}분` : '', b.listen ? `듣기 ${b.listen}분` : '']
      .filter(Boolean).map((m) => `<span>${esc(m)}</span>`).join('') +
      (pr && pr.done ? '<span class="done">다 읽음</span>' : '') +
      (pr && !pr.done ? `<span class="done">${pr.pct}% 읽음</span>` : '');
    const readHref = pr && pr.done ? b.url + '?restart=1' : b.url;
    const readText = pr && pr.done ? '처음부터 다시' : pr ? '이어 읽기' : '읽기';
    return `
      <li class="work ${isOpen ? 'open' : ''}" id="w-${b.id}">
        <div class="num" aria-hidden="true">${String(i + 1).padStart(2, '0')}</div>
        <div>
          <h3>${esc(b.title)}${b.subtitle ? `<small>${esc(b.subtitle)}</small>` : ''}</h3>
          ${b.first ? `<p class="first">${esc(b.first)}</p>` : ''}
          <p class="syn">${esc(b.synopsis)}</p>
          <p class="meta">${meta}</p>
          <div class="row-actions">
            <a class="btn btn-read" href="${readHref}">${readText}</a>
            <button class="btn btn-more" data-toggle="${b.id}" aria-expanded="${isOpen}" aria-controls="m-${b.id}">${isOpen ? '접기' : '차례 보기'}</button>
          </div>
          ${pr && pr.done && !isOpen ? nextLine(b) : ''}
          <div class="more" id="m-${b.id}" ${isOpen ? '' : 'hidden'}>
            <img src="${b.cover}" alt="「${esc(b.title)}」 표지" width="600" height="900" loading="lazy">
            <div>
              <h4>차례</h4>
              <ol class="chapters">${b.chapterTitles.map((c) => `<li>${esc(c)}</li>`).join('')}</ol>
              ${b.note ? `<h4>작가의 말</h4><p class="note">${esc(b.note)}</p>` : ''}
              ${nextLine(b)}
              <div class="tags">${b.tags.map((t) => `<button data-tag="${esc(t)}" aria-pressed="${tag === t}">#${esc(t)}</button>`).join('')}</div>
              <button class="share" data-share="${b.id}">링크 복사</button>
            </div>
          </div>
        </div>
        <img class="thumb" src="${b.cover}" alt="" width="600" height="900" loading="lazy">
      </li>`;
  }

  function render() {
    renderResume();
    const list = visible();
    $('works').innerHTML = list.length ? list.map(work).join('')
      : '<li class="empty">찾는 작품이 없어요. <button class="share" data-reset>모두 보기</button></li>';
    $('activeTag').innerHTML = tag ? `<span class="active-tag">#${esc(tag)} 작품만 <button data-untag aria-label="태그 해제">✕</button></span>` : '';
    $('live').textContent = (query || tag || fast.audio || fast.format) ? `작품 ${list.length}편` : '';
  }

  // 작품 주소 /#id — 그 작품으로 가서 펼친다
  function openFromHash() {
    const id = decodeURIComponent(location.hash.slice(1));
    const b = BOOKS.find((x) => x.id === id);
    if (!b) return;
    query = ''; tag = null; fast = { audio: false, format: null };
    $('q').value = '';
    document.querySelectorAll('[data-fast]').forEach((c) => c.setAttribute('aria-pressed', 'false'));
    open.add(id);
    render();
    const el = $('w-' + id);
    if (el) el.scrollIntoView({ block: 'start' });
  }

  // 먹색 서재(밤) — 직접 고르면 기억, 안 고르면 기기 설정을 따른다
  function applyTheme(t) {
    if (t) document.documentElement.setAttribute('data-theme', t); else document.documentElement.removeAttribute('data-theme');
    const ink = t ? t === 'ink' : matchMedia('(prefers-color-scheme: dark)').matches;
    $('themeBtn').textContent = ink ? '종이 서재' : '먹색 서재';
    $('themeBtn').setAttribute('aria-pressed', String(ink));
  }
  applyTheme(store.get('library_theme_v1'));
  $('themeBtn').addEventListener('click', () => {
    const next = $('themeBtn').getAttribute('aria-pressed') === 'true' ? 'paper' : 'ink';
    store.set('library_theme_v1', next);
    applyTheme(next);
  });

  $('findBtn').addEventListener('click', () => {
    const f = $('finder');
    f.hidden = !f.hidden;
    $('findBtn').setAttribute('aria-expanded', String(!f.hidden));
    if (!f.hidden) $('q').focus();
  });
  $('q').addEventListener('input', (e) => { query = e.target.value; render(); });
  $('q').addEventListener('keydown', (e) => { if (e.key === 'Escape') { e.target.value = ''; query = ''; render(); } });

  async function copyLink(id, btn) {
    const url = location.origin + '/book/' + encodeURIComponent(id) + '.html'; // 카톡 미리보기가 뜨는 주소 → 열면 /#id로 이동
    try { await navigator.clipboard.writeText(url); btn.textContent = '복사했어요'; setTimeout(() => { btn.textContent = '링크 복사'; }, 1800); }
    catch (e) { window.prompt('이 주소를 복사하세요', url); }
  }

  document.addEventListener('click', (e) => {
    const t = e.target.closest('[data-toggle],[data-tag],[data-untag],[data-fast],[data-share],[data-reset]');
    if (!t) return;
    if (t.dataset.toggle) {
      const id = t.dataset.toggle;
      if (open.has(id)) open.delete(id); else open.add(id);
      render();
      const again = document.querySelector(`[data-toggle="${id}"]`);
      if (again) again.focus();
    } else if (t.dataset.tag) {
      tag = t.dataset.tag;
      render();
      window.scrollTo({ top: $('works').offsetTop - 80 });
      const un = document.querySelector('[data-untag]');
      if (un) un.focus();
    } else if (t.hasAttribute('data-untag')) {
      tag = null; render(); $('findBtn').focus();
    } else if (t.dataset.fast) {
      const k = t.dataset.fast;
      if (k === 'audio') fast.audio = !fast.audio; else fast.format = fast.format === k ? null : k;
      document.querySelectorAll('[data-fast]').forEach((c) =>
        c.setAttribute('aria-pressed', String(c.dataset.fast === 'audio' ? fast.audio : fast.format === c.dataset.fast)));
      render();
      t.focus();
    } else if (t.dataset.share) {
      copyLink(t.dataset.share, t);
    } else if (t.hasAttribute('data-reset')) {
      query = ''; tag = null; fast = { audio: false, format: null }; $('q').value = '';
      document.querySelectorAll('[data-fast]').forEach((c) => c.setAttribute('aria-pressed', 'false'));
      render();
    }
  });
  window.addEventListener('hashchange', openFromHash);
  // 리더에서 돌아오면(bfcache) 진도 다시 읽기
  window.addEventListener('pageshow', (e) => { if (e.persisted) render(); });

  render();
  openFromHash();
})();
