/* CC Oldpress is not a Unicode font: its Sinhala letters sit on English key codes.
   oldpress(word) turns Unicode Sinhala into those codes. The real text stays in the page for screen readers;
   if the font is not available nothing is changed and the text shows in the normal Sinhala font. */
(function () {
  const V = { 'අ':'w','ආ':'wd','ඇ':'we','ඈ':'wE','ඉ':'b','ඊ':'B','උ':'W','ඌ':'W!','ඍ':'R','එ':'t','ඒ':'ta','ඓ':'ft','ඔ':'T','ඕ':'´','ඖ':'T!' };
  const C = { 'ක':'l','ඛ':'L','ග':'.','ඝ':'>','ඟ':'Õ','ච':'p','ඡ':'P','ජ':'c','ඤ':'[','ඥ':'{','ට':'g','ඨ':'G','ඩ':'v','ඪ':'V','ණ':'K','ඬ':'~','ත':';','ථ':':','ද':'o','ධ':'O','න':'k','ඳ':'|','ප':'m','ඵ':'M','බ':'n','භ':'N','ම':'u','ඹ':'U','ය':'h','ර':'r','ල':',','ව':'j','ශ':'Y','ෂ':'I','ස':'i','හ':'y','ළ':'<','ෆ':'*' };
  // letters the font draws together with their sign
  const J = { 'ඩි':'ä','ඩී':'ã','ඩ්':'â','ඬි':'ç','ඬී':'é','ඬ්':'Ù','ඹි':'ô','ඹී':'ö','මි':'ñ','මී':'ó','ම්':'ï','ධි':'ê','ධී':'ë','ධ්':'è','ථි':'Ó','ථී':'Ò','බි':'ì','බී':'î','බ්':'í','රි':'ß','රී':'Í','ර්':'¾','වි':'ú','වී':'ù','ව්':'õ','ජි':'ð','ජී':'Ô','ජ්':'Ê','චි':'Ñ','චී':'Ö','ච්':'É','ඛි':'Å','ඛී':'Ç','ඛ්':'Ä','ටි':'á','ටී':'à','ට්':'Ü','ඨි':'À','ඨී':'Á','ඵි':'Ý','ඵී':'Ú','දි':'È','දී':'§','දු':'ÿ','දූ':'¥','දැ':'±','දා':'Þ','ඳි':'¢','ඳී':'£','ඳු':'÷','ඳූ':'ª','ඳා':'\\','ළු':'¿','ලු':'¨','ලූ':'Æ','රැ':'/','රෑ':'?','රු':'re','රූ':'rE' };
  const S = { 'ා':'d','ැ':'e','ෑ':'E','ි':'s','ී':'S','ෘ':'D','්':'a' };
  const P = { '.':"'", ',':'"', '?':'@', '!':'æ' };
  const one = (c, s) => J[c + s] || C[c] + (s === 'ු' ? ('කගතභශ'.includes(c) ? '=' : 'q') : s === 'ූ' ? ('කගතභශ'.includes(c) ? '+' : 'Q') : S[s] || '');
  window.oldpress = (w) => {
    let out = '', i = 0;
    while (i < w.length) {
      const c = w[i];
      if (V[c] || P[c]) { out += V[c] || P[c]; i++; continue; }
      if (c === 'ං') { out += 'x'; i++; continue; }
      if (!C[c]) return null; // not a letter this font has: leave the word alone
      i++; let sub = '';
      for (const [u, k] of [['්‍ර', '%'], ['්‍ය', 'H']]) if (w.startsWith(u, i)) { sub += k; i += 3; }
      const s = /[\u0dca\u0dcf-\u0ddf]/.test(w[i] || '') ? w[i++] : '';
      const body = (x) => !sub ? one(c, x) : c === 'ද' && sub === '%' ? 'ø' + (S[x] || '') : C[c] + sub + (S[x] || '');
      out += s === 'ෙ' ? 'f' + body('') : s === 'ේ' ? 'f' + body('්') : s === 'ො' ? 'f' + body('ා') : s === 'ෝ' ? 'f' + body('ා') + 'a' : s === 'ෛ' ? 'ff' + body('') : s === 'ෞ' ? 'f' + body('') + '!' : body(s);
    }
    return out;
  };
  const convert = (root) => {
    if (!root.isConnected || (root.nodeType !== 1 && root.nodeType !== 3)) return;
    const tw = document.createTreeWalker(root, NodeFilter.SHOW_TEXT), nodes = [];
    for (let n = root.nodeType === 3 ? root : tw.nextNode(); n; n = tw.nextNode()) if (/[\u0d80-\u0dff]/.test(n.data) && !n.parentNode.closest('k-w,k-h,script,style,textarea')) nodes.push(n);
    nodes.forEach((n) => {
      const svg = n.parentNode.closest('svg'), f = document.createDocumentFragment();
      n.data.split(/([\u0d80-\u0dff\u200d]+[.,?!]*)/).forEach((t) => {
        const k = /[\u0d80-\u0dff]/.test(t) && oldpress(t);
        if (!k) return t && f.append(t);
        if (svg) { // pictures (hidden from screen readers) take a plain tspan
          const s = document.createElementNS('http://www.w3.org/2000/svg', 'tspan');
          s.setAttribute('class', 'k-t'); s.textContent = k; return f.append(s);
        }
        const show = document.createElement('k-w'), real = document.createElement('k-h');
        show.setAttribute('aria-hidden', 'true'); show.textContent = k; real.textContent = t;
        f.append(show, real);
      });
      n.replaceWith(f);
    });
  };
  // converts everything in root now, and any text the page adds later
  window.oldpressApply = (root) => new FontFace('Oldpress', 'url("fonts/cc-oldpress.ttf")').load().then(() => {
    convert(root);
    new MutationObserver((list) => list.forEach((m) => m.addedNodes.forEach(convert))).observe(root, { childList: true, subtree: true });
  }, () => {});
})();
