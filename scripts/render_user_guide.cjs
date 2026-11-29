const fs=require('node:fs');
const path=require('node:path');
const {pathToFileURL}=require('node:url');
const assert=require('node:assert/strict');
const {marked}=require('marked');
const {chromium}=require('playwright');
const root=path.resolve(__dirname,'..'),directory=path.join(root,'docs/manual');
const escape=value=>String(value).replace(/[&<>"']/g,char=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[char]));

(async()=>{
  const source=fs.readFileSync(path.join(directory,'STock_User_Guide.md'),'utf8'),tokens=marked.lexer(source);
  const sections=tokens.filter(token=>token.type==='heading'&&token.depth===2);let section=0;
  marked.use({renderer:{heading({tokens,depth}){const text=this.parser.parseInline(tokens),id=depth===2?'chapter-'+(++section):'';return '<h'+depth+(id?' id="'+id+'"':'')+'>'+text+'</h'+depth+'>\n';}}});
  const content=marked.parser(tokens.slice(tokens.findIndex(token=>token.type==='heading'&&token.depth===2)));
  const contents='<h2>操作目录</h2><ol>'+sections.map((row,index)=>'<li><a href="#chapter-'+(index+1)+'">'+escape(row.text)+'</a></li>').join('')+'</ol>';
  const logo='../../src/quant_news_monitor/ui/logo.svg';
  const html='<!doctype html><html lang="zh-CN"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1"><title>STock 使用说明 · 0.6.1</title><style>'+`
  :root{color-scheme:light}*{box-sizing:border-box}body{margin:0;color:#20252d;background:#f3f5f8;font-family:"Microsoft YaHei","Noto Sans CJK SC",sans-serif;font-size:15px;line-height:1.8;letter-spacing:0}
  .layout{display:grid;grid-template-columns:220px minmax(0,920px);gap:40px;max-width:1240px;margin:auto;padding:48px 28px}nav{position:sticky;top:30px;align-self:start;font-size:13px}nav h2{font-size:14px;margin:0 0 16px}nav ol{padding:0;list-style:none}nav li{margin:8px 0}a{color:#245bb1;text-decoration:none}a:hover{text-decoration:underline}
  article{background:white;padding:40px 48px;min-width:0;border-top:4px solid #245bb1}.cover{border-bottom:1px solid #dce2eb;padding-bottom:28px;margin-bottom:28px}.cover img{width:56px;height:56px}.cover h1{font-size:38px;line-height:1.2;margin:16px 0 12px}.cover p{margin:5px 0;color:#505b6c}.cover .title{font-size:22px;color:#20252d}.cover .status{color:#a13746;font-size:13px}.print-toc{display:none}
  h2{font-size:23px;line-height:1.4;margin:38px 0 18px;scroll-margin-top:20px}h3{font-size:17px;margin:24px 0 10px}p{margin:12px 0}ol,ul{padding-left:23px}li{padding-left:3px;margin:7px 0}strong{font-weight:700}code{font-family:Consolas,monospace;font-size:.9em;overflow-wrap:anywhere}pre{padding:14px;background:#f3f5f8;white-space:pre-wrap;overflow-wrap:anywhere}table{width:100%;border-collapse:collapse;margin:18px 0;font-size:13px;table-layout:fixed}th,td{text-align:left;vertical-align:top;padding:10px;border-bottom:1px solid #dce2eb;overflow-wrap:anywhere}th{background:#eef2f8;font-weight:600}th:first-child,td:first-child{width:27%}article>p>img{max-width:100%;height:auto;border:1px solid #dce2eb}hr{border:0;border-top:1px solid #dce2eb}footer{color:#627086;font-size:12px;margin-top:32px}
  @media(max-width:760px){.layout{display:block;padding:16px 10px}nav{position:static;margin-bottom:24px}nav ol{columns:2}article{padding:24px 18px}h2{font-size:21px}table{font-size:12px}th,td{padding:8px 5px}.cover h1{font-size:34px}}
  @media print{body{background:white;font-size:10.2pt;line-height:1.65}.layout{display:block;padding:0;max-width:none}.layout>nav{display:none}.print-toc{display:block;position:static;font-size:9.2pt;margin-top:10mm}.print-toc ol{columns:2;column-gap:14mm}.print-toc li{break-inside:avoid;margin:5px 0}.print-toc h2{font-size:14pt;break-before:auto;margin:0 0 5mm}article{padding:0;border:0}.cover{padding-top:4mm;padding-bottom:0;border:0;break-after:page}.cover img{width:16mm;height:16mm}.cover h1{font-size:32pt}.cover .title{font-size:20pt}.cover p{font-size:10pt}.cover .status{margin-top:6mm;font-size:9pt}h2{font-size:18pt;break-before:page;margin:0 0 8mm;break-after:avoid}h3{font-size:12pt;break-after:avoid;margin:5mm 0 2mm}p,li{orphans:3;widows:3}li{margin:2mm 0}table{font-size:8.8pt;line-height:1.5;margin:4mm 0;break-inside:avoid}th,td{padding:2.3mm 2mm}thead{display:table-header-group}tr{break-inside:avoid}pre{font-size:8.4pt;break-inside:avoid}article>p>img{max-height:76mm;object-fit:contain}a{color:#245bb1}footer{display:none}}
  `+'</style></head><body><div class="layout"><nav aria-label="手册目录">'+contents+'</nav><article><header class="cover"><img src="'+logo+'" alt="STock"><h1>STock</h1><p class="title">使用说明</p><p>Windows 桌面版与微信小程序</p><p>0.6.1-direct · 2026-10-11</p><p class="status">项目文档，不表示微信审核通过或正式上线。<br>操作经过分层验收；网络与手机端未验证范围见验证记录。</p><nav class="print-toc">'+contents+'</nav></header>'+content+'<footer>STock · 用来源和时间核对判断。验证记录见 Verification.md。</footer></article></div></body></html>';
  const htmlPath=path.join(directory,'STock_User_Guide.html');fs.writeFileSync(htmlPath,html);
  const output=path.join(root,'output/pdf/STock_User_Guide_0.6.1.pdf');fs.mkdirSync(path.dirname(output),{recursive:true});
  const browser=await chromium.launch({channel:'msedge',headless:true});
  try{
    const page=await browser.newPage({viewport:{width:1440,height:1000}});await page.goto(pathToFileURL(htmlPath).href);await page.evaluate(()=>document.fonts.ready);
    assert.equal(await page.locator('h2[id]').count(),12);assert.equal(await page.locator('article img').evaluateAll(nodes=>nodes.every(node=>node.complete&&node.naturalWidth>0)),true);
    for(const width of [1440,390]){await page.setViewportSize({width,height:1000});assert.equal(await page.evaluate(()=>document.documentElement.scrollWidth>innerWidth+1),false);await page.screenshot({path:path.join(directory,'qa/manual-'+width+'.png')});}
    await page.pdf({path:output,format:'A4',printBackground:true,margin:{top:'15mm',bottom:'19mm',left:'17mm',right:'17mm'},displayHeaderFooter:true,
      headerTemplate:'<div></div>',footerTemplate:'<div style="font-size:8px;width:100%;margin:0 17mm;color:#697586;display:flex;justify-content:space-between"><span>STock 使用说明 · 0.6.1</span><span><span class="pageNumber"></span> / <span class="totalPages"></span></span></div>'});
    console.log('Generated '+htmlPath+' and '+output+'; 12 chapters, 2 responsive sizes, all embedded images loaded.');
  }finally{await browser.close();}
})().catch(error=>{console.error(error);process.exitCode=1;});
