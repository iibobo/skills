// Portable symbolic navigation metadata; the local IDEA plugin owns transport and authorization.
function linkDiagramSources(svg) {
  const data = document.getElementById('source-map');
  if (!data) return;
  const locations = JSON.parse(data.textContent);
  const normalize = value => (value.trim().match(/^[+\-#~]?\s*([\w$]+\s*\([^)]*\))/)?.[1] || value.trim())
    .replace(/\s/g, '').replace(/[<>]/g, '~');
  function link(text, location, owner, symbol, methodKey) {
    const className = location?.className || owner?.className;
    const symbolic = className && (!location?.methodName || Array.isArray(location.parameterTypes));
    const local = location?.file && Number.isInteger(location.line) && location.line > 0;
    if (!symbolic && !local) return;
    const anchor = document.createElementNS('http://www.w3.org/2000/svg', 'a');
    anchor.setAttribute('class', 'source-link');
    anchor.setAttribute('role', 'link');
    anchor.setAttribute('tabindex', '0');
    anchor.setAttribute('aria-label', text.textContent.trim() + '，在 IDEA 中定位源码');
    if (symbolic) {
      anchor.dataset.sourceSymbol = symbol;
      if (methodKey !== undefined) anchor.dataset.sourceMethod = methodKey;
      anchor.dataset.ideaTarget = JSON.stringify({className,
        ...(location.methodName ? {methodName: location.methodName, parameterTypes: location.parameterTypes} : {})});
    }
    if (!symbolic && local) {
      const url = new URL(location.file, document.baseURI);
      if (url.protocol === 'file:') anchor.setAttribute('href', 'idea://open?file=' + encodeURIComponent(decodeURIComponent(url.pathname)) + '&line=' + location.line);
    }
    anchor.addEventListener('click', event => {
      if (!anchor.hasAttribute('href')) event.preventDefault();
    });
    anchor.addEventListener('keydown', event => {
      if (event.key === 'Enter' || event.key === ' ') {
        event.preventDefault(); event.stopPropagation(); text.dispatchEvent(new MouseEvent('click', {bubbles:true, cancelable:true}));
      }
    });
    const title = document.createElementNS('http://www.w3.org/2000/svg', 'title');
    title.textContent = symbolic ? 'IDEA：' + className + (location.methodName ? '#' + location.methodName + '(' + location.parameterTypes.join(', ') + ')' : '') : 'IDEA 本地文件：' + location.file + ':' + location.line;
    text.parentNode.insertBefore(anchor, text); anchor.append(title, text);
  }
  for (const node of svg.querySelectorAll('g.node')) {
    const name = node.id.match(/(?:^|-)classId-(.+)-\d+$/)?.[1];
    const entry = locations[name]; if (!entry) continue;
    const title = node.querySelector('.label-group text');
    if (title) link(title, entry, entry, name);
    const methods = new Map(Object.keys(entry.methods || {}).map(key => [normalize(key), key]));
    for (const text of node.querySelectorAll('.methods-group text')) {
      const signature = normalize(text.textContent);
      const key = methods.get(signature);
      if (key !== undefined) link(text, entry.methods[key], entry, name, key);
    }
  }
}
