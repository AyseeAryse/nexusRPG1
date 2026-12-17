const assert=require('node:assert/strict');
const {chromium}=require('playwright');
const url = 'http://127.0.0.1:' + Number(process.env.NEXUS_QA_PORT || 18745);
async function launch() {
    if (process.env.NEXUS_QA_PACKAGED_CHROMIUM === '1') {
        const packaged = require('@sparticuz/chromium');
        return chromium.launch({executablePath: await packaged.executablePath(), args: packaged.args});
    }
    return chromium.launch();
}
(async()=>{
const b = await launch();
try{
const p=await b.newPage({viewport:{width:1440,height:900}});
p.setDefaultTimeout(6500);
const errs=[];
const api=async(path)=>{let r=await p.request.get(url+path);assert.ok(r.ok(),path+': '+r.status());return r.json()};
const state=()=>api('/api/state');
const world=()=>api('/api/world');
const click=(selector)=>p.locator(selector).click();
const button=(rx)=>p.getByRole('button',{name:rx});
const turns=[];
p.on('pageerror',e=>errs.push(String(e)));
p.on('response',r=>{if(r.url().startsWith(url+'/api/')&&r.status()>=500)errs.push(r.status()+' '+r.url())});
const menu=async()=>{
 await p.goto(url);
 await button('ВОЙТИ В СИСТЕМУ').click({timeout:15000});
};
const inMenu=async(c)=>{await p.locator('#screen-menu.active').waitFor();await c.click()};
const game=()=>p.locator('#screen-game.active').waitFor();
const action=async(locator)=>{
 let [r]=await Promise.all([p.waitForResponse(x=>x.url().endsWith('/api/action/stream')),locator.click()]);
 assert.ok(r.ok(),r.status()+' '+await r.text());
 const t=await r.text();
 assert.ok(!t.includes('"error"'),t.slice(0,450));
 await p.waitForFunction(()=>!document.querySelector('#btn-send').disabled);
 turns.push(r.url());
};
const waitDay=()=>action(button('Подождать сутки'));
const save=async()=>{
 const [r]=await Promise.all([p.waitForResponse(x=>x.url().endsWith('/api/save')),button('Сохранить').click()]);
 let data=await r.json();assert.ok(data.success,JSON.stringify(data));
 const all=await api('/api/saves');
 assert.equal(all[0].slot_name,data.slot_name);return data.slot_name;
};
const load=async(slot)=>{
 await inMenu(button('Загрузить кампанию'));
 const card=p.locator('.save-item').filter({hasText:slot}).or(p.locator('.save-item').first());
 const [r]=await Promise.all([p.waitForResponse(x=>x.url().endsWith('/api/load')),card.first().getByRole('button',{name:/загрузить/i}).click()]);
 let data=await r.json();assert.ok(data.success);assert.equal(r.request().postDataJSON().slot_name,slot);await game();return data.game_state;
};
await menu();
await inMenu(button('Свободная игра с ведущим'));
await click('#cstep-0 .mode-card:last-child');
await p.locator('#inp-char-name').fill('QA Пилот');
await click('#cstep-1 button:last-child');
await p.locator('#origins-list .option-name').getByText('Дитя Трущоб',{exact:true}).click();
await click('#btn-origin-next');
await p.locator('#formative-list .option-card:not(.excluded)').first().click();
await click('#btn-fy-next');
await p.locator('#spec-list .option-name').getByText(/^Пилот$/i).click();
await click('#btn-spec-next');
await click('#cstep-5 .step-nav button:last-child');
await game();
let sp=await state();
assert.equal(sp.location.district,'Восточная гавань');
assert.equal(sp.citylife.opening.title,'Вакантная вахта');
await action(button(/Запросить условия рейса/));
await action(button(/Занять место второго пилота/));
let pp=await state();
assert.equal(pp.location.planet,'Луна');assert.equal(pp.character.credits-sp.character.credits,240);
assert.match(await p.locator('#narrative-scroll').innerText(),/Занять место второго пилота/);
let slot=await save();
await menu();
await load(slot);
let rs=await state();assert.equal(rs.character.credits,pp.character.credits);assert.equal(rs.location.planet,'Луна');
console.log('PASS pilot: UI creation, boarding, +240, reload');

async function heir(pay){
 await menu();await inMenu(button('Старт наследника · Чужая подпись'));
 await p.locator('#heir-player-name').fill(pay?'QA Наследник':'QA Контроль');
 await button('Начать: «Чужая подпись»').click();
 await game();const before=await state();
 assert.equal(await button(/из бюджета компании/).count(),0);
 if(pay){
  await action(button(/разовый мандат/));
  await action(button(/из бюджета компании/));
  assert.match(await p.locator('#heir-notice').innerText(),/Проводка: 11100/);
  let ss=await save();
  await menu();await load(ss);
 }else await action(button(/Не вмешиваться/));
 let st=await state();
 for(let i=0;i<12&&!st.heir_freight.reserve_receipt;i++){await waitDay();st=await state()}
 assert.equal(st.heir_freight.stage,'arrived');
 assert.equal(st.heir_freight.units,pay?4:3);
 assert.equal(st.heir_freight.arrival_days,pay?5:6);assert.deepEqual(st.heir_freight.reserve_receipt,{day:pay?5:10,units:pay?4:3});assert.match(await p.locator('#heir-notice').innerText(),/Зачислено в лунный резерв/);
 assert.equal(st.character.credits,before.character.credits);
 console.log('PASS',pay?'heir: mandate, 11100 from company, reload, 4/day 5':'no intervention: arrival day 6, reserve receives 3 on day 10');
}
await heir(true);
await heir(false);

await menu();
await inMenu(button('Загрузить кампанию'));
await button('Загрузить · qa-ceres-distress').click();
await game();
const worldNav = p.locator('#rail button[title="Новости мира"]');
if (!await worldNav.isVisible()) await button('Разделы').click();
await worldNav.click();
let purchase=p.locator('#side-panel-content').getByRole('button',{name:/Выкупить/});
await purchase.waitFor();
const funds=(await state()).character.credits;
await action(purchase);
await p.getByText(/Твоя проектная компания/).waitFor({timeout:4500});
assert.equal(await purchase.count(),0);
let w=await world();
assert.equal(w.ceres_investment.operating_cash,26000);
assert.equal(funds-(await state()).character.credits,71000);
assert.match(await p.locator('#side-panel-content').innerText(),/в кассе компании: 26000/);
const fiscalPanel = p.locator('.public-accounts');
await fiscalPanel.locator('summary').click();
await fiscalPanel.getByText('Что фонд может потратить',{exact:true}).waitFor();
const fiscalBook=(await api('/api/world/public-accounts')).books.find(x=>x.id==='industrial_charter');
assert.ok(fiscalBook.fiscal_position.cash_reconciled);
assert.doesNotMatch(JSON.stringify(fiscalBook),/Ceres:private_project_company|assessed_site_dues/);
const limit=new Intl.NumberFormat('ru-RU').format(fiscalBook.fiscal_position.survey_capacity);
assert.ok((await fiscalPanel.innerText()).includes('предел на разведку: '+limit));
assert.ok((await fiscalPanel.innerText()).includes('Долги операторов не входят в кассу'));
console.log('PASS treasury sheet: same verified cash limit as API, no company accounts or operator claims');
const after=await save();
await menu();await load(after);
w=await world();assert.equal(w.ceres_investment.operating_cash,26000);
assert.ok(!w.ceres_offers.some(o=>o.title.startsWith('Выкупить')));
console.log('PASS magnate fixture: purchase, live panel, separate cash, reload, no repeated offer');
await menu();
await inMenu(button('Загрузить кампанию'));
await button('Загрузить · qa-lunar-civil-review').click();
await game();
if (!await worldNav.isVisible()) await button('Разделы').click();
await worldNav.click();
const filing = p.locator('#side-panel-content').getByRole('button',{name:/Подать подтверждение задержки/});
await filing.waitFor();
const militaryWallet = (await state()).character.credits;
await action(filing);
await p.locator('#side-panel-content').getByText(/распределение ещё не изменилось/).waitFor();
assert.equal(await filing.count(),0);
await worldNav.click();
let outcome;
for (let day=0; day<6 && !outcome; day++) {
 await waitDay();
 const news = (await world()).filter_news.at(-1);
 outcome = news?.civil_review;
}
assert.equal(outcome?.result,'changed');
assert.equal((await state()).character.credits,militaryWallet);
await worldNav.click();
await p.locator('#side-panel-content').getByText(/общий объём выдачи не вырос/).waitFor();
console.log('PASS soldier fixture: civilian decision, one real module reallocated, no payment');
const lunarBook=p.locator('.public-accounts');
await lunarBook.locator('summary').click();
await lunarBook.getByText('Пять земных подписантов',{exact:true}).waitFor();
const terms=(await api('/api/world/public-accounts')).national_appropriations;
assert.equal(terms.length,5);
assert.equal(terms[0].programmes[1].unassessed,37800);
assert.ok(await lunarBook.getByText(/не начислено 37.800/).count());
assert.doesNotMatch(await lunarBook.innerText(),/appropriated_polar_program/);
console.log('PASS five appropriations: published mandate remaining; no internal account ids');
await menu();
await inMenu(button('Загрузить кампанию'));
await button('Загрузить · qa-lunar-recovery').click();
await game();
if (!await worldNav.isVisible()) await button('Разделы').click();
await worldNav.click();
await p.locator('#side-panel-content').getByText(/Мастерская оплатила сертификацию: 360/).first().waitFor();
const recovery=(await world()).filter_news.at(-1).lunar_recovery;
assert.equal(recovery.scrap_lots,1);
assert.equal(recovery.certified_operations,4);
console.log('PASS lunar recovery fixture: spent one physical batch; certified operations, not finished stock');
await menu();
await inMenu(button('Загрузить кампанию'));
await button('Загрузить · qa-production-stoppage').click();
await game();
if (!await worldNav.isVisible()) await button('Разделы').click();
await worldNav.click();
const stoppageText = p.locator('#side-panel-content').getByText(/Теплицы Белого Сада: простой с дня 120.*нет пригодной оснастки/);
await stoppageText.first().waitFor();
const production = (await world()).solar_trade.production_stoppage;
assert.deepEqual(production.initial, ['no_fitted_part']);
assert.deepEqual(production.latest, ['no_fitted_part']);
assert.doesNotMatch(await stoppageText.first().innerText(), /SC7|обеспечен средствами/);
console.log('PASS White Garden: physical shutdown visible after save/load; no account disclosure');
assert.deepEqual(errs,[]);console.log('PASS all; action requests:',turns.length);
}finally{await b.close()}
})().catch(e=>{console.error(e);process.exitCode=1});
