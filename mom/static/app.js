const csrf = () => document.querySelector('meta[name=csrf-token]').content;

async function api(method, url, body) {
  const opt = {method, headers: {'X-CSRFToken': csrf()}};
  if (body !== undefined) { opt.headers['Content-Type'] = 'application/json'; opt.body = JSON.stringify(body); }
  const r = await fetch(url, opt);
  let data = {};
  try { data = await r.json(); } catch (e) {}
  if (!r.ok) throw new Error(data.error || data.message || ('Request failed (' + r.status + ')'));
  return data;
}

function toast(msg, ms = 2200) {
  const t = document.getElementById('toast');
  t.textContent = msg; t.hidden = false;
  clearTimeout(toast._h); toast._h = setTimeout(() => t.hidden = true, ms);
}

const icon = (n, cls = '') => `<svg class="i ${cls}" aria-hidden="true" focusable="false"><use href="#i-${n}"/></svg>`;

// ---- scroll reveal: IntersectionObserver + scroll/hash fallback so nothing stays hidden ----
(function () {
  const els = () => [...document.querySelectorAll('.reveal:not(.in)')];
  if (!els().length) return;
  const show = el => el.classList.add('in');
  const sweep = () => { const vb = window.innerHeight * 1.02; els().forEach(el => { if (el.getBoundingClientRect().top < vb) show(el); }); };
  if ('IntersectionObserver' in window) {
    const io = new IntersectionObserver(es => es.forEach(e => { if (e.isIntersecting) { show(e.target); io.unobserve(e.target); } }), {threshold: .08, rootMargin: '0px 0px -6% 0px'});
    els().forEach(el => io.observe(el));
  }
  let raf = 0; const sched = () => { if (!raf) raf = requestAnimationFrame(() => { raf = 0; sweep(); }); };
  addEventListener('scroll', sched, {passive: true}); addEventListener('resize', sched); addEventListener('hashchange', sched);
  addEventListener('load', sweep); sweep(); setTimeout(sweep, 300);
})();

const esc = s => String(s ?? '').replace(/[&<>"']/g, c => ({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));

// ---- reminders bell -------------------------------------------------------
(function () {
  const bell = document.getElementById('bell');
  if (!bell) return;
  const n = document.getElementById('bell-n'), panel = document.getElementById('bell-panel');
  const seen = new Set(JSON.parse(sessionStorage.getItem('notified') || '[]'));
  async function load() {
    try {
      const {items} = await api('GET', '/api/reminders');
      n.hidden = !items.length; n.textContent = items.length;
      panel.innerHTML = items.length ? items.map(i => {
        const when = i.overdue ? `<span class="pill overdue">overdue ${-i.days_left}d</span>`
          : i.days_left === 0 ? '<span class="pill warn">due today</span>' : `<span class="pill">in ${i.days_left}d</span>`;
        return `<a href="/meetings/${i.meeting_id}#actions"><b>${esc(i.task.slice(0, 80))}</b><br><span class="small mut">${esc(i.assignee || 'unassigned')} · ${esc(i.meeting)}</span> ${when}</a>`;
      }).join('') : '<div class="empty small">No tasks due soon</div>';
      if ('Notification' in window && Notification.permission === 'granted') {
        items.filter(i => i.days_left <= 1 && !seen.has(i.id)).forEach(i => {
          new Notification(i.overdue ? 'Task overdue' : 'Task due soon', {body: i.task + (i.assignee ? ' — ' + i.assignee : '')});
          seen.add(i.id);
        });
        sessionStorage.setItem('notified', JSON.stringify([...seen]));
      }
    } catch (e) {}
  }
  bell.onclick = e => {
    e.stopPropagation(); panel.hidden = !panel.hidden;
    if ('Notification' in window && Notification.permission === 'default') Notification.requestPermission();
  };
  document.addEventListener('click', e => { if (!panel.contains(e.target)) panel.hidden = true; });
  load(); setInterval(load, 60000);
})();
