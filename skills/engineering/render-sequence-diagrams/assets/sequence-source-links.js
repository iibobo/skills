// Symbol keys resolve through the same source-map allowlist as the IDEA class viewer.
function linkSequenceSources(svg, index) {
  const symbols = JSON.parse(document.getElementById('source-map').textContent);
  const mapping = JSON.parse(document.getElementById('sequence-links').textContent)[index];
  if (!mapping) return;
  const normalize = value => value.replace(/\s/g, '');
  // Mermaid renders explicit line breaks as separate SVG text fragments.
  const sourceLabel = value => normalize(value.replace(/<\/?br\s*\/?>/gi, ''));
  function textNodes(element) {
    const nodes = [];
    const walker = document.createTreeWalker(element, NodeFilter.SHOW_TEXT);
    while (walker.nextNode()) {
      if (!walker.currentNode.parentElement.closest('a,title')) nodes.push(walker.currentNode);
    }
    return nodes;
  }

  function sourceLink(entry, visibleText, first = true) {
    const owner = symbols[entry.symbol];
    const location = entry.method ? owner.methods[entry.method] : owner;
    const target = {className: location.className || owner.className};
    if (entry.method) {
      target.methodName = location.methodName;
      target.parameterTypes = location.parameterTypes;
    }
    const link = document.createElementNS('http://www.w3.org/2000/svg', 'a');
    link.classList.add('source-link');
    link.setAttribute('role', 'link');
    link.setAttribute('tabindex', first ? '0' : '-1');
    link.dataset.sourceSymbol = entry.symbol;
    if (entry.method) link.dataset.sourceMethod = entry.method;
    link.dataset.ideaTarget = JSON.stringify(target);
    const label = target.className + (target.methodName ? '#' + target.methodName + '(' + target.parameterTypes.join(', ') + ')' : '');
    link.setAttribute('aria-label', label + '，在 IDEA 中定位源码');
    const title = document.createElementNS('http://www.w3.org/2000/svg', 'title');
    title.textContent = 'IDEA：' + label;
    link.append(title, document.createTextNode(visibleText));
    link.addEventListener('click', event => {
      event.preventDefault();
      if (document.documentElement.dataset.ideaBridgeReady === 'true') return;
      let hint = document.getElementById('source-navigation-hint');
      if (!hint) {
        hint = document.createElement('div');
        hint.id = 'source-navigation-hint';
        hint.setAttribute('role', 'status');
        hint.style.cssText = 'position:fixed;bottom:16px;left:16px;padding:12px;background:#f0fff4;border:2px solid #39ff14;border-radius:6px;z-index:9999;max-width:85vw';
        document.body.append(hint);
      }
      hint.textContent = '请用支持时序图的 Diagram Source Navigator 在 IDEA 中打开此 HTML。';
    });
    link.addEventListener('keydown', event => {
      if (event.key === 'Enter' || event.key === ' ') {
        event.preventDefault();
        event.stopPropagation();
        link.dispatchEvent(new MouseEvent('click', {bubbles: true, cancelable: true}));
      }
    });
    return link;
  }

  function decorateActor(text, links) {
    for (const entry of links || []) {
      const node = textNodes(text).find(node => node.textContent.includes(entry.text));
      if (!node) continue;
      const at = node.textContent.indexOf(entry.text);
      node.replaceWith(document.createTextNode(node.textContent.slice(0, at)), sourceLink(entry, entry.text),
        document.createTextNode(node.textContent.slice(at + entry.text.length)));
    }
  }

  function decorateMessage(label, links, rows) {
    // Count logical characters in the source once per range. The text shown on a
    // wrapped row may contain different whitespace or an extra line-end hyphen.
    const ranges = [];
    for (const entry of links) {
      let at = sourceLabel(entry.text).length ? label.indexOf(entry.text) : -1;
      while (at !== -1) {
        const from = sourceLabel(label.slice(0, at)).length;
        const to = from + sourceLabel(entry.text).length;
        if (!ranges.some(range => from < range.to && to > range.from)) {
          ranges.push({from, to, entry});
          break;
        }
        at = label.indexOf(entry.text, at + 1);
      }
      if (at === -1) svg.dataset.sourceLinkError = 'Source link text does not match the displayed message: ' + entry.text;
    }
    ranges.sort((a, b) => a.from - b.from);

    let offset = 0;
    for (const row of rows) {
      const rowEnd = offset + row.length;
      for (const node of textNodes(row.element)) {
        const raw = node.textContent;
        const positions = Array.from(raw.matchAll(/\S/g), match => match.index);
        const end = Math.min(rowEnd, offset + positions.length);
        const parts = [];
        let cursor = 0;
        for (const {from, to, entry} of ranges) {
          const left = Math.max(from, offset);
          const right = Math.min(to, end);
          if (left >= right) continue;
          const start = positions[left - offset];
          const stop = positions[right - offset - 1] + 1;
          parts.push(document.createTextNode(raw.slice(cursor, start)),
            sourceLink(entry, raw.slice(start, stop), left === from));
          cursor = stop;
        }
        if (parts.length) node.replaceWith(...parts, document.createTextNode(raw.slice(cursor)));
        offset = end;
      }
    }
  }
  for (const text of svg.querySelectorAll('text.actor')) {
    const actor = text.parentElement;
    const id = actor.getAttribute('name') ||
      actor.querySelector(':scope > rect.actor[name]')?.getAttribute('name') ||
      actor.getAttribute('data-id');
    const matches = id ? [mapping.participants[id]] : Object.values(mapping.participants)
      .filter(item => sourceLabel(item.label) === normalize(text.textContent));
    if (matches.length === 1 && matches[0]) decorateActor(text, matches[0].links);
  }
  const labels = Array.from(svg.querySelectorAll('.messageText'));
  const raw = labels.map(text => normalize(text.textContent));
  let cursor = 0;
  for (const item of mapping.messages) {
    const label = item.label.replace(/^\s*(?:no)?wrap:\s*/, '');
    const expected = sourceLabel(label);
    const rows = [];
    let offset = 0;
    let end = cursor;
    while (end < raw.length && offset < expected.length) {
      let fragment = raw[end++];
      // Preserve source hyphens and skip a hyphen added by automatic wrapping.
      if (!expected.startsWith(fragment, offset) && fragment.endsWith('-')) fragment = fragment.slice(0, -1);
      if (!expected.startsWith(fragment, offset)) break;
      rows.push({element: labels[end - 1], length: fragment.length});
      offset += fragment.length;
    }
    if (offset !== expected.length) {
      svg.dataset.sourceLinkError = 'Message grouping differs from mapping';
      return;
    }
    if (item.links?.length) decorateMessage(label, item.links, rows);
    cursor = end;
  }
}
