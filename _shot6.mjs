import { launchChrome, sleep } from './tools/ui_evidence/cdp.mjs';
import fs from 'fs';
const AUTH='Basic '+Buffer.from('linsufan:bGbGECpQIvIhoGsMCMWY7efp').toString('base64');
const b=await launchChrome({basePort:9530,width:1400,height:900});
const {targetId}=await b.browser.send('Target.createTarget',{url:'about:blank'});
const {sessionId}=await b.browser.send('Target.attachToTarget',{targetId,flatten:true});
await b.browser.send('Page.enable',{},sessionId);
await b.browser.send('Runtime.enable',{},sessionId);
await b.browser.send('Fetch.enable',{patterns:[{urlPattern:'*'}]},sessionId).catch(()=>{});
await b.browser.send('Network.enable',{},sessionId);
await b.browser.send('Network.setExtraHTTPHeaders',{headers:{Authorization:AUTH}},sessionId);
await b.browser.send('Page.navigate',{url:'http://123.58.43.162/groups/linsufan/'},sessionId);
let ready=null;
for(let i=0;i<40;i++){
  await sleep(1000);
  const r=await b.browser.send('Runtime.evaluate',{expression:"(()=>{var d=document.getElementById('dev-time');return d?d.textContent:null;})()",returnByValue:true},sessionId);
  if(r.result&&r.result.value&&r.result.value!=='--:--:--'){ready=r.result.value;break;}
}
console.log('dev-time =', JSON.stringify(ready));
const ev=async(e)=>{const r=await b.browser.send('Runtime.evaluate',{expression:e,returnByValue:true,awaitPromise:true},sessionId);return r.exceptionDetails?{err:'ex'}:r.result.value;};
console.log('顶部详情:', JSON.stringify(await ev("(()=>{var d=document.getElementById('dev-time');return d?{t:d.textContent,c:d.style.color,ti:d.title.slice(0,60)}:null;})()")));
await ev("(()=>{var n=[].slice.call(document.querySelectorAll('[data-tab]'));for(var i=0;i<n.length;i++){if((n[i].textContent||'').indexOf('自然语言')>=0){n[i].click();return 1;}}return 0;})()");
await sleep(3000);
console.log('语音栏:', JSON.stringify(await ev("(()=>{var v=document.getElementById('voice-status');var h=document.getElementById('mic-help');return {folded:h?(h.style.display==='none'):null,head:v?v.textContent.replace(/\\s+/g,' ').trim().slice(0,40):null};})()")));
const r=await b.browser.send('Page.captureScreenshot',{format:'png'},sessionId);
fs.writeFileSync('evidence/week13/15_public_ui_final.png', Buffer.from(r.data,'base64'));
console.log('截图已写');
await b.stop();
