/* HMNews' one script, enhancement only: every page works with it off.
 *
 * 1. dialog.confirm: an element with id `<dialog id>-open` (a real link to the confirmation
 *    page) opens the dialog instead; `<id>-close` closes it. One loop, so a new confirmation
 *    needs no new JavaScript (hmkit blocks/ui.md "Confirm dialog").
 * 2. Pressed and busy: a submitted form marks its submitter aria-busy and disables it after the
 *    event, so the press shows and cannot repeat; pageshow clears it when the browser restores
 *    the page from its back cache. The empty touchstart listener makes :active apply on iOS.
 * 3. On a wide window a topic opens beside the list: the Topic page's own <main> in a second column. Its forms
 *    and links are the page's, so everything in it works as there. Without this script the link opens the page.
 * 4. The Topic page's Share menu (web.share_menu), `<details class="share" hidden>`: shown here, with
 *    what this browser can do. *Share…* where `navigator.share` exists, else *Copy link*; *Send to an hm
 *    app…* once `<hm-bar>` has found HMC (`bar.live`; the bar signals nothing else), as a real multipart
 *    form post to /_hmc/share, never fetch(): HMC answers with its send table, a page. The topic's file is
 *    fetched when the menu opens, so the send is a second tap with the bytes in hand (hmkit
 *    blocks/mobile.md, "Sharing a file from a page").
 * 5. About: the version read again, no-store, from the unauthenticated version route (healthz), and
 *    whether this is the installed copy or a tab (hmkit design/webapp.md §7c).
 * 6. The strip of threads (web.strip): a sideways swipe over the page follows the next or the previous
 *    one's link. Not from the screen's edge, where iOS's own Back
 *    starts, and not over something that scrolls or takes typing.
 * 7. The thread form (web.thread_form): what the words find is asked again a moment after the last key.
 *    The Show matches button does the same without this script.
 */
