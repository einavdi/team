// static/kanban_calendar.js
(function(){
  // keep current calendar y/m globally
  document.addEventListener('htmx:afterOnLoad', (e) => {
    const root = e.detail.target;
    if (root && root.id === 'calendar') {
      window.__calYear = parseInt(root.getAttribute('data-year'));
      window.__calMonth = parseInt(root.getAttribute('data-month'));
    }
  });

  function initSortable(){
    document.querySelectorAll('[data-stage] .kanban-col').forEach(col => {
      new Sortable(col, {
        group: 'kanban',
        animation: 150,
        onSort: function(evt){
          const target = evt.to.closest('[data-stage]').dataset.stage;
          const source = evt.from.closest('[data-stage]').dataset.stage;
          const ordered = Array.from(evt.to.querySelectorAll('[data-id]')).map(x=>x.dataset.id);
          fetch('/kanban/move', {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify({ source, target, ordered_ids: ordered })
          });
        }
      });
    });
  }

  document.addEventListener('htmx:afterSwap', (e) => {
    if (e.detail.target.id === 'kanban') { initSortable(); }
  });
})();
