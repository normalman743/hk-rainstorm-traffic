(() => {
  const dictionary = {
    '雨见香港 · AI 路况探索':'RainHK · Explore AI traffic predictions',
    '探索暴雨中的香港路况，对比实际车速与 AI 预测。':'Explore Hong Kong traffic during rainstorms and compare observed speeds with AI predictions.',
    '雨见香港':'RainHK','雨':'Rain','历史数据回放':'Historical replay','关于项目':'About the project',
    '香港道路车速预测 · 互动探索':'HONG KONG TRAFFIC PREDICTION · EXPLORE',
    '下一刻的路况，':'What comes next on the road? ','能提前看见吗？':'Can AI see it coming?',
    '用真实道路数据，看看 AI 如何预测香港雨中的车速。':'Explore how AI predicts traffic speeds in rainy Hong Kong, using real road data.',
    '查看模型表现':'Model performance','精选探索场景':'Featured scenarios',
    '预测准不准':'How accurate is AI?','真实路况 × AI 预测':'Observed × predicted',
    '回放一场黑雨':'Replay a black rainstorm','雨势 × 道路变化':'Rainfall × traffic',
    '雨量有帮助吗':'Does rainfall help?','有雨量 × 无雨量':'With rain × without rain',
    '对比':'Compare','正在准备案例':'Preparing a scenario',
    '预测跟得上路况吗？':'Can predictions keep up?',
    '切换真实与预测，看看 AI 提前 15 分钟看到的路况。':'Compare observed traffic with a forecast made 15 minutes earlier.',
    '让时间动起来，观察雨势和道路车速怎样变化。':'Press play to watch rainfall and road speeds change over time.',
    '雨量，让预测改变了什么？':'How does rainfall change the forecast?',
    '聚焦荃湾路，对比同一路段有无雨量输入的预测。':'Explore Tsuen Wan Road and compare predictions with and without rainfall inputs.',
    '黄色暴雨 · 测试集':'Amber rainstorm · Test set','黑色暴雨 · 验证集':'Black rainstorm · Validation set','雨量对比 · 验证集':'Rainfall comparison · Validation set',
    '更多分析':'More analysis','真实车速':'Observed speed','实际车速':'Observed speed',
    'LightGBM 预测':'LightGBM forecast','GWN 预测':'GWN forecast','模型':'Model',
    '点击彩色道路，查看这条路的预测':'Tap a colored road to explore its forecast',
    '正在准备地图…':'Preparing the map…','播放时间变化':'Play timeline','回放时间':'Replay time',
    '无暴雨警告':'No rainstorm warning','黄雨':'Amber warning','红雨':'Red warning','黑雨':'Black warning',
    '个路段处于拥堵':'congested segments','mm/30分钟 · 路段平均雷达雨量':'mm/30 min · mean segment radar rainfall','mm/30分钟':'mm/30 min',
    'km/h · 当前平均绝对误差':'km/h · current mean absolute error','随时间更新':'Updates with the timeline',
    '拥堵：低于正常车速的 70%':'Congested: below 70% of normal speed',
    '路段详情':'Road details','道路':'Road','关闭 ×':'Close ×','关闭道路详情':'Close road details',
    'AI 预测 · 有雨量':'AI · with rainfall','AI 预测 · 无雨量':'AI · without rainfall',
    '这条道路的一天':'A day on this road','道路全天车速曲线':'Full-day road speed chart',
    '雨见香港 · 让道路预测变得直观':'RainHK · Making traffic predictions visible',
    '2025.08—10 历史样本 · 非实时导航':'Aug–Oct 2025 historical samples · Not live navigation',
    '精选场景已替你配好。也可以在这里自由探索。':'Featured scenarios are ready to explore. Adjust these settings to investigate further.',
    '日期':'Date','预测提前量':'Forecast horizon','左图 / 手机第一个视图':'Left map / first mobile view','右图 / 手机第二个视图':'Right map / second mobile view',
    '原有模型、误差、拥堵概率与不确定性等视图均保留。':'All original model, error, congestion probability and uncertainty views are available.',
    '关闭设置':'Close settings','模型表现':'Model performance','关闭模型表现':'Close model performance',
    'MAE 是平均绝对误差，单位 km/h，数值越小越好。这里展示完整对比，包含预测没有改善的情况。':'MAE is mean absolute error in km/h. Lower is better. These comparisons include cases where a prediction did not improve.',
    '这一天（':'Selected day (','全月各天':'All sample days',
    '点一行切换日期；MAE km/h，提前':'Tap a row to change date; MAE in km/h, horizon:',
    '说明：所有方法在同一批行上比较（真实值和各方法都有值的路段×时段）。拥堵起始 = 预测时“正常”（≥85% 正常车速）而目标时段“拥堵”（<70%）。\n    报警：LightGBM 用 P(拥堵) ≥':'All methods are compared on the same segment–time pairs with valid observations and predictions. Congestion onset means traffic is normal (≥85% of normal speed) when the forecast is made, but congested (<70%) in the target interval.\n    LightGBM issues an alert when P(congestion) ≥',
    '；GWN 用预测车速 <70% 正常车速。命中 = 报警且真的拥堵起始。\n    非暴雨日只抽了约 20% 的日子。2025-08 是验证月（LightGBM 只用训练月训练），2025-09~10 是测试月（LightGBM 加上 2025-08 训练）；GWN 都只用训练月训练。':'; GWN issues an alert when predicted speed is below 70% of normal. A hit is an alert followed by an observed congestion onset.\n    About 20% of non-storm days were sampled. August 2025 is the validation month (LightGBM uses training months only); September–October are test months (LightGBM also trains on August). GWN uses training months only throughout.',
    '我们做了什么？':'What did we build?','关闭项目介绍':'Close project information',
    '把香港道路车速、雨量与历史路况结合起来，探索能否提前 15 或 30 分钟预测道路车速。':'We combine Hong Kong road speeds, rainfall and historical traffic to explore speed forecasts 15 or 30 minutes ahead.',
    '如何探索':'How to explore',
    '选一个场景，拖动时间轴或点击播放，再点击彩色道路查看全天变化。手机可切换两种视图，电脑可并排比较。':'Choose a scenario, drag the timeline or press play, then tap a colored road to see its full day. Switch views on mobile or compare maps side by side on desktop.',
    '模型与数据':'Models and data',
    '包含 LightGBM、GWN，以及持续法和平均法对照。样本覆盖 2025 年 8—10 月，包含 4,376 个道路分段和 41 个样本日；普通日只抽取部分日期。':'The project includes LightGBM and GWN, with persistence and average baselines. Samples cover August–October 2025: 4,376 road segments and 41 sample days. Only a subset of non-storm dates is included.',
    '如何理解结果':'How to interpret results',
    '8 月属于验证集，9—10 月属于测试集，两种模型的训练范围并不完全相同。雨量输入的帮助因日期和道路而异，精选案例不代表整体表现；降雨与拥堵同时出现，也不能直接证明因果。':'August is validation data; September–October are test data. The two models use different training ranges. The benefit of rainfall varies by date and road. Featured cases do not represent overall performance, and rain coinciding with congestion does not establish causation.',
    '所有车速与雨量来自原项目数据。地图底图 © OpenStreetMap © CARTO。历史回放仅作研究展示。':'All speeds and rainfall come from the original project data. Basemap © OpenStreetMap © CARTO. Historical replay is for research demonstration.',
    'LightGBM（去掉雨量）':'LightGBM (without rainfall)','持续法（车速不变）':'Persistence (unchanged speed)',
    'LightGBM 误差':'LightGBM error','GWN 误差':'GWN error','持续法误差':'Persistence error',
    '雨量输入的作用（有雨量 − 无雨量）':'Rainfall effect (with − without)',
    '不确定性（80% 区间宽度）':'Uncertainty (80% interval width)','P(拥堵)':'P(congestion)',
    '拥堵起始：LightGBM':'Congestion onset: LightGBM','拥堵起始：GWN':'Congestion onset: GWN','雨量（S7 雷达）':'Rainfall (S7 radar)',
    'LGB 无雨量':'LGB without rain','持续法':'Persistence','平均法':'Average',
    '≥85% 正常':'≥85% of normal','预测偏慢 >12':'Underprediction >12','偏慢':'Underprediction','|误差|<3':'|Error|<3','偏快':'Overprediction','预测偏快 >12 km/h':'Overprediction >12 km/h',
    '雨量让预测更慢 >3.6':'Rainfall lowers forecast >3.6','更慢':'Lower','差别 <1':'Difference <1','更快 >3.6 km/h':'Higher >3.6 km/h','更快':'Higher','<10% 正常车速':'<10% of normal speed',
    '拥堵起始，已报警':'Onset, alerted','拥堵起始，漏报':'Onset, missed','误报':'False alert','现在正常，未报警':'Normal now, no alert','无值':'No data',
    '数据加载失败，请点击重试':'Could not load data. Tap to retry.',
    '地图资源未能加载，请检查网络后刷新页面。':'Could not load map resources. Check your connection and refresh.',
    '这一天这个路段没有数据':'No data for this road on this day','（无路名）':'(Unnamed road)','未命名道路':'Unnamed road',
    '真实':'Observed','LightGBM（浅蓝带 10–90%）':'LightGBM (light blue: 10–90%)','无雨量':'Without rainfall','正常车速':'Normal speed','雨量':'Rainfall',
    '验证月：LightGBM 只用训练月训练':'Validation: LightGBM trained on training months only',
    '测试月：LightGBM 用训练月 + 2025-08 训练':'Test: LightGBM trained on training months + Aug 2025',
    '；GWN 只用训练月训练':'; GWN trained on training months only','暴雨日':'Storm day','普通日（抽样）':'Non-storm day (sampled)',
    '；雷达雨量均值':' · Mean radar rainfall','，最大':' · Max','；最高警告':' · Peak warning',
    '报警':'Alerts','命中':'Hits','无雨':'No rain','持续':'Persist.','起始':'Onsets','LGB中':'LGB hits','GWN中':'GWN hits',
    '无':'None','黄':'Amber','红':'Red','黑':'Black','分钟':'min','分钟预测':'min forecast','验证月':'Validation','自由探索':'Free exploration','路段 #':'Segment #'
  };
  const phrases=Object.keys(dictionary).filter(k=>k.length>1).sort((a,b)=>b.length-a.length);
  function english(text){
    const lead=text.match(/^\s*/)[0],tail=text.match(/\s*$/)[0],s=text.trim();
    if(!s)return text;
    if(dictionary[s])return lead+dictionary[s]+tail;
    let out=s
      .replace(/^正在读取 (\d{4}-\d{2}-\d{2}) 的路况…$/,'Loading traffic for $1…')
      .replace(/^目标 (.+)　预测于 (.+)$/,'Target $1 · Forecast made at $2')
      .replace(/拥堵起始 ([\d,]+) 个，([\d,]+) 行/,'$1 congestion onsets · $2 rows')
      .replace(/；最高警告 ([无黄红黑])/g,(_,v)=>' · Peak warning '+({无:'None',黄:'Amber',红:'Red',黑:'Black'}[v]))
      .replace(/提前 (\d+) 分钟/,'$1 min ahead')
      .replace(/(\d+) 分钟预测/,'$1 min forecast')
      .replace(/(\d+) 分钟/,'$1 min');
    for(const key of phrases)out=out.split(key).join(dictionary[key]);
    out=out.replace(/ 雨 /g,' Rain ').replace(/（验证月）/g,' (Validation)');
    if(dictionary[out])out=dictionary[out];
    out=out.replace(/（/g,' (').replace(/）/g,')').replace(/；/g,'; ').replace(/，/g,', ').replace(/：/g,': ').replace(/。/g,'. ').replace(/ 分钟/g,' min');
    return lead+out+tail;
  }
  let lang='zh';try{lang=localStorage.getItem('rainhk-language')||((navigator.language||'').toLowerCase().startsWith('zh')?'zh':'en')}catch{lang=(navigator.language||'').startsWith('zh')?'zh':'en'}
  if(!['zh','en'].includes(lang))lang='zh';
  const originals=new WeakMap(),rendered=new WeakMap(),attrs=new WeakMap();
  function apply(){
    document.documentElement.lang=lang==='zh'?'zh-CN':'en';
    const walker=document.createTreeWalker(document.body,NodeFilter.SHOW_TEXT,{acceptNode:n=>n.parentElement?.closest('script,style,.leaflet-pane,.leaflet-control-attribution,#languageToggle')?NodeFilter.FILTER_REJECT:NodeFilter.FILTER_ACCEPT});
    let n;while(n=walker.nextNode()){
      if(!originals.has(n)||n.data!==rendered.get(n))originals.set(n,n.data);
      const next=lang==='en'?english(originals.get(n)):originals.get(n);
      rendered.set(n,next);if(n.data!==next)n.data=next;
    }
    for(const e of document.querySelectorAll('[aria-label]')){
      if(e.id==='languageToggle')continue;
      const value=e.getAttribute('aria-label');let state=attrs.get(e);
      if(!state||value!==state.output)state={source:value};
      const next=lang==='en'?english(state.source):state.source;state.output=next;attrs.set(e,state);if(value!==next)e.setAttribute('aria-label',next);
    }
    const toggle=document.getElementById('languageToggle');toggle.textContent=lang==='zh'?'EN':'中文';toggle.setAttribute('aria-label',lang==='zh'?'Switch to English':'切换到中文');
    document.title=lang==='zh'?'雨见香港 · AI 路况探索':'RainHK · Explore AI traffic predictions';
    const meta=document.querySelector('meta[name="description"]');if(meta)meta.content=lang==='zh'?'探索暴雨中的香港路况，对比实际车速与 AI 预测。':dictionary['探索暴雨中的香港路况，对比实际车速与 AI 预测。'];
  }
  const observer=new MutationObserver(()=>{observer.disconnect();apply();observe()});
  function observe(){observer.observe(document.body,{subtree:true,childList:true,characterData:true,attributes:true,attributeFilter:['aria-label']})}
  document.getElementById('languageToggle').onclick=()=>{lang=lang==='zh'?'en':'zh';try{localStorage.setItem('rainhk-language',lang)}catch{}observer.disconnect();apply();observe()};
  apply();observe();window.RainHKLanguage={translate:english,get language(){return lang}};
})();
