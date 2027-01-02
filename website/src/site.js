(function(){
  /* mobile menu */
  var mb=document.getElementById('menuBtn'), mn=document.getElementById('mobileNav');
  if(mb&&mn){
    mb.addEventListener('click',function(){var open=mn.hidden;mn.hidden=!open;mb.setAttribute('aria-expanded',String(open));});
    mn.addEventListener('click',function(e){if(e.target.closest('a')){mn.hidden=true;mb.setAttribute('aria-expanded','false');}});
  }
  /* copy buttons */
  document.querySelectorAll('.copy').forEach(function(b){
    var label=b.textContent, done=b.getAttribute('data-done');
    b.addEventListener('click',function(){
      var v=b.getAttribute('data-copy');
      function ok(){b.textContent=done;setTimeout(function(){b.textContent=label;},1600);}
      function fallback(){var s=b.parentElement.querySelector('.txt span'),rg=document.createRange();rg.selectNodeContents(s);var sl=getSelection();sl.removeAllRanges();sl.addRange(rg);}
      try{navigator.clipboard.writeText(v).then(ok,fallback);}catch(e){fallback();}
      if(typeof gtag==='function')gtag('event','contact_copy',{value_type:v.indexOf('@')>-1?'email':'phone',page_language:document.documentElement.lang});
    });
  });
  /* GA4 lead events (only when the Google tag is on the page: set GA4_ID in build.py) */
  document.addEventListener('click',function(e){
    var a=e.target.closest&&e.target.closest('a[href]');if(!a||typeof gtag!=='function')return;
    var h=a.getAttribute('href')||'',n=h.indexOf('https://wa.me/')===0?'whatsapp_click':h.indexOf('tel:')===0?'phone_click':h.indexOf('mailto:')===0?'email_click':null;
    if(!n)return;
    gtag('event',n,{link_location:a.classList.contains('wa-float')?'floating_button':a.closest('footer')?'footer':((a.closest('section,header')||{}).id||'page'),page_language:document.documentElement.lang});
  });
  /* remember an explicit language choice (read by the redirect in the English page head) */
  document.querySelectorAll('a[hreflang]').forEach(function(a){a.addEventListener('click',function(){try{localStorage.setItem('mrnuts-lang',a.getAttribute('hreflang'));}catch(e){}});});
  /* booth video: plays muted while on screen, never auto-plays under reduced motion */
  var v=document.getElementById('boothVid'), vb=document.getElementById('vidToggle');
  if(v&&vb){
    var still=window.matchMedia&&matchMedia('(prefers-reduced-motion: reduce)').matches, userPaused=still, seen=false;
    function sync(){var on=!v.paused;vb.classList.toggle('playing',on);vb.setAttribute('aria-label',vb.getAttribute(on?'data-pause':'data-play'));}
    function play(){var p=v.play();if(p&&p.catch)p.catch(function(){});}
    v.addEventListener('play',sync);v.addEventListener('pause',sync);
    vb.addEventListener('click',function(){if(v.paused){userPaused=false;play();}else{userPaused=true;v.pause();}});
    if('IntersectionObserver' in window){
      new IntersectionObserver(function(es){es.forEach(function(en){seen=en.isIntersecting;if(seen&&!userPaused)play();else if(!seen&&!v.paused)v.pause();});},{threshold:.35}).observe(v);
    }
    sync();
  }
})();

/* floating WhatsApp button: hide while another WhatsApp button or the footer is on screen */
(function(){
  var f=document.querySelector('.wa-float');if(!f||!('IntersectionObserver' in window))return;
  var seen=new Set();
  var io=new IntersectionObserver(function(es){
    es.forEach(function(x){x.isIntersecting?seen.add(x.target):seen.delete(x.target)});
    f.classList.toggle('is-hidden',seen.size>0);
  });
  document.querySelectorAll('a[href^="https://wa.me/"]:not(.wa-float), footer').forEach(function(el){io.observe(el)});
})();
