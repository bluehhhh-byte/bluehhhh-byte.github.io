// 사용: node tools/check-books.mjs
// 온라인 확인: node tools/check-books.mjs --online
// 실패한 작품은 한국어 오류를 출력하고 종료 코드 1을 반환합니다.
import fs from 'node:fs';
import path from 'node:path';
import vm from 'node:vm';
import { fileURLToPath } from 'node:url';

const root = path.resolve(path.dirname(fileURLToPath(import.meta.url)), '..');
const lib = path.join(root, 'books'); // 서재 본체 폴더
const booksPath = path.join(lib, 'books.js');
const online = process.argv.includes('--online');
const errors = [];
const warnings = [];
const seen = { id: new Map(), key: new Map(), url: new Map() };
const required = ['id', 'title', 'genre', 'format', 'chapters', 'audio', 'year', 'url', 'cover', 'key', 'tags', 'synopsis'];

function issue(list, i, message) { list.push(`  ${i + 1}번 작품: ${message}`); }
function duplicateCheck(field, value, i) {
  if (typeof value !== 'string' || !value) return;
  if (seen[field].has(value)) {
    issue(errors, i, `중복 ${field}: ${value} (다른 작품과 겹침)`);
    issue(errors, seen[field].get(value), `중복 ${field}: ${value} (다른 작품과 겹침)`);
  } else seen[field].set(value, i);
}

let books;
try {
  const source = fs.readFileSync(booksPath, 'utf8');
  const sandbox = Object.create(null);
  sandbox.window = Object.create(null);
  vm.runInNewContext(source, sandbox, { timeout: 1000, filename: 'books.js' });
  books = sandbox.window.BOOKS;
  if (!Array.isArray(books)) throw new Error('window.BOOKS가 배열이 아닙니다.');
} catch (e) {
  console.error(`books.js 읽기 실패: ${e.message}`);
  process.exit(1);
}

if (books.length === 0) console.error('작품 목록이 비어 있습니다.');
for (const [i, book] of books.entries()) {
  const start = errors.length;
  if (!book || typeof book !== 'object' || Array.isArray(book)) {
    issue(errors, i, '작품 정보가 객체가 아닙니다.');
  } else {
    for (const field of required) if (!(field in book)) issue(errors, i, `필수 필드 누락: ${field}`);
    for (const field of ['id', 'title', 'genre', 'year']) if (field in book && (typeof book[field] !== 'string' || !book[field].trim())) issue(errors, i, `${field}는 비어 있지 않은 문자열이어야 합니다.`);
    if ('format' in book && !['단편소설', '단편 시나리오'].includes(book.format)) issue(errors, i, "format은 '단편소설' 또는 '단편 시나리오'여야 합니다.");
    if ('chapters' in book && (!Number.isInteger(book.chapters) || book.chapters <= 0)) issue(errors, i, 'chapters는 양의 정수여야 합니다.');
    if ('audio' in book && typeof book.audio !== 'boolean') issue(errors, i, 'audio는 boolean이어야 합니다.');
    if ('url' in book && (typeof book.url !== 'string' || !book.url.startsWith('/') || !book.url.endsWith('/'))) issue(errors, i, "url은 '/'로 시작하고 끝나야 합니다.");
    if ('cover' in book) {
      if (typeof book.cover !== 'string' || !book.cover.startsWith('covers/') || path.isAbsolute(book.cover) || book.cover.split(/[\\/]/).includes('..')) issue(errors, i, 'cover는 covers/ 아래 경로여야 합니다.');
      else if (!fs.existsSync(path.join(lib, book.cover)) || !fs.statSync(path.join(lib, book.cover)).isFile()) issue(errors, i, `표지 파일이 없습니다: ${book.cover}`);
    }
    if ('key' in book && (typeof book.key !== 'string' || !book.key.endsWith('_progress_v1'))) issue(errors, i, "key는 '_progress_v1'로 끝나야 합니다.");
    if ('tags' in book && (!Array.isArray(book.tags) || book.tags.some(tag => typeof tag !== 'string'))) issue(errors, i, 'tags는 문자열 배열이어야 합니다.');
    if ('synopsis' in book && (typeof book.synopsis !== 'string' || !book.synopsis.trim())) issue(errors, i, 'synopsis는 비어 있지 않은 문자열이어야 합니다.');
    if ('subtitle' in book && typeof book.subtitle !== 'string') issue(errors, i, 'subtitle은 문자열이어야 합니다.');
    if ('adult' in book && typeof book.adult !== 'boolean') issue(errors, i, 'adult는 boolean이어야 합니다.');
    if ('note' in book && (typeof book.note !== 'string' || !book.note.trim())) issue(errors, i, 'note(작가의 말)는 비어 있지 않은 문자열이어야 합니다.');
    if ('next' in book && !(book.next && typeof book.next.id === 'string' && books.some((b) => b.id === book.next.id) && book.next.id !== book.id && typeof book.next.line === 'string')) issue(errors, i, 'next는 { id: 다른 작품 id, line: 문구 } 형식이어야 합니다.');
    for (const field of ['id', 'key', 'url']) if (field in book) duplicateCheck(field, book[field], i);
    if (book.audio === true && Array.isArray(book.tags) && !book.tags.includes('오디오북')) issue(warnings, i, "audio가 true인 작품의 tags에 '오디오북'을 권장합니다.");
  }
  if (errors.length === start) console.log(`✓ ${book?.title ?? `${i + 1}번 작품`}${warnings.some(w => w.startsWith(`  ${i + 1}번 작품:`)) ? ' (경고)' : ''}`);
  else console.log(`✗ ${book?.title ?? `${i + 1}번 작품`}`);
  for (const line of errors.slice(start)) console.log(line);
  for (const line of warnings.filter(w => w.startsWith(`  ${i + 1}번 작품:`))) console.log(line);
}

if (books.length === 0) errors.push('작품 목록이 비어 있습니다.');
if (online) {
  for (const [i, book] of books.entries()) {
    if (typeof book?.url !== 'string' || !book.url.startsWith('/')) continue;
    const checks = [[`${book.url}`, '작품 주소']];
    if (book.audio === true) checks.push([`${book.url}audio/m/cues.json`, '오디오 큐 파일']);
    for (const [suffix, label] of checks) {
      try {
        const response = await fetch(`https://bluehhhh-byte.github.io${suffix}`, { signal: AbortSignal.timeout(15000) });
        if (response.status !== 200) issue(errors, i, `${label} HTTP ${response.status}: ${suffix}`);
      } catch (e) { issue(errors, i, `${label} 확인 실패: ${suffix} (${e.message})`); }
    }
  }
}
if (online) for (const line of errors.filter(line => line.includes('HTTP ') || line.includes('확인 실패:'))) console.log(line);
if (errors.length) process.exitCode = 1;
