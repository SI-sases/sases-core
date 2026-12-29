// static/modules/utils.js

/**
 * 初始化下拉刷新。
 * 同一 container 只初始化一次，避免重复插入 indicator/监听器。
 */
export function initPullToRefresh(container, reloadFn) {
  if (!container) return;
  if (container.__sasesPullRefresh) {
    container.__sasesPullRefresh.reload = reloadFn;
    return;
  }
  const threshold = 60;
  let startY = 0;
  let pulling = false;
  let pullDistance = 0;
  let ready = false;

  const indicator = document.createElement('div');
  indicator.className = 'pull-indicator';
  indicator.textContent = t('pull_refresh');
  indicator.style.display = 'none';
  try { container.style.overscrollBehaviorY = 'contain'; } catch (e) {}
  container.parentElement.insertBefore(indicator, container);

  function setIndicatorText(value) {
    if (indicator.textContent !== value) indicator.textContent = value;
  }

  function reset() {
    pulling = false;
    pullDistance = 0;
    ready = false;
    indicator.style.display = 'none';
  }

  container.addEventListener('touchstart', (e) => {
    if (!e.touches || !e.touches.length) return;
    if (container.scrollTop > 0) return;
    startY = e.touches[0].clientY;
    pulling = true;
    pullDistance = 0;
    ready = false;
    indicator.style.display = 'none';
    setIndicatorText(t('pull_refresh'));
  }, { passive: true });

  container.addEventListener('touchmove', (e) => {
    if (!pulling || !e.touches || !e.touches.length) return;
    if (container.scrollTop > 0) {
      reset();
      return;
    }
    pullDistance = Math.max(0, e.touches[0].clientY - startY);
    if (pullDistance <= 0) {
      indicator.style.display = 'none';
      ready = false;
      return;
    }
    // 下拉期间阻止页面回弹/浏览器刷新，避免手势抖动导致多次状态切换。
    e.preventDefault();
    indicator.style.display = 'block';
    const isReady = pullDistance >= threshold;
    if (isReady !== ready) {
      ready = isReady;
      setIndicatorText(ready ? t('release_refresh') : t('pull_refresh'));
    }
  }, { passive: false });

  container.addEventListener('touchend', async () => {
    if (!pulling) return;
    const shouldReload = pullDistance >= threshold;
    reset();
    if (shouldReload) {
      indicator.style.display = 'block';
      setIndicatorText(t('refreshing'));
      try {
        await container.__sasesPullRefresh.reload();
      } catch (e) {
        console.error('刷新失败', e);
      }
      indicator.style.display = 'none';
    }
  });

  container.addEventListener('touchcancel', reset);
  container.__sasesPullRefresh = { reload: reloadFn, indicator };
}
