const fs=require('node:fs'),path=require('node:path'),assert=require('node:assert/strict');
const {pathToFileURL}=require('node:url');
const {marked}=require('marked');
const {chromium}=require('playwright');
const root=path.resolve(__dirname,'..'),directory=path.join(root,'docs/web-release');
const escape=value=>String(value).replace(/[&<>"']/g,char=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[char]));

(async()=>{
  const source=fs.readFileSync(path.join(directory,'STock_Web_Launch_Guide.md'),'utf8');
  const tokens=marked.lexer(source),sections=tokens.filter(token=>token.type==='heading'&&token.depth===2);
  let index=0;
  marked.use({renderer:{heading({tokens,depth}){
    const id=depth===2?'step-'+(++index):'';
    return `<h${depth}${id?' id="'+id+'"':''}>${this.parser.parseInline(tokens)}</h${depth}>\n`;
  }}});
  const body=marked.parser(tokens.filter(token=>!(token.type==='heading'&&token.depth===1)));
  const toc=sections.map((section,index)=>`<li><a href="#step-${index+1}">${escape(section.text)}</a></li>`).join('');
  const logo='data:image/svg+xml;base64,'+fs.readFileSync(path.join(root,'src/quant_news_monitor/ui/logo.svg')).toString('base64');
  const css=`
  :root{color-scheme:light}*{box-sizing:border-box}html{scroll-behavior:smooth}body{margin:0;color:#252a32;background:#fff;font:16px/1.85 "Microsoft YaHei","Noto Sans CJK SC",sans-serif;letter-spacing:0}
  .layout{display:grid;grid-template-columns:280px minmax(0,890px);gap:48px;max-width:1300px;margin:auto;padding:36px 28px 80px}.contents{position:sticky;top:24px;align-self:start;max-height:calc(100dvh - 48px);overflow:auto;font-size:13px;border-right:1px solid #dce2e9;padding-right:20px}.contents summary{font-weight:700;font-size:15px;cursor:pointer}.contents ol{list-style:none;padding:0;margin:16px 0}.contents li{margin:0 0 10px}.contents a{display:block}a{color:#245bb1;text-decoration:none}a:hover{text-decoration:underline}a:focus-visible,summary:focus-visible{outline:2px solid #245bb1;outline-offset:4px}
  article{min-width:0}.cover{display:flex;align-items:center;gap:14px;border-bottom:1px solid #dce2e9;padding-bottom:24px;margin-bottom:24px}.cover img{width:48px;height:48px}.cover h1{font-size:28px;line-height:1.4;margin:0}.cover small{color:#626b79;font-size:13px}h2{font-size:23px;line-height:1.5;margin:44px 0 16px;padding-top:12px;border-top:1px solid #dce2e9;scroll-margin-top:20px}h3{font-size:18px;margin:24px 0 12px}p{margin:14px 0}ol,ul{padding-left:24px}li{margin:8px 0}blockquote{margin:18px 0;padding-left:16px;border-left:3px solid #245bb1}code{font:14px/1.7 Consolas,monospace;overflow-wrap:anywhere}pre{background:#f5f6f8;padding:16px;margin:20px 0;white-space:pre-wrap;overflow-wrap:anywhere;border:1px solid #e2e6ec;border-radius:4px}table{width:100%;border-collapse:collapse;table-layout:fixed;font-size:14px;line-height:1.75;margin:20px 0}th,td{vertical-align:top;text-align:left;padding:10px 9px;border-bottom:1px solid #dce2e9;overflow-wrap:anywhere}th{background:#f1f4f8}tr{break-inside:avoid}strong{font-weight:700}footer{margin-top:36px;font-size:13px;color:#626b79;border-top:1px solid #dce2e9;padding-top:16px}
  @media(max-width:820px){.layout{display:block;padding:20px 16px 48px}.contents{position:static;max-height:none;border-right:0;border-bottom:1px solid #dce2e9;padding:0 0 16px;margin-bottom:24px}.contents ol{columns:2;column-gap:22px}.contents li{break-inside:avoid}.cover h1{font-size:23px}h2{font-size:21px}table{font-size:13px}th,td{padding:9px 6px}.cover{align-items:flex-start}}
  @media(max-width:420px){.contents ol{columns:1}.cover h1{font-size:22px}.cover img{width:40px;height:40px}body{font-size:15px}pre{padding:12px}code{font-size:13px}}
  @media print{html{scroll-behavior:auto}body{font-size:11pt;background:white}.layout{display:block;padding:0;max-width:none}.contents{display:none}h2{font-size:16pt;break-after:avoid}h3{break-after:avoid}.cover{margin-bottom:8mm}pre{font-size:9pt;white-space:pre-wrap}table{font-size:9pt}thead{display:table-header-group}tr{break-inside:avoid}footer{display:none}a{color:inherit}}
  @media(prefers-reduced-motion:reduce){html{scroll-behavior:auto}}
  `;
  const html=`<!doctype html><html lang="zh-CN"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1"><title>STock 网站上线操作手册</title><style>${css}</style></head><body><div class="layout"><nav class="contents" aria-label="上线操作目录"><details open><summary>操作目录 · 24 个阶段</summary><ol>${toc}</ol></details></nav><article><header class="cover"><img src="${logo}" alt="STock"><div><h1>STock 网站上线操作手册</h1><small>2026 年 10 月 15 日 · 准备、改造、部署、验收与维护</small></div></header>${body}<footer>本手册为上线准备与操作说明，网站尚未部署。部署包交付和实际验收状态分别记录。</footer></article></div><script>const query=matchMedia('(min-width:821px)'),toc=document.querySelector('.contents details');function adapt(){toc.open=query.matches}adapt();query.addEventListener('change',adapt)</script></body></html>`;
  const file=path.join(directory,'STock_Web_Launch_Guide.html');fs.writeFileSync(file,html);
  assert.equal(sections.length,24);
  const browser=await chromium.launch({channel:'msedge',headless:true});
  const reports=[];
  try{
    const page=await browser.newPage(),errors=[];page.on('pageerror',error=>errors.push(error.message));
    await page.goto(pathToFileURL(file).href);
    assert.equal(await page.locator('article h2[id]').count(),24);
    assert.equal(await page.locator('.cover img').evaluate(image=>image.complete&&image.naturalWidth>0),true);
    assert.ok(await page.locator('article').innerText().then(text=>text.includes('当前仓库尚无经过验收的网站账号系统')));
    const links=await page.locator('.contents a').evaluateAll(nodes=>nodes.map(node=>node.getAttribute('href')));
    for(const link of links)assert.equal(await page.locator(link).count(),1);
    fs.mkdirSync(path.join(directory,'qa'),{recursive:true});
    for(const width of [1440,768,390,320]){
      await page.setViewportSize({width,height:1000});
      const dimensions=await page.evaluate(()=>({scroll:document.documentElement.scrollWidth,width:innerWidth}));
      assert.ok(dimensions.scroll<=dimensions.width+1,JSON.stringify(dimensions));
      if(width<=820){
        await page.locator('.contents summary').click();assert.equal(await page.locator('.contents a').first().isVisible(),true);
        await page.locator('.contents summary').click();
      }
      if(width===1440||width===390)await page.screenshot({path:path.join(directory,'qa',`guide-${width}.png`)});
      reports.push({width,noHorizontalOverflow:true});
    }
    assert.deepEqual(errors,[]);
    console.log(JSON.stringify({html:file,chapters:sections.length,anchors:links.length,viewports:reports,pageErrors:errors},null,2));
  }finally{await browser.close();}
})().catch(error=>{console.error(error);process.exitCode=1;});
