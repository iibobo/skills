(async () => {
  const report = document.createElement('pre');
  report.id = 'diagram-check-result';
  const results = [];
  try {
    if (typeof mermaid === 'undefined') throw new Error('Mermaid runtime unavailable');
    for (const [index, diagram] of diagrams.entries()) {
      await select(index);
      const svg = canvas.querySelector('svg');
      if (!status.hidden || !svg?.viewBox.baseVal.width || !svg.viewBox.baseVal.height) {
        results.push({title: diagram.title, error: status.textContent || 'Invalid SVG'});
        continue;
      }
      fit();
      const marks = [...svg.querySelectorAll('[data-source-symbol]')];
      const found = new Set(marks.map(mark => mark.dataset.sourceSymbol));
      const expected = typeof sourceMap === 'undefined' ? [] :
        Object.keys(sourceMap).filter(key => key.startsWith((index + 1) + ':'));
      results.push({
        title: diagram.title,
        width: Math.ceil(naturalWidth),
        height: Math.ceil(naturalHeight),
        fitPercent: Math.round(zoom * 100),
        sourceLinks: (marks.length || svg.querySelectorAll('a.source-link').length),
        missingNodes: expected.filter(key => !found.has(key)).map(key => key.split(':').slice(1).join(':')),
        sourceLinkError: svg.getAttribute('data-source-link-error'),
      });
    }
    report.textContent = JSON.stringify({diagrams: results});
  } catch (error) {
    report.textContent = JSON.stringify({diagrams: results, error: error.message});
  }
  document.body.append(report);
})();
