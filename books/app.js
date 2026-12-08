/* 단편선 — 서재. 같은 코드가 본문(index.html)과 미완성 서재(unfinished.html)를 함께 연다 (window.LIB_MODE로 구분). 데이터: books.js(작품) + book-stats.js(읽기·듣기 시간, 첫 문장, 장 제목 — tools/build-pages.mjs가 만듦)
   머리의 필터는 형식·장르·넓은 browseTags로 구성하고, 작품 안에서는 themes/tags 세부 태그를 보여준다.
   "작품에 대해 묻기"는 Cloudflare Worker(tools/ask-worker)를 거쳐 Gemini가 서재 작품에 대해서만 답한다. */
(() => {
  'use strict';
  // 질문 창 서버 (tools/ask-worker를 배포한 주소)
  const ASK_ENDPOINT = 'https://shelf-ask.seupjakdeul.workers.dev/ask';

  const STATS = window.BOOK_STATS || {};
  const UNFINISHED = window.LIB_MODE === 'unfinished';
  const ALL = (window.BOOKS || []).map((b) => {
    const s = STATS[b.id] || {};
    return { ...b, themes: b.themes || [], first: b.firstLine || s.firstLine || '', chapterTitles: s.chapters || [], read: s.read, listen: s.listen };
  });
  // 본문에는 완성작만, 미완성 서재에는 미완성작만
  const BOOKS = ALL.filter((b) => (b.status === 'unfinished') === UNFINISHED);
  const $ = (id) => document.getElementById(id);
  const esc = (s) => String(s).replace(/[&<>"]/g, (c) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;' }[c]));
  const store = {
    get(k) { try { return localStorage.getItem(k); } catch (e) { return null; } },
    set(k, v) { try { localStorage.setItem(k, v); } catch (e) {} }
  };
  const fmtClass = (f) => (f === '단편 시나리오' ? 'fmt-script' : f === '단편 희곡' ? 'fmt-play' : 'fmt-novel');
  const dateText = (y) => String(y || '').split('.').map((p) => p.trim()).filter(Boolean).join('. ') + (String(y || '').split('.').length > 1 ? '.' : '');

  // 리더가 남긴 진도 {chapterTitle, pageIndex, totalPages, updatedAt} — 끝 페이지에 닿으면 finishedAt
  function progress(b) {
    try {
      const p = JSON.parse(localStorage.getItem(b.key) || 'null');
      if (p && p.finishedAt) return { done: true, at: p.finishedAt };
      if (!p || !p.totalPages || !(p.pageIndex > 0)) return null;
      return { pct: Math.min(99, Math.round(((p.pageIndex + 1) / p.totalPages) * 100)), where: p.chapterTitle || '', at: p.updatedAt || 0 };
    } catch (e) { return null; }
  }

  let filter = null; // { kind: 'format'|'genre'|'browse'|'theme'|'tag', value }
  const open = new Set();

  function matches(b, f) {
    if (!f) return true;
    if (f.kind === 'format') return b.format === f.value;
    if (f.kind === 'genre') return b.genre === f.value;
    if (f.kind === 'browse') return (b.browseTags || []).includes(f.value);
    if (f.kind === 'theme') return b.themes.includes(f.value);
    return b.tags.includes(f.value);
  }
  const visible = () => BOOKS.filter((b) => matches(b, filter));

  // 머리: 작품 수·마지막 완성일, 지금 서재(형식·장르·넓은 주제 태그)
  function renderHead() {
    const latest = BOOKS.map((b) => b.year).filter(Boolean).sort().pop();
    $('libStatus').textContent = UNFINISHED ? `작품 ${BOOKS.length}편 · 아직 쓰는 중` : `작품 ${BOOKS.length}편 · 마지막 완성 ${dateText(latest)}`;
    const count = (arr) => arr.reduce((m, v) => m.set(v, (m.get(v) || 0) + 1), new Map());
    const chips = (kind, map, cls = '') => [...map.entries()].sort((a, b) => {
      return b[1] - a[1] || a[0].localeCompare(b[0], 'ko');
    })
      .map(([v, n]) => `<button class="tag ${cls}" data-filter="${kind}" data-value="${esc(v)}" aria-pressed="${!!(filter && filter.kind === kind && filter.value === v)}">${kind === 'theme' ? '#' : ''}${esc(v)}<small>${n}</small></button>`).join('');
    const formats = count(BOOKS.map((b) => b.format));
    $('shelf').innerHTML = `
      <div class="shelf-row"><span class="shelf-label">형식</span><div class="shelf-chips">${[...formats.entries()].map(([v, n]) => `<button class="tag fmt-tag ${fmtClass(v)}" data-filter="format" data-value="${esc(v)}" aria-pressed="${!!(filter && filter.kind === 'format' && filter.value === v)}">${esc(v)}<small>${n}</small></button>`).join('')}</div></div>
      <div class="shelf-row"><span class="shelf-label">장르</span><div class="shelf-chips">${chips('genre', count(BOOKS.map((b) => b.genre)))}</div></div>
      `;
  }

  function renderResume() {
    const last = BOOKS
      .map((b) => ({ b, p: progress(b) })).filter((x) => x.p && !x.p.done)
      .sort((x, y) => y.p.at - x.p.at)[0];
    $('resume').innerHTML = last ? `
      <div class="resume"><span class="mark" aria-hidden="true">❘</span><span>읽던 자리</span><b>「${esc(last.b.title)}」</b>
      <span>${esc(last.p.where)} · ${last.p.pct}%</span><a href="${last.b.url}">이어 읽기 →</a></div>` : '';
  }

  function work(b, i) {
    const isOpen = open.has(b.id);
    const pr = progress(b);
    const meta = [b.genre, `${b.chapters}장`, b.read ? `읽기 ${b.read}분` : '', b.listen ? `듣기 ${b.listen}분` : '']
      .filter(Boolean).map((m) => `<span>${esc(m)}</span>`).join('') +
      (b.drama ? '<span class="drama" title="해설과 인물마다 다른 목소리로 듣는 오디오 드라마판">드라마판</span>' : '') +
      (pr && pr.done ? '<span class="done">다 읽음</span>' : '') +
      (pr && !pr.done ? `<span class="done">${pr.pct}% 읽음</span>` : '');
    const readHref = pr && pr.done ? b.url + '?restart=1' : b.url;
    const readText = pr && pr.done ? '처음부터 다시' : pr ? '이어 읽기' : '읽기';
    return `
      <li class="work ${fmtClass(b.format)} ${isOpen ? 'open' : ''}" id="w-${b.id}">
        <div class="num" aria-hidden="true">${String(i + 1).padStart(2, '0')}</div>
        <div>
          <p class="stamp"><span class="fmt ${fmtClass(b.format)}">${esc(b.format)}</span><time>${esc(dateText(b.year))} ${b.status === 'unfinished' ? '최근 갱신' : '완성'}</time></p>
          <h3><span class="t">${esc(b.title)}</span>${b.subtitle ? `<small>${esc(b.subtitle)}</small>` : ''}</h3>
          ${b.first ? `<p class="first">${esc(b.first)}</p>` : ''}
          <p class="syn">${esc(b.synopsis)}</p>
          ${(b.browseTags || []).length ? `<div class="browse-topics" aria-label="주제">${b.browseTags.map((t) => `<button type="button" data-filter="browse" data-value="${esc(t)}" aria-pressed="${!!(filter && filter.kind === 'browse' && filter.value === t)}">${esc(t)}</button>`).join('')}</div>` : ''}
          <p class="meta">${meta}</p>
          <div class="row-actions">
            <a class="btn btn-read" href="${readHref}">${readText}</a>
            <button class="btn btn-more" data-toggle="${b.id}" aria-expanded="${isOpen}" aria-controls="m-${b.id}">${isOpen ? '접기' : '차례 보기'}</button>
          </div>
          <div class="more" id="m-${b.id}" ${isOpen ? '' : 'hidden'}>
            <div>
              <h4>차례</h4>
              <ol class="chapters">${b.chapterTitles.map((c, ci) => `<li><a href="${b.url}?ch=${ci + 1}">${esc(c)}</a></li>`).join('')}</ol>
              ${b.note ? `<h4>작가의 말</h4><p class="note">${esc(b.note)}</p>` : ''}
              <div class="tags">${[...b.themes.map((t) => ['theme', t]), ...b.tags.map((t) => ['tag', t])].map(([k, t]) => `<button data-filter="${k}" data-value="${esc(t)}" aria-pressed="${!!(filter && filter.kind === k && filter.value === t)}">#${esc(t)}</button>`).join('')}</div>
              <button class="share" data-share="${b.id}">링크 복사</button>
            </div>
          </div>
        </div>
        <img class="thumb" src="${b.cover}" alt="" width="600" height="900" loading="lazy">
      </li>`;
  }

  function render() {
    renderHead();
    renderResume();
    const list = visible();
    $('works').innerHTML = list.length ? list.map(work).join('')
      : '<li class="empty">해당하는 작품이 없어요. <button class="share" data-reset>모두 보기</button></li>';
    $('activeTag').innerHTML = filter ? `<span class="active-tag">${filter.kind === 'theme' || filter.kind === 'tag' ? '#' : ''}${esc(filter.value)} 작품만 <button data-untag aria-label="거르기 해제">✕</button></span>` : '';
    $('live').textContent = filter ? `작품 ${list.length}편` : '';
    fitTitles();
  }

  // 작품 주소 /#id — 그 작품으로 가서 펼친다
  function openFromHash() {
    const id = decodeURIComponent(location.hash.slice(1));
    const b = BOOKS.find((x) => x.id === id);
    if (!b) return;
    filter = null;
    open.add(id);
    render();
    const el = $('w-' + id);
    if (el) el.scrollIntoView({ block: 'start' });
  }

  // 사용자가 고른 색을 기억하고, 선택 전에는 기기 설정을 따른다.
  const themeQuery = window.matchMedia('(prefers-color-scheme: dark)');
  function applyTheme(theme) {
    if (theme === 'ink' || theme === 'paper') document.documentElement.setAttribute('data-theme', theme);
    else document.documentElement.removeAttribute('data-theme');
    const isInk = theme ? theme === 'ink' : themeQuery.matches;
    const themeBtn = $('themeBtn');
    if (themeBtn) {
      themeBtn.textContent = isInk ? '종이 서재' : '먹색 서재';
      themeBtn.setAttribute('aria-pressed', String(isInk));
    }
    const themeColor = $('themeColor');
    if (themeColor) themeColor.setAttribute('content', isInk ? '#111b2a' : '#c4c7c1');
  }
  const savedTheme = store.get('library_theme_v1');
  applyTheme(savedTheme === 'ink' || savedTheme === 'paper' ? savedTheme : null);
  $('themeBtn').addEventListener('click', () => {
    const isInk = document.documentElement.getAttribute('data-theme') === 'ink'
      || (!document.documentElement.hasAttribute('data-theme') && themeQuery.matches);
    const nextTheme = isInk ? 'paper' : 'ink';
    store.set('library_theme_v1', nextTheme);
    applyTheme(nextTheme);
  });
  themeQuery.addEventListener?.('change', () => {
    if (!store.get('library_theme_v1')) applyTheme(null);
  });

  // 질문 창은 완성작 기준으로 답하므로 미완성 서재에서는 숨긴다
  if (UNFINISHED) {
    document.querySelector('.ask').hidden = true;
  }

  async function copyLink(id, btn) {
    const url = location.origin + '/book/' + encodeURIComponent(id) + '.html'; // 카톡 미리보기가 뜨는 주소 → 열면 /#id로 이동
    try { await navigator.clipboard.writeText(url); btn.textContent = '복사했어요'; setTimeout(() => { btn.textContent = '링크 복사'; }, 1800); }
    catch (e) { window.prompt('이 주소를 복사하세요', url); }
  }

  document.addEventListener('click', (e) => {
    const t = e.target.closest('[data-toggle],[data-filter],[data-untag],[data-share],[data-reset]');
    if (!t) return;
    if (t.dataset.toggle) {
      const id = t.dataset.toggle;
      if (open.has(id)) open.delete(id); else open.add(id);
      render();
      const again = document.querySelector(`[data-toggle="${id}"]`);
      if (again) again.focus();
    } else if (t.dataset.filter) {
      const f = { kind: t.dataset.filter, value: t.dataset.value };
      filter = filter && filter.kind === f.kind && filter.value === f.value ? null : f;
      render();
      if (filter) window.scrollTo({ top: $('works').offsetTop - 80 });
      const un = document.querySelector('[data-untag]');
      if (un) un.focus();
    } else if (t.hasAttribute('data-untag') || t.hasAttribute('data-reset')) {
      filter = null; render();
    } else if (t.dataset.share) {
      copyLink(t.dataset.share, t);
    }
  });
  window.addEventListener('hashchange', openFromHash);
  // 리더에서 돌아오면(bfcache) 진도 다시 읽기
  window.addEventListener('pageshow', (e) => { if (e.persisted) render(); });

  // ---------- 작품에 대해 묻기 ----------
  const askBook = $('askBook');
  askBook.innerHTML = '<option value="">모든 작품</option>' + BOOKS.map((b) => `<option value="${esc(b.id)}">「${esc(b.title)}」</option>`).join('');
  const history = []; // 바로 앞 문답 몇 개 — 이어 묻기용
  let asking = false;

  // 답에서 **굵게**와 줄바꿈만 살린다 (나머지는 글자 그대로)
  const answerHtml = (text) => esc(text).replace(/\*\*([^*]+)\*\*/g, '<b>$1</b>').split(/\n{2,}/).map((p) => `<p>${p.replace(/\n/g, '<br>')}</p>`).join('');

  $('askForm').addEventListener('submit', async (e) => {
    e.preventDefault();
    const q = $('askQ').value.trim();
    if (!q || asking) return;
    asking = true;
    $('askBtn').disabled = true;
    const out = $('askA');
    out.innerHTML = `<p class="ask-q">${esc(q)}</p><p class="ask-wait">작품을 다시 읽어 보는 중…</p>`;
    try {
      const res = await fetch(ASK_ENDPOINT, {
        method: 'POST',
        headers: { 'content-type': 'application/json' },
        body: JSON.stringify({ book: askBook.value, question: q, history: history.slice(-4) })
      });
      const data = await res.json().catch(() => ({}));
      if (!res.ok) throw new Error(data.error || '지금은 답할 수 없어요. 잠시 뒤에 다시 물어봐 주세요.');
      out.innerHTML = `<p class="ask-q">${esc(q)}</p><div class="ask-text">${answerHtml(data.answer || '')}</div>`;
      history.push({ q, a: data.answer || '' });
      $('askQ').value = '';
    } catch (err) {
      out.innerHTML = `<p class="ask-q">${esc(q)}</p><p class="ask-err">${esc(err.message || '연결이 안 돼요. 잠시 뒤에 다시 물어봐 주세요.')}</p>`;
    } finally {
      asking = false;
      $('askBtn').disabled = false;
    }
  });
  $('askQ').addEventListener('keydown', (e) => {
    if (e.key === 'Enter' && !e.shiftKey && !e.isComposing) { e.preventDefault(); $('askForm').requestSubmit(); }
  });

  // 차례의 제목은 한 줄로 — 글자 크기를 줄여 들어가게 하고, 그래도 넘치면 말줄임(...)
  function fitOneLine(selector, minPx) {
    document.querySelectorAll(selector).forEach((el) => {
      el.style.fontSize = '';
      el.title = el.textContent.trim();
      let size = parseFloat(getComputedStyle(el).fontSize);
      const floor = Math.min(size, minPx);
      while (el.scrollWidth > el.clientWidth + 0.5 && size > floor) { size -= 0.5; el.style.fontSize = size + 'px'; }
    });
  }
  function fitTitles() { fitOneLine('.work h3 .t', 15); fitOneLine('.work h3 small', 11.5); fitOneLine('.chapters a', 11.5); }
  let fitTimer = null;
  window.addEventListener('resize', () => { clearTimeout(fitTimer); fitTimer = setTimeout(fitTitles, 150); });
  if (document.fonts && document.fonts.ready) document.fonts.ready.then(fitTitles);

  render();
  openFromHash();
})();
