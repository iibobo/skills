// Keep the fallback available in offline viewers and the IDE's built-in preview.
(() => {
  const canvas = document.getElementById('canvas');
  let notice;
  let dismiss;

  canvas.addEventListener('click', event => {
    const source = event.target.closest('.source-link, g.node[data-source-symbol]');
    if (!source || source.hasAttribute('href') || document.documentElement.dataset.ideaBridgeReady === 'true') return;
    if (!notice) {
      notice = document.createElement('div');
      notice.id = 'source-navigation-hint';
      notice.setAttribute('role', 'status');
      const style = document.createElement('style');
      style.textContent = `
        #source-navigation-hint {
          position: fixed; left: 16px; bottom: 16px; z-index: 99999;
          background: #f0fff4; color: #12351f; border: 2px solid #39ff14; border-radius: 6px;
          padding: 10px 14px; font: 13px Arial; max-width: 85vw; transform-origin: left bottom;
          animation: source-navigation-breathe 2.4s ease-in-out infinite;
        }
        @keyframes source-navigation-breathe {
          0%, 100% {transform: scale(1); box-shadow: 0 0 5px #39ff1488, 0 0 12px #22c55e44}
          50% {transform: scale(.97); box-shadow: 0 0 10px #39ff14cc, 0 0 24px #39ff1488, 0 0 0 5px #39ff1426}
        }
        @media (prefers-reduced-motion: reduce) {#source-navigation-hint {animation: none}}
      `;
      document.head.append(style);
    }
    (document.fullscreenElement || document.body).append(notice);
    notice.innerHTML = '请使用idea插件<code>Diagram Source Navigator</code>进行源码跳转';
    clearTimeout(dismiss);
    dismiss = setTimeout(() => notice.remove(), 7000);
  });
})();