document.querySelectorAll('dialog.confirm').forEach(function (d) {
  var open = document.getElementById(d.id + '-open');
  var close = document.getElementById(d.id + '-close');
  if (open && d.showModal) open.addEventListener('click', function (e) { e.preventDefault(); d.showModal(); });
  if (close) close.addEventListener('click', function (e) { if (d.open) { e.preventDefault(); d.close(); } });
});
document.addEventListener('submit', function (e) {
  var b = e.submitter;
  if (!b || (e.target.method || '').toLowerCase() === 'dialog') return;
  b.setAttribute('aria-busy', 'true');
  setTimeout(function () { b.disabled = true; });
});
window.addEventListener('pageshow', function () {
  document.querySelectorAll('[aria-busy="true"]').forEach(function (b) { b.removeAttribute('aria-busy'); b.disabled = false; });
});
document.addEventListener('touchstart', function () {}, { passive: true });
(function () {
  var wide = window.matchMedia('(min-width:1000px)'), pane = null, open = null;
  function shut() { if (pane) pane.remove(); if (open) open.classList.remove('open'); pane = open = null; document.body.classList.remove('beside'); }
  document.addEventListener('click', function (e) {
    var a = e.target.closest('a.topic-link'), story = a && a.closest('.story');
    if (!story || !wide.matches || !document.body.classList.contains('news') || a.closest('.pane') || e.metaKey || e.ctrlKey || e.shiftKey) return;
    e.preventDefault();
    fetch(a.href, {credentials: 'same-origin'}).then(function (r) { if (!r.ok) throw new Error(r.status); return r.text(); }).then(function (html) {
      var got = new DOMParser().parseFromString(html, 'text/html').querySelector('main'), main = document.querySelector('main');
      if (!got) throw new Error('no page');
      if (!pane) {   // the list becomes one column of two
        var list = document.createElement('div');
        list.append.apply(list, main.childNodes);
        main.appendChild(list);
        document.body.classList.add('beside');
      } else pane.remove();
      if (open) open.classList.remove('open');
      open = story; story.classList.add('open');
      pane = document.createElement('aside');
      pane.className = 'pane'; pane.tabIndex = -1;
      pane.append.apply(pane, got.childNodes);
      main.appendChild(pane); pane.focus({preventScroll: true});
      document.dispatchEvent(new CustomEvent('hm:pane', {detail: {pane: pane}}));
    }).catch(function () { location.href = a.href; });
  });
  document.addEventListener('keydown', function (e) { if (e.key === 'Escape' && pane) shut(); });
  document.addEventListener('hm:page', function () { pane = open = null; document.body.classList.remove('beside'); });
})();
(function () {
  var version = document.getElementById('about-version');
  if (version) {
    var mode = document.getElementById('about-mode');
    var standalone = (window.matchMedia && window.matchMedia('(display-mode: standalone)').matches) || navigator.standalone;
    if (standalone) mode.textContent = mode.dataset.installed;
    fetch(version.dataset.health, {cache: 'no-store'}).then(function (r) { return r.json(); }).then(function (j) {
      if (j && j.version) version.textContent = j.version;
    }).catch(function () {});
  }
  function sharing(share) {
    if (!share) return;
    var items = {};
    share.querySelectorAll('[data-share]').forEach(function (b) { items[b.dataset.share] = b; });
    var note = share.querySelector('[data-share-state]');
    var file = null;
    share.hidden = false;
    share.addEventListener('toggle', function () {
      share.querySelector('summary').setAttribute('aria-expanded', share.open ? 'true' : 'false');
      if (share.open && !file) fetch(share.dataset.news, {credentials: 'same-origin'}).then(function (r) {
        if (!r.ok) throw new Error(r.status);
        return r.blob();
      }).then(function (blob) {
        file = new File([blob], 'topic.json', {type: 'application/vnd.hm.news+json'});
        if (items.hmc && items.hmc.dataset.found) items.hmc.disabled = false;
      }).catch(function () { note.textContent = share.dataset.failed; });
    });
    document.addEventListener('pointerdown', function (e) { if (share.open && !share.contains(e.target)) share.open = false; }, true);
    document.addEventListener('keydown', function (e) {
      if (e.key === 'Escape' && share.open) { share.open = false; share.querySelector('summary').focus(); }
    });
    if (navigator.share) {
      items.native.hidden = false;
      items.native.addEventListener('click', function () {
        navigator.share({title: share.dataset.title, text: share.dataset.text, url: location.href})
          .then(function () { share.open = false; }, function () {});   // closing the sheet is no failure
      });
    } else if (navigator.clipboard && navigator.clipboard.writeText) {
      items.copy.hidden = false;
      items.copy.addEventListener('click', function () {
        navigator.clipboard.writeText(location.href).then(function () { note.textContent = share.dataset.copied; });
      });
    }
    items.hmc.addEventListener('click', function () {
      if (!file) return;
      var form = document.createElement('form');
      form.method = 'post';
      form.enctype = 'multipart/form-data';
      form.action = '/_hmc/share';
      form.hidden = true;
      var input = document.createElement('input');
      input.type = 'file';
      input.name = 'file';
      var dt = new DataTransfer();
      dt.items.add(file);
      input.files = dt.files;
      form.appendChild(input);
      document.body.appendChild(form);
      form.submit();
    });
    // <hm-bar> draws only where HMC answers and sets `live` then; wait for it, for a while.
    var bar = document.querySelector('hm-bar'), tries = 0;
    var look = setInterval(function () {
      if (bar && bar.live) {
        clearInterval(look);
        items.hmc.hidden = false;
        items.hmc.dataset.found = '1';
        if (file) items.hmc.disabled = false;
      } else if (++tries > 40) clearInterval(look);
    }, 250);
  }
  sharing(document.querySelector('details.share'));
  document.addEventListener('hm:pane', function (e) { sharing(e.detail.pane.querySelector('details.share')); });
})();
(function () {
  var tabs = document.querySelector('nav.subjects');
  if (tabs) {
    var on = tabs.querySelector('.on');
    var from = null;
    document.addEventListener('touchstart', function (e) {
      var p = e.touches[0];
      from = e.touches.length === 1 && p.clientX > 24 && p.clientX < window.innerWidth - 24
        && !e.target.closest('.top, .find, .scroll, details[open], dialog, input, select, textarea') ? {x: p.clientX, y: p.clientY} : null;
    }, {passive: true});
    document.addEventListener('touchend', function (e) {
      if (!from || !on) return;
      var dx = e.changedTouches[0].clientX - from.x, dy = e.changedTouches[0].clientY - from.y;
      from = null;
      if (Math.abs(dx) < 60 || Math.abs(dx) < 2 * Math.abs(dy) || String(window.getSelection())) return;
      var to = dx < 0 ? on.nextElementSibling : on.previousElementSibling;
      if (to) location.href = to.href;
    }, {passive: true});
  }
  var form = document.querySelector('form[data-try]'), tried = document.getElementById('tried');
  if (form && tried) {
    var wait = 0, asked = 0;
    form.addEventListener('input', function (e) {
      if (e.target.name === 'name' || e.target.name === 'household') return;
      clearTimeout(wait);
      wait = setTimeout(function () {
        var mine = ++asked;
        fetch(form.dataset.try, {method: 'POST', credentials: 'same-origin', headers: {'x-hm-part': 'tried'},
                                 body: new URLSearchParams(new FormData(form))}).then(function (r) {
          if (!r.ok) throw new Error(r.status);
          return r.text();
        }).then(function (html) { if (mine === asked) tried.innerHTML = html; }).catch(function () {});
      }, 400);
    });
  }
})();
