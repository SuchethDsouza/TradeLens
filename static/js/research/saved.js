// Saved Reports page. Reports are private to the logged-in user (enforced by the server).
import { api } from './api.js';
import { el, clear, alertBox, loading, emptyState, fmtDateTime } from './util.js';
import { renderReport } from './panels.js';

export async function renderSavedReports(root, openCompany) {
  clear(root).append(loading('Loading saved reports...'));
  let items;
  try { items = await api.reports(); }
  catch (err) { clear(root).append(alertBox('error', err.message)); return; }
  clear(root);
  const viewer = el('div', { 'data-testid': 'saved-report-view' });
  if (!items.length) root.append(emptyState('No saved reports yet. Generate a report on Company Research and tick "Save this report".'));
  items.forEach((it) => root.append(el('div', { class: 'list-row', 'data-testid': 'saved-report' }, [
    el('div', {}, [el('strong', { text: it.title }), el('span', { class: 'muted', text: ` ${it.symbol} · ${it.mode} · generated ${fmtDateTime(it.generated_at)}${it.data_retrieved_at ? ` · data ${fmtDateTime(it.data_retrieved_at)}` : ''}` })]),
    el('div', { class: 'btn-row' }, [
      el('button', { class: 'btn small', type: 'button', text: 'Open report', 'data-testid': 'open-report', onclick: async () => {
        clear(viewer).append(loading('Opening...'));
        try {
          const r = await api.report(it.id);
          clear(viewer).append(renderReport({ title: r.title, mode: r.mode, generated_at: r.generated_at, data_retrieved_at: r.data_retrieved_at,
            ai_note: r.content.ai_note, sections: r.content.sections }));
          viewer.scrollIntoView({ behavior: 'smooth', block: 'start' });
        } catch (err) { clear(viewer).append(alertBox('error', err.message)); }
      } }),
      el('button', { class: 'btn small', type: 'button', text: 'Open company', onclick: () => openCompany(it.symbol) }),
      el('button', { class: 'btn small danger', type: 'button', text: 'Delete', 'aria-label': `Delete report ${it.title}`, 'data-testid': 'delete-report', onclick: async () => {
        try { await api.deleteReport(it.id); } catch (err) { root.prepend(alertBox('error', err.message)); }
        renderSavedReports(root, openCompany);
      } }),
    ]),
  ])));
  root.append(viewer);
}
