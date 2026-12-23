/* 无限画布（学习图谱、知识图谱共用）
   图的内容都放在 svg 里的同一层（cv.root），移动这一层的位置和缩放就是移动整张图。
   svg 不设 viewBox，所以图上的 1 个单位就是 1 个屏幕像素。
   操作：拖空白处平移，滚轮缩放（以鼠标所在的位置为中心），拖动节点；右下角的按钮可以缩放和回到全图。
   用法：
     var cv = createGraphCanvas({ svg: svg, nodeSelector: ".sg-node", bounds: fn, nodePos: fn, onDrag: fn });
     cv.root 是放内容的 <g>；cv.fit() 回到全图，cv.focus(x, y) 把图上的一个点移到画面中央。 */
function createGraphCanvas(o) {
  var NS = "http://www.w3.org/2000/svg";
  var svg = o.svg;
  var MIN = o.minScale || 0.15, MAX = o.maxScale || 3;
  var view = { k: 1, x: 0, y: 0 };   // k 是缩放倍数；(x, y) 是图上 (0, 0) 在画面上的位置
  var drag = null, swallowClick = false, pendingFit = false;

  svg.textContent = "";
  var root = document.createElementNS(NS, "g");
  svg.appendChild(root);

  var tools = document.createElement("div");
  tools.className = "cv-tools";
  tools.setAttribute("aria-label", "画布控制");
  tools.innerHTML = '<button type="button" data-cv="out" aria-label="缩小">−</button>' +
    '<span class="cv-zoom"></span>' +
    '<button type="button" data-cv="in" aria-label="放大">+</button>' +
    '<button type="button" data-cv="fit">回到全图</button>';
  var zoomLabel = tools.children[1];
  svg.parentElement.appendChild(tools);

  function size() { return { w: svg.clientWidth, h: svg.clientHeight }; }

  function apply() {
    root.setAttribute("transform", "translate(" + view.x.toFixed(2) + "," + view.y.toFixed(2) + ") scale(" + view.k.toFixed(4) + ")");
    zoomLabel.textContent = Math.round(view.k * 100) + "%";
  }

  function changed() {
    if (o.onViewChange) o.onViewChange(getView());
  }

  function clamp(k) { return Math.max(MIN, Math.min(MAX, k)); }

  // 缩放时保持画面上 (cx, cy) 位置对应的那一个图上的点不动
  function zoomAt(k, cx, cy) {
    k = clamp(k);
    if (k === view.k) return;
    view.x = cx - (cx - view.x) * k / view.k;
    view.y = cy - (cy - view.y) * k / view.k;
    view.k = k;
    apply();
    changed();
  }

  function zoomBy(f) {
    var s = size();
    zoomAt(view.k * f, s.w / 2, s.h / 2);
  }

  // 回到全图：把 bounds() 给出的范围整个放进画面，四周留边。
  // 画布还没有显示出来（宽度为 0）时先记下来，等显示出来再算。
  function fit() {
    var s = size();
    if (!s.w || !s.h) { pendingFit = true; return false; }
    var b = o.bounds();
    if (!b) return false;
    pendingFit = false;
    var pad = 28;
    var bw = Math.max(1, b.maxX - b.minX), bh = Math.max(1, b.maxY - b.minY);
    view.k = clamp(Math.min((s.w - pad * 2) / bw, (s.h - pad * 2) / bh, o.fitMax || 1.5));
    view.x = (s.w - bw * view.k) / 2 - b.minX * view.k;
    view.y = (s.h - bh * view.k) / 2 - b.minY * view.k;
    apply();
    changed();
    return true;
  }

  // 把图上的 (x, y) 移到画面中央；缩得太小时先放大到能看清文字
  function focus(x, y) {
    var s = size();
    if (!s.w || !s.h) return;
    pendingFit = false;
    view.k = clamp(Math.max(view.k, o.focusScale || 0.8));
    view.x = s.w / 2 - x * view.k;
    view.y = s.h / 2 - y * view.k;
    apply();
    changed();
  }

  function getView() { return { k: view.k, x: view.x, y: view.y }; }

  function setView(v) {
    if (!v) return fit();
    pendingFit = false;
    view.k = clamp(v.k); view.x = v.x; view.y = v.y;
    apply();
    return true;
  }

  /* ===== 鼠标和触摸 ===== */
  svg.addEventListener("pointerdown", function (e) {
    if (e.button !== 0) return;
    swallowClick = false;
    var el = e.target.closest(o.nodeSelector);
    var p = el && o.nodePos ? o.nodePos(el) : null;
    drag = {
      kind: p ? "node" : "pan", el: p ? el : null, nx: p ? p.x : 0, ny: p ? p.y : 0,
      sx: e.clientX, sy: e.clientY, vx: view.x, vy: view.y, moved: false
    };
    e.preventDefault();
  });

  svg.addEventListener("pointermove", function (e) {
    if (!drag) return;
    var dx = e.clientX - drag.sx, dy = e.clientY - drag.sy;
    // 手稍微抖一下不算拖动，这样点一下节点仍然是一次点击
    if (!drag.moved) {
      if (dx * dx + dy * dy < 16) return;
      drag.moved = true;
      swallowClick = true;
      try { svg.setPointerCapture(e.pointerId); } catch (err) { /* 某些浏览器不支持 */ }
      svg.classList.add("is-dragging");
    }
    if (drag.kind === "pan") {
      view.x = drag.vx + dx; view.y = drag.vy + dy;
      apply();
      changed();
    } else {
      o.onDrag(drag.el, drag.nx + dx / view.k, drag.ny + dy / view.k);
    }
  });

  function endDrag() {
    drag = null;
    svg.classList.remove("is-dragging");
  }
  svg.addEventListener("pointerup", endDrag);
  svg.addEventListener("pointercancel", endDrag);

  // 拖动结束后浏览器还会补一次点击，这次点击不能当成「点了节点」或「点了空白处」
  svg.addEventListener("click", function (e) {
    if (!swallowClick) return;
    swallowClick = false;
    e.stopPropagation();
    e.preventDefault();
  }, true);

  svg.addEventListener("wheel", function (e) {
    e.preventDefault();
    // 触控板的双指缩放带 ctrlKey，每一次的幅度很小，所以放大系数要大一些
    var unit = e.deltaMode === 1 ? 16 : e.deltaMode === 2 ? 400 : 1;
    var delta = e.deltaY * unit;
    zoomAt(view.k * Math.exp(-delta * (e.ctrlKey ? 0.01 : 0.0018)), e.clientX - svg.getBoundingClientRect().left, e.clientY - svg.getBoundingClientRect().top);
  }, { passive: false });

  tools.addEventListener("click", function (e) {
    var b = e.target.closest("[data-cv]");
    if (!b) return;
    if (b.getAttribute("data-cv") === "fit") fit();
    else zoomBy(b.getAttribute("data-cv") === "in" ? 1.25 : 0.8);
  });

  // 图谱所在的标签一开始是隐藏的，等它显示出来再回到全图
  if (window.ResizeObserver) new ResizeObserver(function () { if (pendingFit) fit(); }).observe(svg);

  apply();
  return { root: root, fit: fit, focus: focus, zoomBy: zoomBy, getView: getView, setView: setView };
}
