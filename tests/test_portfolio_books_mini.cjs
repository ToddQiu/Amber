const test=require('node:test'),assert=require('node:assert/strict');
const {fixture,loadPage}=require('./mini_harness.cjs');
const position={market:'US',symbol:'AAPL',currency:'USD',quantity:2,cost:100};

test('phone portfolios preserve legacy data and isolate same symbols, cash, research and plans',()=>{
  const {storage}=fixture(),w=require('../miniprogram/services/workspace'),books=require('../miniprogram/services/portfolio_books');
  w.savePosition(position);w.saveAccount({cash:100,principal:500,USD:7});const legacy=JSON.stringify(w.read());
  const book=books.save('团队成长');books.select(book.id);
  assert.equal(w.read().positions.length,0);assert.equal(w.read().account.cash,0);
  w.savePosition({...position,quantity:7,cost:200});w.saveAccount({cash:20,principal:900,USD:7});
  require('../miniprogram/services/portfolio_research').importData({events:[]});
  assert.equal(require('../miniprogram/services/portfolio_research').read().imports.length,1);
  books.save('团队Alpha',book.id);assert.equal(books.selected(),book.id);
  books.select('default');assert.equal(JSON.stringify(w.read()),legacy);
  assert.equal(require('../miniprogram/services/portfolio_research').read().imports.length,0);
  assert.equal(w.read(book.id).positions[0].quantity,7);
  w.change(v=>{v.account.rates.USD=6.8;},book.id);
  assert.equal(w.read().account.rates.USD,7);
  assert.equal(w.read(book.id).account.rates.USD,6.8);
  assert.ok(storage.has(w.KEY));assert.ok(storage.has(books.key(w.KEY,book.id)));
  books.select(book.id);w.clearPositions();assert.equal(w.read().positions.length,0);
  assert.equal(w.read('default').positions.length,1);
  assert.throws(()=>books.remove(book.id),/研究记录/);
});

test('phone list, create, rename, empty deletion, reopening and unknown IDs are safe',()=>{
  const {modals}=fixture(),books=require('../miniprogram/services/portfolio_books');
  const page=loadPage('portfolio');page.render();assert.equal(page.data.bookDetail,false);assert.equal(page.data.books[0].name,'默认组合');
  page.newBook();page.bookInput({detail:{value:'海外长线'}});page.saveBook();
  const id=books.selected();assert.notEqual(id,'default');assert.equal(page.data.bookDetail,true);assert.equal(page.data.bookName,'海外长线');
  page.renameBook({currentTarget:{dataset:{id}}});page.bookInput({detail:{value:'长期成长'}});page.saveBook();assert.equal(page.data.bookName,'长期成长');
  const reopened=loadPage('portfolio');reopened.render();assert.equal(reopened.data.books.length,2);
  for(const name of ['',null,'a'.repeat(61),'长期成长','a\nb'])assert.throws(()=>books.save(name));
  assert.throws(()=>books.select('missing'));assert.throws(()=>books.remove('default'));
  page.backBooks();page.deleteBook({currentTarget:{dataset:{id}}});modals.at(-1).success({confirm:false});assert.equal(books.list().length,2);
  page.deleteBook({currentTarget:{dataset:{id}}});modals.at(-1).success({confirm:true});assert.equal(books.list().length,1);assert.equal(books.selected(),'default');
});

test('an editor opened in one portfolio cannot write into another; drafts stay separate',async()=>{
  fixture();const books=require('../miniprogram/services/portfolio_books'),w=require('../miniprogram/services/workspace');
  const page=loadPage('editor',{kind:'account'});const key=page.draftKey;
  const other=books.save('另一个组合');books.select(other.id);
  await page.save();assert.match(page.data.error,/组合已切换/);assert.equal(w.read().account.cash,0);
  const next=loadPage('editor',{kind:'account'});assert.notEqual(next.draftKey,key);page.onUnload();next.onUnload();
});
