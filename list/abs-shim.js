(function () {
  var PREFIX = "/gptxr-mirror";
  function origin() { return window.__STANDALONE_API_ORIGIN__ || ''; }
  function fix(v) {
    if (typeof v !== 'string') return v;
    if (v.indexOf('/upload/') === 0) return origin() + v;
    if (PREFIX && v.indexOf('/list/') === 0) return PREFIX + v;
    return v;
  }
  var origSet = Element.prototype.setAttribute;
  Element.prototype.setAttribute = function (n, v) { return origSet.call(this, n, fix(v)); };
  try {
    var d = Object.getOwnPropertyDescriptor(HTMLImageElement.prototype, 'src');
    if (d && d.set) Object.defineProperty(HTMLImageElement.prototype, 'src', {
      get: function () { return d.get.call(this); },
      set: function (v) { d.set.call(this, fix(v)); },
      configurable: true
    });
  } catch (e) {}
  new MutationObserver(function (ms) {
    ms.forEach(function (m) {
      if (m.type !== 'attributes') return;
      var el = m.target, v = el.getAttribute(m.attributeName);
      if (v && (v.indexOf('/upload/') === 0 || (PREFIX && v.indexOf('/list/') === 0))) {
        origSet.call(el, m.attributeName, fix(v));
      }
    });
  }).observe(document, { subtree: true, attributes: true,
                         attributeFilter: ['src', 'href', 'data-src', 'poster'] });
})();
