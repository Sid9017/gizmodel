'use strict';
const $ = id => document.getElementById(id);
const en = document.documentElement.lang === 'en';
const t = (zh, english) => en ? english : zh;
const label = sample => en ? sample.en : sample.label;
const image = (sample, rear, k) => `assets/${sample.id}-${rear ? 'rear' : 'front'}-${k}.webp`;
const sets = [samples.slice(0, 21), samples.slice(21)];
const names = en ? [['Source', 'Blender', 'Stock Hullyeah', 'Patched Hullyeah', 'Sculta + patch'], ['Sculta source', 'Stock Hullyeah', 'Patched Hullyeah']]
  : [['原始高模', 'Blender', 'Hullyeah 原版', 'Hullyeah 补丁', 'Sculta + 补丁'], ['Sculta 原件', 'Hullyeah 原版', 'Hullyeah 补丁']];
const params = new URLSearchParams(location.search);
function pick(key, count) {
  const n = Number(params.get(key));
  return Number.isInteger(n) && n >= 0 && n < count ? n : 0;
}
function tabs(id, action) {
  [...$(id).children].forEach((button, i) => button.onclick = () => action(i));
}
function pressed(id, index) {
  [...$(id).children].forEach((button, i) => button.setAttribute('aria-pressed', i === index));
}

const featured = [samples[0], samples[3], samples[8], samples[10]];
let heroIndex = pick('asset', featured.length), rear = pick('rear', 2);
$('thumbs').innerHTML = featured.map(s => `<button aria-label="${label(s)}"><img src="${image(s, false, 4)}" alt=""></button>`).join('');
function gallery() {
  const s = featured[heroIndex];
  $('hero').src = image(s, rear, 4);
  $('hero').alt = `${label(s)} · ${rear ? t('背面','Rear') : t('正面','Front')}`;
  $('rotate').textContent = rear ? t('查看正面','Front view') : t('查看背面','Rear view');
  $('hero-name').textContent = label(s);
  $('tri').textContent = `${s.tris.toLocaleString('en-US')} tris`;
  $('timing').textContent = `${s.ms} ms · 1K PBR`;
  pressed('thumbs', heroIndex);
}
tabs('thumbs', i => { heroIndex = i; gallery(); });
$('rotate').onclick = () => { rear = 1 - rear; gallery(); };
gallery();

let set = pick('set', 2), side = pick('side', 2), current = 0;
function render() {
  const s = sets[set][+$('model').value];
  if (!s.rear) side = 0;
  const back = $('angles').lastElementChild;
  back.disabled = !s.rear;
  back.title = s.rear ? t('查看背面','Rear view') : t('该模型仅采集正面','Only the front was captured');
  pressed('sets', set); pressed('angles', side);
  const errors = side ? s.rear : s.front;
  $('plates').style.setProperty('--n', names[set].length);
  $('plates').innerHTML = names[set].map((n,i) => `<button class="plate"><b>${n}</b><img width="640" height="640" src="${image(s,side,i)}" alt="${label(s)} · ${n}"><span>${i ? t('误差 ','Error ') + errors[i].toFixed(set ? 3 : 2) : t('参考原件','Reference')}</span></button>`).join('');
  $('plates').scrollLeft = 0;
  const count = s.tris.toLocaleString('en-US');
  const caption = set ? t(`${count} 个三角面。分件原件与两版合并结果同机位渲染。`, `${count} triangles. Original and merged versions use the same camera.`)
    : t(`独立流程输出 ${count} 个三角面，用时 ${s.ms} ms。`, `Independent pipeline: ${count} triangles in ${s.ms} ms. `) + (s.rear ? t('正背面均可查看。','Front and rear available.') : t('此样本只有正面。','Front only.'));
  $('caption').textContent = `${label(s)} · ${caption}`;
}
function choose(index, model = 0, angle = 0) {
  set = index; side = angle;
  $('model').innerHTML = sets[set].map((s,i) => `<option value="${i}">${label(s)}</option>`).join('');
  $('model').value = String(model); render();
}
tabs('sets', i => choose(i)); tabs('angles', i => { side = i; render(); });
$('model').onchange = render;
choose(set, pick('model', sets[set].length), side);
function zoom(index) {
  const list = names[set]; current = (index + list.length) % list.length;
  const src = $('plates').children[current].querySelector('img');
  $('large').src = src.src; $('large').alt = src.alt; $('title').textContent = src.alt;
  $('count').textContent = `${current+1} / ${list.length}`;
  if (!$('zoom').open) $('zoom').showModal();
}
$('plates').onclick = e => { const b = e.target.closest('button'); if (b) zoom([...$('plates').children].indexOf(b)); };
$('prev').onclick = () => zoom(current - 1); $('next').onclick = () => zoom(current + 1);
$('zoom').onkeydown = e => { if (e.key === 'ArrowLeft') zoom(current - 1); if (e.key === 'ArrowRight') zoom(current + 1); };
$('all').tBodies[0].innerHTML = sets[0].map((s,i) => `<tr><td><button class="link" data-id="${i}">${label(s)}</button></td>${s.front.slice(1).map(n=>`<td>${n.toFixed(2)}</td>`).join('')}<td>${s.tris}</td><td>${s.ms}</td></tr>`).join('');
$('all').onclick = e => { if (e.target.matches('button')) { choose(0, +e.target.dataset.id); $('compare').scrollIntoView(); } };
$('tower').onclick = () => { choose(1, 1); $('compare').scrollIntoView(); };
const recipes = [...document.querySelectorAll('.recipe')];
let route = pick('route', recipes.length);
function showRecipe(index) {
  route = index;
  pressed('routes', index); recipes.forEach((el,i) => el.hidden = i !== index);
}
tabs('routes', showRecipe); showRecipe(route);
for (const block of document.querySelectorAll('pre')) {
  const button = document.createElement('button'), code = block.querySelector('code');
  button.textContent = t('复制','Copy'); block.append(button);
  button.onclick = async () => {
    try { await navigator.clipboard.writeText(code.textContent); button.textContent = t('已复制','Copied'); }
    catch {
      const range = document.createRange(); range.selectNodeContents(code);
      const selection = window.getSelection(); selection.removeAllRanges(); selection.addRange(range);
      button.textContent = t('请手动复制','Copy manually');
    }
    setTimeout(() => button.textContent = t('复制','Copy'), 1800);
  };
}
for (const a of document.querySelectorAll('.language a')) {
  if (a.lang === document.documentElement.lang) a.setAttribute('aria-current','page');
  a.onclick = () => {
    const state = new URLSearchParams({ asset: heroIndex, rear, set, side, model: $('model').value, route });
    a.href = a.getAttribute('href').split('?')[0] + '?' + state + location.hash;
  };
}
