"""Engine-mode adapter for the upstream visual playtest board.

The upstream renderer (``playtest_board_assets.py``) is used unchanged. In engine
mode this adapter:

* blocks every manual manipulation (drag-and-drop, LP/phase/turn buttons, token,
  draw, move menus and keyboard shortcuts) with capture-phase listeners, so no
  sandbox action can bypass the rules engine;
* turns clicks on cards into ``duel_card`` events and clicks on empty zones into
  ``duel_zone`` events for the server;
* highlights the cards and zones the engine currently allows.

Pile viewers, the zoom inspector and the log tab keep working.
"""

DUEL_BOARD_CSS = """
<style id="oy-duel-adapter-css">
.oy-engine-mode .oy-vp-lp-btns,
.oy-engine-mode .oy-vp-hand-actions,
.oy-engine-mode .oy-vp-endturn-btn,
.oy-engine-mode [data-tab="tools"],
.oy-engine-mode [data-tab="xyz"],
.oy-engine-mode .oy-vp-action-bar,
.oy-engine-mode .oy-vp-lp-row,
.oy-engine-mode .oy-vp-side .oy-vp-btn-grid,
.oy-engine-mode .oy-vp-side .oy-vp-hint,
.oy-engine-mode .oy-vp-side [data-act="clear_log"],
.oy-engine-mode .oy-vp-side .oy-vp-panel:has([data-act="draw"]),
.oy-engine-mode .oy-vp-menu { display: none !important; }
.oy-engine-mode .oy-vp-phase-btn,
.oy-engine-mode .oy-vp-phases { pointer-events: none; }
.oy-engine-mode .oy-vp-card { cursor: default; }
.oy-engine-mode .oy-vp-card.oy-engine-legal { cursor: pointer; outline: 3px solid #34d399; outline-offset: 2px;
  box-shadow: 0 0 14px rgba(52, 211, 153, 0.75); }
.oy-engine-mode .oy-vp-card.oy-engine-selected { outline: 3px solid #fbbf24; outline-offset: 2px;
  box-shadow: 0 0 16px rgba(251, 191, 36, 0.9); }
.oy-engine-mode .oy-vp-card.oy-engine-focus { transform: translateY(-4px); }
.oy-engine-mode .oy-vp-slot.oy-engine-zone { outline: 3px dashed #60a5fa; outline-offset: -3px; cursor: pointer;
  background: rgba(96, 165, 250, 0.18); }
.oy-duel-chain { display: flex; flex-wrap: wrap; gap: 6px; }
.oy-duel-chain span { font-size: 12px; padding: 2px 8px; border-radius: 999px; background: rgba(250, 204, 21, .15);
  border: 1px solid rgba(250, 204, 21, .5); color: #fde68a; }
.oy-duel-panel .q-btn { min-height: 40px; }
@media (max-width: 700px) { .oy-duel-panel .q-btn { min-height: 44px; font-size: 13px; } }
</style>
"""

