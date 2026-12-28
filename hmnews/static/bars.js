/* What the shared bars (bars.py, bars.css) cannot do as links and <details>.
   CANONICAL COPY: hmkit/ui/bars.js. Vendored byte-identical, never edited in an app. A plain deferred
   script. Every piece looks for its own element and does nothing without it.

   body[data-app]       the install's name, for what the browser keeps
   body[data-place]     a section: it keeps its scroll while the person moves between sections (B4)
   [data-context]       a heading whose text the line under the name shows once it is scrolled past (P2)
   #select              turns body.selecting on and off and sends `hm:select` with detail.on (P4)
   window.hmBars.count(text)   what stands in the name's place while selecting
   [data-reload]        a hidden button that reloads the page */
(function(){
  var root=document.documentElement,body=document.body,top=document.querySelector('.top');
  if(!top){return;}
  var phone=window.matchMedia('(max-width:599px)');
  var measure=function(){root.style.setProperty('--toph',Math.round(top.getBoundingClientRect().height)+'px');};
  measure(); if(window.ResizeObserver){new ResizeObserver(measure).observe(top);}

  // --- menus: <details> that close each other, on Escape and on a press elsewhere
  var menus=[].slice.call(top.querySelectorAll('details.hdr-menu'));
  top.querySelectorAll('[data-reload]').forEach(function(b){b.hidden=false;b.addEventListener('click',function(){location.reload();});});
  menus.forEach(function(d){
    var s=d.querySelector('summary');
    d.addEventListener('toggle',function(){s.setAttribute('aria-expanded',d.open?'true':'false');
      if(d.open){menus.forEach(function(o){if(o!==d){o.open=false;}});}});
    d.addEventListener('click',function(e){if(e.target.closest('[role^=menuitem]')){d.open=false;}});
  });
  document.addEventListener('pointerdown',function(e){menus.forEach(function(d){if(d.open&&!d.contains(e.target)){d.open=false;}});},true);
  document.addEventListener('keydown',function(e){if(e.key==='Escape'){menus.forEach(function(d){if(d.open){d.open=false;d.querySelector('summary').focus();}});}});

  // --- the subject that is open is in sight
  var here=top.querySelector('.subjects .on');
  if(here){var strip=here.parentNode;strip.scrollLeft=here.offsetLeft-(strip.clientWidth-here.offsetWidth)/2;}

  // --- each section keeps its place
  var place=body.dataset.place&&body.dataset.app+':place.'+body.dataset.place;   // two installs share one origin (contract §2)
  if(place){
    try{if('scrollRestoration' in history){history.scrollRestoration='manual';}
      var kept=sessionStorage.getItem(place); if(kept!==null&&!location.hash){window.scrollTo(0,+kept);}}catch(e){}
    window.addEventListener('pagehide',function(){try{if(!body.classList.contains('finding')){sessionStorage.setItem(place,String(window.scrollY));}}catch(e){}});
  }

  // --- the line under the name, and the controls that step aside
  var context=document.getElementById('context'),rest=context?context.textContent:'',last=window.scrollY,queued=false;
  var look=function(){
    queued=false;
    var y=window.scrollY,edge=top.getBoundingClientRect().height+12,on=null;
    if(context){
      if(y>30){document.querySelectorAll('[data-context]').forEach(function(d){if(d.getBoundingClientRect().top<=edge){on=d;}});}
      var text=on?on.dataset.context:rest; if(context.textContent!==text){context.textContent=text;}
    }
    if(Math.abs(y-last)>6){
      var bottom=y+window.innerHeight>=root.scrollHeight-4;
      body.classList.toggle('tuck',phone.matches&&y>last&&y>40&&!bottom&&!menus.some(function(d){return d.open;}));
      last=y;
    }
  };
  window.addEventListener('scroll',function(){if(!queued){queued=true;requestAnimationFrame(look);}},{passive:true});
  look();
  if(context&&top.dataset.offline){
    var net=function(){context.dataset.net=navigator.onLine?'':top.dataset.offline;};
    window.addEventListener('online',net);window.addEventListener('offline',net);net();
  }

  // --- Select
  var pick=document.getElementById('select'),title=top.querySelector('.name h1'),name=title.textContent;
  window.hmBars={count:function(text){title.textContent=text;},done:function(){if(body.classList.contains('selecting')){pick.click();}}};
  if(pick){
    var word=pick.querySelector('span').textContent;
    pick.addEventListener('click',function(){
      var on=body.classList.toggle('selecting');
      pick.classList.toggle('keep',on);pick.querySelector('span').textContent=on?pick.dataset.done:word;
      pick.setAttribute('aria-label',on?pick.dataset.done:word);
      if(!on){title.textContent=name;}
      body.classList.remove('tuck');
      document.dispatchEvent(new CustomEvent('hm:select',{detail:{on:on}}));
    });
    document.addEventListener('keydown',function(e){if(e.key==='Escape'){window.hmBars.done();}});
  }

  // --- Search in place: the results take the page's place, closing brings it back as it was
  var form=top.querySelector('.find'),btn=top.querySelector('.findbtn');
  if(!form||!btn){return;}
  var input=form.querySelector('[type=search]'),x=form.querySelector('.findx'),own=form.dataset.open!==undefined,old=null,y0=0,turn=0,wait=null;
  var opened=function(){body.classList.add('finding');body.classList.remove('tuck');input.focus();};
  var show=function(){
    var mine=++turn;
    fetch(form.action+'?'+new URLSearchParams(new FormData(form)),{credentials:'same-origin'})
      .then(function(r){return r.ok?r.text():null;})
      .then(function(html){
        if(html===null||mine!==turn||!body.classList.contains('finding')){return;}
        var got=new DOMParser().parseFromString(html,'text/html').querySelector('main'),now=document.querySelector('main');
        if(!got||!now){return;}
        if(!old){old=now;y0=window.scrollY;}
        now.replaceWith(document.importNode(got,true));window.scrollTo(0,0);
        document.dispatchEvent(new CustomEvent('hm:page'));
      }).catch(function(){});
  };
  var close=function(){
    turn++;clearTimeout(wait);body.classList.remove('finding');input.value='';input.blur();
    if(old){document.querySelector('main').replaceWith(old);old=null;window.scrollTo(0,y0);document.dispatchEvent(new CustomEvent('hm:page'));}
  };
  if(own){body.classList.add('finding');input.focus();}
  btn.addEventListener('click',function(e){e.preventDefault();opened();});
  input.addEventListener('focus',function(){body.classList.add('finding');});
  input.addEventListener('input',function(){clearTimeout(wait);wait=setTimeout(function(){if(input.value.trim()){show();}else if(!own&&old){turn++;document.querySelector('main').replaceWith(old);old=null;window.scrollTo(0,y0);}},250);});
  // The page that was opened as a search has nothing under it: its close is the link.
  if(!own){x.addEventListener('click',function(e){e.preventDefault();close();});}
  input.addEventListener('keydown',function(e){if(e.key==='Escape'&&!own){close();}});
  // Return leaves the results as they are and puts the keyboard away.
  form.addEventListener('submit',function(e){if(input.value.trim()){e.preventDefault();clearTimeout(wait);show();input.blur();}});
  if(window.visualViewport){
    var kb=function(){var v=window.visualViewport;root.style.setProperty('--kb',Math.max(0,Math.round(window.innerHeight-v.height-v.offsetTop))+'px');};
    visualViewport.addEventListener('resize',kb);visualViewport.addEventListener('scroll',kb);
  }
})();
