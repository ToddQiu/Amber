const workspace = require('./workspace');
const Papa = require('../vendor/papaparse.min');
function exportFile(name,content) {
  const filePath=wx.env.USER_DATA_PATH+'/'+name;
  wx.getFileSystemManager().writeFile({filePath,data:content,encoding:'utf8',success() {
    if(wx.shareFileMessage) wx.shareFileMessage({filePath,fileName:name,fail:()=>wx.showToast({title:'文件已生成，分享未完成',icon:'none'})});
    else wx.setClipboardData({data:content,fail:()=>wx.showToast({title:'当前微信不支持文件分享',icon:'none'})});
  },fail:()=>wx.showToast({title:'文件生成失败，记录未改变',icon:'none'})});
}
function choose(extensions,parse,binary=false) {
  wx.chooseMessageFile({count:1,type:'file',extension:extensions,success(result) {
    const file=result.tempFiles[0];if(!file||file.size>1000000)return wx.showToast({title:'文件须小于 1 MB',icon:'none'});
    wx.getFileSystemManager().readFile({filePath:file.path,...(binary?{}:{encoding:'utf8'}),success(result) {
      try{parse(result.data);}catch(error){wx.showModal({title:'未导入任何数据',content:error.message,showCancel:false});}
    },fail:()=>wx.showToast({title:'文件读取失败',icon:'none'})});
  },fail:error=>{if(!/cancel/i.test(error.errMsg||''))wx.showToast({title:'文件选择失败',icon:'none'});}});
}
function csvRows(content) {
  if(typeof content!=='string'||content.length>600000)throw new Error('CSV 格式或大小不正确');
  const result=Papa.parse(content,{delimiter:',',skipEmptyLines:'greedy'});
  if(result.errors.length)throw new Error('CSV 格式错误，请检查引号及分隔符');
  return result.data;
}
function parseHoldings(content,symbol,asOf) {
  symbol=String(symbol||'').trim().toUpperCase();
  if(!/^[A-Z0-9][A-Z0-9.\-]{0,14}$/.test(symbol)||!workspace.date(asOf))throw new Error('请选择 ETF 和持仓日期');
  return holdingsFromRows(csvRows(content),symbol,asOf);
}
function holdingsHeader(rows){
  const aliases={name:['name','company','公司','公司名称','公司名稱','证券名称','holding name'],symbol:['symbol','ticker','code','代码','代碼'],weight:['weight','weight%','weight (%)','weight (%) of net assets','权重','權重','权重%','權重%','权重 (%)','權重 (%)'],type:['type','类型','類型']};
  let columns=null,start=0;
  for(let i=0;i<Math.min(50,rows.length);i++) {
    const found={};rows[i].forEach((cell,index)=>{for(const key of Object.keys(aliases))if(aliases[key].includes(String(cell||'').replace(/^\uFEFF/,'').replace(/（/g,'(').replace(/）/g,')').trim().toLowerCase()))found[key]=index;});
    if(['name','symbol','weight'].every(key=>found[key]!==undefined)){columns=found;start=i+1;break;}
  }
  return {columns,start};
}
function holdingsFromRows(rows,symbol,asOf){
  const {columns,start}=holdingsHeader(rows);
  if(!columns)throw new Error('找不到公司、代码、权重三列；请使用 UTF-8 CSV');
  const holdings=rows.slice(start).filter(row=>row.some(cell=>String(cell===undefined?'':cell).trim())).map((row,index)=>{
    const name=String(row[columns.name]||'').trim(),ticker=String(row[columns.symbol]||'').trim().toUpperCase(),raw=row[columns.weight];
    const weight=Number(String(raw===undefined?'':raw).trim().replace(/%$/,''));if(!name||raw===undefined||!String(raw).trim()||!Number.isFinite(weight))throw new Error('存在缺失名称或无效权重');
    const value=(row[columns.type]||name+' '+ticker).toUpperCase();
    const type=/CASH|现金|現金|CURRENCY|US DOLLAR/.test(value)?'cash':/FUTURE|期货|期貨|E-MINI/.test(value)?'future':/OTHER|其他/.test(value)?'other':'stock';
    const key=type==='stock'&&/^[A-Z][A-Z0-9.-]{0,14}$/.test(ticker)?'US:'+ticker:'';
    return {name,symbol:ticker,weight,type,key,source_row:start+index+1};
  });
  if(!holdings.length||holdings.length>2000)throw new Error('持仓行数须为 1 至 2000');
  return {symbol,as_of:asOf,holdings,provenance:'手机导入文件；原始百分数未归一化',observed_at:new Date().toISOString()};
}
function parseWorkbook(buffer,fallbackDate){
  if(!(buffer instanceof ArrayBuffer)||buffer.byteLength>1000000)throw new Error('请选择小于 1 MB 的 XLSX 文件');
  checkZipBudget(buffer);
  const XLSX=require('../vendor/xlsx.mini.min'),book=XLSX.read(buffer,{type:'array',cellNF:true,sheetRows:2052});
  if(book.SheetNames.length>20)throw new Error('工作表数量超过上限');
  const funds={};
  for(const name of book.SheetNames){const match=/^([A-Z0-9][A-Z0-9.\-]{0,14})(?:$|\s|持仓|持倉)/.exec(name);if(!match)continue;
    const symbol=match[1];if(funds[symbol])throw new Error('同一 ETF 存在多个工作表，请保留一份日期明确的快照');
    const sheet=book.Sheets[name],range=XLSX.utils.decode_range(sheet['!fullref']||sheet['!ref']||'A1');
    if(range.e.r>2050||range.e.c>50)throw new Error('工作表行列过多');
    const rows=XLSX.utils.sheet_to_json(sheet,{header:1,raw:false,defval:'',blankrows:false});
    if(!holdingsHeader(rows).columns)continue;
    const dateValues=rows.slice(0,50).flat().flatMap(cell=>String(cell).match(/\d{4}[-/]\d{1,2}[-/]\d{1,2}/g)||[])
      .map(value=>value.split(/[-/]/).map((part,index)=>index?part.padStart(2,'0'):part).join('-'));
    const dates=[...new Set(dateValues.map(workspace.date))];
    if(dates.length>1)throw new Error(symbol+' 有多个日期，请保留明确的持仓日期，不能用下载日替代');
    const asOf=dates[0]||workspace.date(fallbackDate);if(!asOf)throw new Error(symbol+' 缺少持仓日期，请先选择日期或在表中注明');
    funds[symbol]={...holdingsFromRows(rows,symbol,asOf),provenance:'手机导入 XLSX · '+name+'；原始百分数未归一化'};
  }
  if(!Object.keys(funds).length)throw new Error('未找到以 ETF 代码命名的工作表');
  return funds;
}
// Reject oversized ZIP expansion before the spreadsheet parser allocates XML buffers.
function checkZipBudget(buffer){
  const bytes=new Uint8Array(buffer),view=new DataView(buffer);let end=-1;
  for(let at=bytes.length-22;at>=Math.max(0,bytes.length-65557);at--)if(view.getUint32(at,true)===0x06054b50){end=at;break;}
  if(end<0||view.getUint16(end+4,true)!==0||view.getUint16(end+6,true)!==0)throw new Error('不是有效的单卷 XLSX 文件');
  const count=view.getUint16(end+10,true),size=view.getUint32(end+12,true),offset=view.getUint32(end+16,true);
  if(count>2000||offset+size>end)throw new Error('XLSX 压缩目录无效或过大');
  let expanded=0,at=offset;
  for(let i=0;i<count;i++){
    if(at+46>offset+size||view.getUint32(at,true)!==0x02014b50)throw new Error('XLSX 压缩目录损坏');
    const original=view.getUint32(at+24,true);expanded+=original;
    if(expanded>8000000||original>4000000||view.getUint16(at+8,true)&1)throw new Error('XLSX 展开过大或已加密');
    at+=46+view.getUint16(at+28,true)+view.getUint16(at+30,true)+view.getUint16(at+32,true);
  }
  if(at!==offset+size)throw new Error('XLSX 压缩目录大小不符');
}
function csvCell(value){
  const safe=typeof value==='string'&&/^[\s]*[=+\-@]/.test(value)?"'"+value:value;
  return '"'+String(safe===undefined?'':safe).replace(/"/g,'""')+'"';
}
function parseDesktopResearch(content){
  if(typeof content!=='string'||content.length>600000)throw new Error('研究文件格式或大小不正确');
  const data=JSON.parse(content);
  if(!data||data.schema_version!==1||!Array.isArray(data.inputs)||!data.inputs.length||data.inputs.length>200)
    throw new Error('请选择桌面研究导出的 input-versions JSON 文件');
  const rows=data.inputs.filter(row=>row.kind==='research_card');
  if(!rows.length)throw new Error('文件中没有公司策略研究卡，请在桌面公司与策略页面导出');
  const parsed=rows.map(row=>{
    const payload=row.payload;
    if(!payload||!/^[a-f0-9]{32}$/.test(payload.id)||row.identity!==payload.id||!Number.isInteger(row.version)||row.version<1||
      typeof row.observed_at!=='string'||!/(?:Z|[+-]\d{2}:\d{2})$/.test(row.observed_at)||!Number.isFinite(Date.parse(row.observed_at)))throw new Error('桌面研究的标识、版本或记录时间不正确');
    const card={...workspace.validateCard(payload),id:'desktop-'+payload.id,version:row.version,observed_at:row.observed_at,imported_at:new Date().toISOString()};
    return {card,input:{id:'desktop-input-'+payload.id+'-'+row.version,name:payload.name+' · 桌面原始 v'+row.version,
      brief:payload.facts||'',subtitle:row.observed_at,payload:row}};
  });
  if(new Set(parsed.map(row=>row.card.id+'@'+row.card.version)).size!==parsed.length)throw new Error('文件包含重复研究版本');
  return {rows:parsed,truncated:data.truncated===true};
}
function parseDesktopArchive(content){
  const validation=require('./validation');if(typeof content!=='string'||validation.bytes(content)>700000)throw new Error('桌面导出须小于 700 KB');
  const data=JSON.parse(content);validation.assertJson(data);
  if(!data||data.schema_version!==1)throw new Error('请选择桌面研究账本导出 JSON');
  const kind=Array.isArray(data.inputs)?'input':Array.isArray(data.records)?'forecast':null,source=kind==='input'?data.inputs:data.records;
  if(!source||!source.length||source.length>1000)throw new Error('没有可导入的原始记录或前向记录');
  const rows=source.map(row=>{
    if(!validation.plain(row)||!validation.timestamp(kind==='input'?row.observed_at:row.created_at))throw new Error('桌面记录时间无效');
    if(kind==='input'&&(!Number.isInteger(row.id)||row.id<1||!Number.isInteger(row.version)||row.version<1||typeof row.kind!=='string'||typeof row.identity!=='string'||!validation.plain(row.payload)||!Array.isArray(row.analyses)))throw new Error('桌面输入/分析格式无效');
    if(kind==='forecast'&&(typeof row.id!=='string'||!/^[a-f0-9]{32}$/.test(row.id)||!['GOLD','BTC'].includes(row.asset)||!['15m','1h','24h'].includes(row.horizon)))throw new Error('桌面前向记录格式无效');
    return {id:'desktop-archive-'+kind+'-'+row.id,archive_kind:kind,name:kind==='input'?(row.payload.name||row.payload.title||row.kind)+' · v'+row.version:row.asset+' · '+row.horizon+' · 桌面前向',
      brief:kind==='input'?'原始输入和 '+row.analyses.length+' 次分析；只读快照':'桌面冻结的输入/结果；不与手机手动样本混算',subtitle:kind==='input'?row.observed_at:row.created_at,payload:row};
  });
  if(new Set(rows.map(row=>row.id)).size!==rows.length)throw new Error('导出文件含重复记录');
  return {rows,truncated:data.truncated===true};
}
module.exports={exportFile,choose,csvRows,parseHoldings,csvCell,parseDesktopResearch,parseWorkbook,checkZipBudget,parseDesktopArchive};
