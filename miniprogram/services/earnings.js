const ref=require('../static/research_reference');
// Current US calendar rule; unlike a fixed UTC-4 offset, this preserves winter dates.
function easternOffset(at=Date.now()){
  const year=new Date(at).getUTCFullYear();
  const sunday=month=>(7-new Date(Date.UTC(year,month,1)).getUTCDay())%7+1;
  const start=Date.UTC(year,2,sunday(2)+7,7),end=Date.UTC(year,10,sunday(10),6);
  return at>=start&&at<end?-4:-5;
}
function easternDay(at=Date.now()){return new Date(at+easternOffset(at)*3600000).toISOString().slice(0,10);}
function label(target){
  if(typeof target!=='string'||!target.startsWith('US:'))return '';
  const row=ref.earnings.items.find(item=>item.symbol===target.slice(3));
  if(!row)return '';
  if(row.date_conflict)return '财报日期来源冲突，待确认';
  if(!row.earnings_date||row.earnings_date<easternDay())return '财报日期待更新';
  return '预计财报 '+row.earnings_date+'（美东；公开快照）';
}
module.exports={easternDay,easternOffset,label};
