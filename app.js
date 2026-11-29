/* 습작들 — 넷플릭스식 서재. 장르 메뉴로 나눠 보기. 소리 없음(무음 원칙). 데이터는 books.js */
(() => {
  'use strict';
  const BOOKS = window.BOOKS || [];
  const GENRES = [...new Set(BOOKS.map((b) => b.genre))];
  const $ = (id) => document.getElementById(id);
  const esc = (s) => String(s).replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;').replace(/"/g, '&quot;');
  let current = '전체';

  // Each reader saves {chapterTitle, pageIndex, totalPages, updatedAt} under its own key on this same origin
  function progress(b) {
    try {
      const p = JSON.parse(localStorage.getItem(b.key) || 'null');
      // 리더가 마지막 '끝' 페이지에 닿으면 finishedAt을 남긴다. 다시 읽기 시작하면 리더가 지운다
      if (p && p.finishedAt) return { done: true, pct: 100, where: '다 읽음', at: p.finishedAt };
      if (!p || !p.totalPages || !(p.pageIndex > 0)) return null;
      return { pct: Math.min(100, Math.round(((p.pageIndex + 1) / p.totalPages) * 100)), where: p.chapterTitle || '', at: p.updatedAt || 0 };
    } catch (e) { return null; }
  }

  const banner = (b) => `<span class="banner ${b.format.includes('시나리오') ? 'is-script' : 'is-novel'}">${esc(b.format)}</span>` +
    (b.adult ? '<span class="age19" title="19세 이상">19</span>' : '');
  const meta = (b) => [b.genre, b.format, `${b.chapters}장`, b.audio ? '오디오북' : '', b.year].filter(Boolean).map(esc).join('<i>·</i>');
  const shown = () => (current === '전체' ? BOOKS : BOOKS.filter((b) => b.genre === current));

  function readButtons(b) {
    const pr = progress(b);
    if (pr && pr.done) return `<a class="btn btn-play" href="${b.url}?restart=1">↺ 처음부터 다시</a><span class="hint">다 읽음</span>`;
    return `<a class="btn btn-play" href="${b.url}">▶ ${pr ? '이어 읽기' : '읽기'}</a>` +
      (pr ? `<span class="hint">${esc(pr.where)} · ${pr.pct}%</span>` : '');
  }

  function renderMenu() {
    $('menu').innerHTML = ['전체', ...GENRES].map((g) =>
      `<button class="chip ${g === current ? 'on' : ''}" data-genre="${esc(g)}" aria-pressed="${g === current}">${esc(g)}</button>`).join('');
  }

  function renderHero() {
    const b = shown()[0];
    if (!b) { $('hero').innerHTML = ''; return; }
    $('hero').innerHTML = `
      <div class="hero-bg" style="background-image:url('${b.cover}')"></div>
      <div class="hero-inner">
        <button class="hero-poster" data-book="${b.id}" aria-label="${esc(b.title)} 정보">
          <img src="${b.cover}" alt="" width="600" height="900">${banner(b)}
        </button>
        <div class="hero-text">
          <p class="kicker">${current === '전체' ? '새로 펴냄' : esc(b.genre)}</p>
          <h1 class="hero-title">${esc(b.title)}</h1>
          ${b.subtitle ? `<p class="hero-sub">${esc(b.subtitle)}</p>` : ''}
          <p class="meta">${meta(b)}</p>
          <p class="hero-syn">${esc(b.synopsis)}</p>
          <div class="actions">${readButtons(b)}<button class="btn btn-info" data-book="${b.id}">ⓘ 정보</button></div>
        </div>
      </div>`;
  }

  const card = (b) => `
    <button class="card" data-book="${b.id}" aria-label="${esc(b.title)} — ${esc(b.genre)}, ${esc(b.format)}">
      <img src="${b.cover}" alt="" loading="lazy" width="600" height="900">
      ${banner(b)}
      ${(progress(b) || {}).done ? '<span class="done-badge">다 읽음</span>' : ''}
    </button>`;

  function continueCards(list) {
    return list.map((b) => ({ b, pr: progress(b) })).filter((x) => x.pr && !x.pr.done).sort((x, y) => y.pr.at - x.pr.at).map(({ b, pr }) => `
      <a class="card card-cont" href="${b.url}" aria-label="${esc(b.title)} 이어 읽기, ${pr.pct}%">
        <img src="${b.cover}" alt="" loading="lazy" width="600" height="900">
        ${banner(b)}
        <span class="cont-info"><b>${esc(b.title)}</b>${esc(pr.where)}</span>
        <span class="bar"><i style="width:${pr.pct}%"></i></span>
      </a>`);
  }

  function renderRows() {
    const list = shown();
    const genres = current === '전체' ? GENRES : [current];
    const done = list.filter((b) => (progress(b) || {}).done).map(card);
    const rows = [['이어 읽기', continueCards(list)], ...genres.map((g) => [g, list.filter((b) => b.genre === g).map(card)]), ['다 읽은 작품', done]];
    $('rows').innerHTML = rows.filter(([, c]) => c.length).map(([t, c]) =>
      `<section class="row"><h2>${esc(t)}</h2><div class="track">${c.join('')}</div></section>`).join('');
  }

  function render() { renderMenu(); renderHero(); renderRows(); }

  function openSheet(id) {
    const b = BOOKS.find((x) => x.id === id);
    if (!b) return;
    $('sheetPanel').innerHTML = `
      <button class="sheet-x" data-close aria-label="닫기">✕</button>
      <div class="sheet-head">
        <div class="sheet-poster"><img src="${b.cover}" alt="" width="600" height="900">${banner(b)}</div>
        <div>
          <p class="kicker">${esc(b.genre)}</p>
          <h2 id="sheetTitle" class="sheet-title">${esc(b.title)}</h2>
          ${b.subtitle ? `<p class="hero-sub">${esc(b.subtitle)}</p>` : ''}
          <p class="meta">${meta(b)}</p>
          <div class="actions">${readButtons(b)}</div>
        </div>
      </div>
      <p class="sheet-syn">${esc(b.synopsis)}</p>
      <p class="tags">${b.tags.map((t) => `<span>${esc(t)}</span>`).join('')}</p>
      <p class="share"><button class="btn btn-ghost btn-share" data-share="${b.id}">🔗 링크 복사</button><span class="share-msg" role="status" aria-live="polite"></span></p>`;
    $('sheet').classList.remove('hidden');
    document.body.classList.add('noscroll');
    $('sheetPanel').querySelector('.sheet-x').focus();
    // 작품 주소: /#id — 공유하면 그 작품 정보 창이 바로 열린다. 뒤로 가기로 닫힘
    if (location.hash !== '#' + id) { history.pushState({ sheet: id }, '', '#' + id); pushed = true; }
  }

  let pushed = false;
  function hideSheet() {
    $('sheet').classList.add('hidden');
    document.body.classList.remove('noscroll');
  }
  function closeSheet() {
    if ($('sheet').classList.contains('hidden')) return;
    hideSheet();
    if (pushed) { pushed = false; history.back(); }
    else if (location.hash) history.replaceState(null, '', location.pathname + location.search);
  }
  window.addEventListener('popstate', () => {
    pushed = false;
    const id = decodeURIComponent(location.hash.slice(1));
    if (id && BOOKS.some((b) => b.id === id)) openSheet(id); else hideSheet();
  });

  async function copyLink(id, btn) {
    const url = location.origin + location.pathname + '#' + id;
    const msg = btn.parentNode.querySelector('.share-msg');
    try { await navigator.clipboard.writeText(url); msg.textContent = '복사했어요'; }
    catch (e) { window.prompt('이 주소를 복사하세요', url); }
    setTimeout(() => { msg.textContent = ''; }, 2000);
  }

  document.addEventListener('click', (e) => {
    const t = e.target.closest('[data-book],[data-close],[data-genre],[data-share]');
    if (!t) return;
    if (t.hasAttribute('data-share')) { copyLink(t.getAttribute('data-share'), t); return; }
    if (t.hasAttribute('data-genre')) { current = t.getAttribute('data-genre'); render(); window.scrollTo({ top: 0 }); }
    else if (t.hasAttribute('data-close')) closeSheet();
    else openSheet(t.getAttribute('data-book'));
  });
  document.addEventListener('keydown', (e) => { if (e.key === 'Escape') closeSheet(); });
  // Coming back from a reader (bfcache) → refresh progress
  window.addEventListener('pageshow', render);

  render();
  // 링크로 상세 열기: /#naranhi
  if (location.hash.length > 1) openSheet(decodeURIComponent(location.hash.slice(1))); // 공유 주소로 들어옴: 닫으면 주소만 지움
})();