DUEL_BOARD_JS = r"""
<script id="oy-duel-adapter-js">
(function () {
  if (window.OpenYuGiDuel) return;
  var engine = null;

  function root() { return document.getElementById('oy-playtest-root'); }
  function active() { var r = root(); return !!(r && r.classList.contains('oy-engine-mode')); }
  function send(name, detail) {
    var r = root();
    if (r) r.dispatchEvent(new CustomEvent(name, { detail: detail, bubbles: true }));
  }

  function applyHighlights() {
    if (!engine) return;
    var mount = document.getElementById('oy-playtest-board-mount');
    if (!mount) return;
    mount.querySelectorAll('.oy-engine-legal,.oy-engine-selected,.oy-engine-focus,.oy-engine-zone').forEach(function (el) {
      el.classList.remove('oy-engine-legal', 'oy-engine-selected', 'oy-engine-focus', 'oy-engine-zone');
    });
    (engine.legal || []).forEach(function (id) {
      mount.querySelectorAll('[data-card-id="' + id + '"]').forEach(function (el) { el.classList.add('oy-engine-legal'); });
    });
    (engine.selected || []).forEach(function (id) {
      mount.querySelectorAll('[data-card-id="' + id + '"]').forEach(function (el) { el.classList.add('oy-engine-selected'); });
    });
    if (engine.focus) {
      mount.querySelectorAll('[data-card-id="' + engine.focus + '"]').forEach(function (el) {
        el.classList.add('oy-engine-focus');
      });
    }
    (engine.zones || []).forEach(function (z) {
      var sel = '.oy-vp-slot[data-drop-player="' + z.player + '"][data-drop-zone="' + z.zone + '"]';
      if (z.slot !== null && z.slot !== undefined) sel += '[data-drop-slot="' + z.slot + '"]';
      mount.querySelectorAll(sel).forEach(function (el) { el.classList.add('oy-engine-zone'); });
    });
  }

  var observer = null;
  function observe() {
    var mount = document.getElementById('oy-playtest-board-mount');
    if (!mount || observer) return;
    observer = new MutationObserver(function () {
      observer.disconnect();
      applyHighlights();
      observer.observe(mount, { childList: true, subtree: true });
    });
    observer.observe(mount, { childList: true, subtree: true });
  }

  function isTyping(el) {
    var tag = el && el.tagName ? el.tagName.toUpperCase() : '';
    return tag === 'INPUT' || tag === 'TEXTAREA' || tag === 'SELECT' || (el && el.isContentEditable);
  }

  // Capture-phase guards run before the upstream board's document listeners.
  window.addEventListener('click', function (e) {
    if (!active()) return;
    var t = e.target;
    if (!t || !t.closest || !t.closest('#oy-playtest-board-mount')) return;
    if (t.closest('[data-close-modal]') || t.closest('[data-close-bar]') || t.closest('[data-tab]') ||
        (t.classList && t.classList.contains('oy-vp-modal-backdrop'))) return;   // viewer UI stays
    var cardEl = t.closest('[data-card-id]');
    var inModal = !!t.closest('.oy-vp-modal');
    if (t.closest('[data-act]')) { e.stopImmediatePropagation(); e.preventDefault(); return; }
    if (cardEl) {
      e.stopImmediatePropagation(); e.preventDefault();
      send('duel_card', { card_id: cardEl.getAttribute('data-card-id') });
      return;
    }
    if (inModal) return;
    var pile = t.closest('[data-pile-player][data-pile-zone]');
    if (pile) {
      if (pile.getAttribute('data-pile-zone') === 'MAIN_DECK') { e.stopImmediatePropagation(); e.preventDefault(); }
      return;  // GY / banished / Extra Deck viewers are allowed
    }
    var slot = t.closest('.oy-vp-slot[data-drop-zone]');
    if (slot) {
      e.stopImmediatePropagation(); e.preventDefault();
      var slotIdx = slot.hasAttribute('data-drop-slot') ? parseInt(slot.getAttribute('data-drop-slot'), 10) : null;
      send('duel_zone', { player: slot.getAttribute('data-drop-player'), zone: slot.getAttribute('data-drop-zone'),
                          slot: slotIdx });
    }
  }, true);

  ['dragstart', 'drop', 'dragover'].forEach(function (name) {
    window.addEventListener(name, function (e) {
      if (!active()) return;
      e.stopImmediatePropagation(); e.preventDefault();
    }, true);
  });

  ['change', 'input', 'submit'].forEach(function (name) {
    window.addEventListener(name, function (e) {
      if (!active()) return;
      var t = e.target;
      if (t && t.closest && t.closest('#oy-playtest-board-mount')) e.stopImmediatePropagation();
    }, true);
  });

  window.addEventListener('keydown', function (e) {
    var t = e.target;
    if (active() && t && t.closest && t.closest('#oy-playtest-board-mount') && e.key !== 'Escape') {
      e.stopImmediatePropagation();  // includes the (hidden) LP inputs of the sandbox board
      return;
    }
    if (!active() || isTyping(document.activeElement)) return;
    if (e.key === 'Escape') return;
    e.stopImmediatePropagation();
  }, true);

  window.OpenYuGiDuel = {
    render: function (payload) {
      var r = root();
      if (r) r.classList.add('oy-engine-mode');
      engine = (payload && payload.engine) || null;
      if (window.OpenYuGiPlaytest) window.OpenYuGiPlaytest.render(payload);
      observe();
      applyHighlights();
    }
  };
})();
</script>
"""
